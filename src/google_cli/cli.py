"""google-cli entry point.

Usage:
    google-cli token status
    google-cli token refresh
    google-cli gmail list --query "is:unread"
    google-cli calendar events list --time-min 2026-12-01T00:00:00Z
    google-cli drive files list

Credentials come from the GOOGLE_TOKENS env var (the JSON content of token.json)
or GOOGLE_TOKENS_FILE (a path to that file). The access token is refreshed
automatically when expired.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import click

from .auth import (ENV_TOKENS, ENV_TOKENS_FILE, AuthError, get_credentials, login)
from .calendar import calendar as calendar_group
from .drive import drive as drive_group
from .gmail import gmail as gmail_group
from .output import emit, emit_error


@click.group()
def cli():
    """google-cli — Gmail, Calendar and Drive for agents.

    Set GOOGLE_TOKENS to the JSON content of token.json (or GOOGLE_TOKENS_FILE
    to a path to it) before running any command. The access token is refreshed
    automatically when it expires.
    """


# --- token management -------------------------------------------------------

@cli.group()
def token():
    """Inspect or refresh the OAuth credentials."""


@token.command("status")
def token_status():
    """Show whether the current access token is valid or expired (no refresh)."""
    raw = os.environ.get(ENV_TOKENS)
    source = "GOOGLE_TOKENS"
    if not raw:
        path_str = os.environ.get(ENV_TOKENS_FILE)
        if not path_str:
            emit_error(f"Set {ENV_TOKENS} or {ENV_TOKENS_FILE}.")
        source = f"{ENV_TOKENS_FILE}={path_str}"
        try:
            raw = open(os.path.expanduser(path_str)).read()
        except OSError as e:
            emit_error(f"Could not read {ENV_TOKENS_FILE}: {e}")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        emit_error(f"Credentials are not valid JSON: {e}")
    expiry = data.get("expiry")
    expired = True
    if expiry:
        try:
            exp_dt = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
            expired = exp_dt <= datetime.now(timezone.utc)
        except ValueError:
            pass

    emit({
        "source": source,
        "has_refresh_token": bool(data.get("refresh_token")),
        "expiry": expiry,
        "expired": expired,
        "valid": not expired,
    })


@token.command("refresh")
def token_refresh():
    """Ensure a valid access token (refreshing from the refresh token if expired).

    Prints the new expiry. If GOOGLE_TOKENS_FILE is set, the refreshed token is
    written back to that file so the secret stays current.
    """
    try:
        creds = get_credentials()
    except AuthError as e:
        emit_error(str(e))

    emit({
        "valid": True,
        "expiry": creds.expiry.isoformat() if creds.expiry else None,
    })


# --- one-time OAuth setup ---------------------------------------------------

@cli.group()
def oauth():
    """One-time Google sign-in to produce token.json (run manually, in a browser)."""


@oauth.command("login")
@click.argument("client_secret", required=False, default=None)
@click.option("--token-out", "token_path", default=None,
              help="Where to write token.json (default: next to the client secret).")
def oauth_login(client_secret: str, token_path: str):
    """Authenticate with Google and write a fresh token.json.

    CLIENT_SECRET is the path to your OAuth client secret JSON (Desktop app).
    A browser opens for sign-in + consent; the resulting token.json holds the
    refresh_token that every other command (and `token refresh`) uses.

    If CLIENT_SECRET is omitted, the GOOGLE_CLIENT_SECRET env var is used.
    """
    if not client_secret:
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    if not client_secret:
        emit_error(
            "Provide the client secret path as an argument, or set the "
            "GOOGLE_CLIENT_SECRET environment variable."
        )

    try:
        out = login(client_secret, token_path)
    except AuthError as e:
        emit_error(str(e))

    # Point the agent at the new secret so subsequent commands just work.
    print(f"\nUse it with:  export GOOGLE_TOKENS_FILE={out}")


# --- service groups ---------------------------------------------------------

cli.add_command(gmail_group)
cli.add_command(calendar_group)
cli.add_command(drive_group)


def main():
    try:
        cli()
    except AuthError as e:
        emit_error(str(e))


if __name__ == "__main__":
    main()
