"""Credential loading and token refresh for google-cli.

The agent holds ONE secret: the JSON content of ``token.json`` (produced once,
manually, by ``authenticate.py``). It is supplied to google-cli either as the
``GOOGLE_TOKENS`` environment variable or, for convenience, a path to a file
containing that JSON via ``GOOGLE_TOKENS_FILE``.

The access token inside expires in ~1 hour; the refresh token does not (as long
as it is used). ``get_credentials`` transparently exchanges the refresh token
for a fresh access token whenever the current one is missing or expired, using
the same pattern as ``authenticate.py``::

    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if creds.expired:
        creds.refresh(Request())

The refreshed token is written back to the file (when one was used) so the
secret stays current.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


def _parse_expiry(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 expiry string into a naive UTC datetime.

    google-auth's Credentials.expiry must be a datetime, and its internal
    ``_helpers.utcnow()`` is naive UTC — so the expiry must be naive too, or
    the ``expired`` comparison raises. token.json stores it as an ISO string
    (e.g. "2026-11-30T00:00:00Z").
    """
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        # Normalize to UTC, then drop tzinfo so it matches google-auth's naive utcnow().
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt

# Broadest scopes the CLI can use. The actual granted scopes are whatever were
# consented to when authenticate.py was run; these only gate the local check.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive.file",
]

ENV_TOKENS = "GOOGLE_TOKENS"
ENV_TOKENS_FILE = "GOOGLE_TOKENS_FILE"


class AuthError(RuntimeError):
    """Raised when credentials are missing, malformed, or cannot be refreshed."""


def _load_credentials() -> Credentials:
    """Load credentials from the GOOGLE_TOKENS env var or GOOGLE_TOKENS_FILE."""
    raw = os.environ.get(ENV_TOKENS)
    if not raw:
        path_str = os.environ.get(ENV_TOKENS_FILE)
        if not path_str:
            raise AuthError(
                "No credentials found. Set the GOOGLE_TOKENS environment variable to the "
                f"JSON content of token.json, or set {ENV_TOKENS_FILE} to a path to that file."
            )
        path = Path(path_str).expanduser()
        if not path.exists():
            raise AuthError(f"{ENV_TOKENS_FILE} points to a missing file: {path}")
        raw = path.read_text()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise AuthError(f"Credentials are not valid JSON: {e}") from e

    if "refresh_token" not in data and "access_token" not in data:
        raise AuthError(
            "Credentials JSON has neither 'refresh_token' nor 'access_token'. "
            "Is this the token.json produced by authenticate.py?"
        )

    creds = Credentials(
        token=data.get("token") or data.get("access_token"),
        refresh_token=data.get("refresh_token"),
        token_uri=data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=data.get("client_id"),
        client_secret=data.get("client_secret"),
        expiry=_parse_expiry(data.get("expiry")),
    )
    return creds


def get_credentials() -> Credentials:
    """Return valid credentials, refreshing the access token if needed.

    Raises AuthError if no refresh path is available (e.g. the refresh token
    was revoked or never granted).
    """
    creds = _load_credentials()

    if not creds.expired:
        return creds

    # Expired (or no access token) — exchange the refresh token for a fresh one.
    if not creds.refresh_token:
        raise AuthError(
            "Access token is expired and no refresh_token is available. Re-run "
            "authenticate.py to obtain a new token.json."
        )

    try:
        creds.refresh(Request())
    except Exception as e:  # noqa: BLE001 - surface any refresh failure to the agent
        raise AuthError(f"Failed to refresh access token: {e}") from e

    _persist(creds)
    return creds


def _persist(creds: Credentials) -> None:
    """Write the refreshed token back to GOOGLE_TOKENS_FILE, if one was used."""
    path_str = os.environ.get(ENV_TOKENS_FILE)
    if not path_str:
        return  # secret came from GOOGLE_TOKENS; the agent owns that value
    path = Path(path_str).expanduser()
    try:
        path.write_text(creds.to_json())
    except OSError:
        # Non-fatal: the in-memory token is still valid for this process.
        pass


def build_service(service_name: str, version: str) -> Any:
    """Build an authenticated Google API client for the given service/version."""
    creds = get_credentials()
    return build(service_name, version, credentials=creds, cache_discovery=False)


def login(client_secret_path: str, token_path: Optional[str] = None) -> Path:
    """Run the interactive OAuth flow and write a fresh token.json.

    Opens a browser (or prints the URL) for Google sign-in + consent, then saves
    the full token set — including the refresh_token — to ``token_path``. This is
    the one-time setup that produces the secret every other command relies on.

    Returns the path the token was written to.
    """
    client_secret_path = Path(client_secret_path).expanduser()
    if not client_secret_path.exists():
        raise AuthError(f"Client secret file not found: {client_secret_path}")

    if token_path is None:
        # Default: write next to the client secret (matches authenticate.py).
        token_path = str(client_secret_path.parent / "token.json")
    token_out = Path(token_path).expanduser()

    print("Opening browser for Google sign-in...")
    print("(If it doesn't open, copy the URL printed below into your browser.)\n")

    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), SCOPES)
    # port=0 picks a free local port to catch the OAuth callback.
    creds = flow.run_local_server(port=0)

    if not creds.refresh_token:
        # Google only returns a refresh token on first consent. If the account
        # already authorized these scopes, re-consent is needed to get one.
        raise AuthError(
            "No refresh_token returned (account may have already authorized these "
            "scopes). Revoke access at https://myaccount.google.com/permissions and retry."
        )

    token_out.parent.mkdir(parents=True, exist_ok=True)
    token_out.write_text(creds.to_json())

    print(f"\n✅ Success! Token saved to: {token_out}")
    return token_out
