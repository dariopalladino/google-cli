"""Gmail commands: list, read, search, send, reply, label, trash, delete."""

from __future__ import annotations

import base64
import email as emaillib
from typing import Any, Optional

import click
from googleapiclient.errors import HttpError

from .auth import build_service, AuthError
from .output import emit, emit_error


def _service():
    return build_service("gmail", "v1")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _walk_parts(payload: dict, parts: list[dict]) -> None:
    if not payload:
        return
    if "body" in payload and payload["body"].get("data"):
        parts.append(payload)
    for part in payload.get("parts", []):
        _walk_parts(part, parts)


def _message_text(message: dict) -> str:
    """Reconstruct readable text from a message payload (handles multipart)."""
    parts: list[dict] = []
    _walk_parts(message.get("payload", {}), parts)

    chunks: list[str] = []
    for part in parts:
        data = part.get("body", {}).get("data")
        if not data:
            continue
        raw = _b64url_decode(data)
        ctype = part.get("mimeType", "text/plain")
        if ctype.startswith("text/"):
            # Decode with the charset from the MIME type when present.
            try:
                msg = emaillib.message_from_bytes(raw)
                charset = (msg.get_content_charset() or "utf-8") if msg else "utf-8"
            except Exception:  # noqa: BLE001
                charset = "utf-8"
            chunks.append(raw.decode(charset, errors="replace"))
        else:
            # Non-text part (attachment) — note it rather than dumping bytes.
            chunks.append(f"[{ctype} attachment, {len(raw)} bytes]")
    return "\n\n".join(chunks)


def _headers(message: dict) -> dict[str, str]:
    out = {}
    for h in message.get("payload", {}).get("headers", []):
        out[h["name"]] = h["value"]
    return out


def _raw_message(to: list[str], cc: Optional[list[str]], subject: str, body: str) -> str:
    """Build a MIME message and return it base64url-encoded for Gmail's raw field."""
    msg = emaillib.EmailMessage()
    if to:
        msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg.set_content(body)
    return base64.urlsafe_b64encode(bytes(msg)).decode("ascii")


def _call(fn, *args, **kwargs):
    try:
        return fn.execute()
    except HttpError as e:
        emit_error(f"Gmail API error {e.resp.status}: {e.content.decode('utf-8', 'replace')}")


@click.group()
def gmail():
    """Gmail: read, search, send and manage messages."""


@gmail.command("list")
@click.option("--query", default="", help="Gmail search query (e.g. 'is:unread', 'from:x@y.com').")
@click.option("--max-results", default=10, show_default=True)
@click.option("--page-token", default=None)
def list_messages(query: str, max_results: int, page_token: Optional[str]):
    """List messages (newest first)."""
    svc = _service()
    req = svc.users().messages().list(userId="me", q=query or None, maxResults=max_results)
    if page_token:
        req = req(pageToken=page_token)
    res = _call(req)
    messages = [
        {"id": m["id"], "threadId": m.get("threadId"), "labelIds": m.get("labelIds", [])}
        for m in res.get("messages", [])
    ]
    emit({"messages": messages, "nextPageToken": res.get("nextPageToken")})


@gmail.command("get")
@click.argument("message_id")
def get(message_id: str):
    """Get a message's metadata and headers (not the body)."""
    svc = _service()
    res = _call(svc.users().messages().get(userId="me", id=message_id, format="metadata"))
    emit({"id": res["id"], "threadId": res.get("threadId"), "labelIds": res.get("labelIds", []),
          "headers": _headers(res)})


@gmail.command("read")
@click.argument("message_id")
def read(message_id: str):
    """Get a message's decoded body text (handles multipart)."""
    svc = _service()
    res = _call(svc.users().messages().get(userId="me", id=message_id, format="full"))
    emit({"id": res["id"], "headers": _headers(res), "body": _message_text(res)})


@gmail.command("search")
@click.argument("query")
@click.option("--max-results", default=10, show_default=True)
def search(query: str, max_results: int):
    """Search messages by Gmail query and show id + subject."""
    svc = _service()
    res = _call(svc.users().messages().list(userId="me", q=query, maxResults=max_results))
    out = []
    for m in res.get("messages", [])[:max_results]:
        full = _call(svc.users().messages().get(userId="me", id=m["id"], format="metadata"))
        out.append({"id": m["id"], "subject": _headers(full).get("Subject"),
                    "from": _headers(full).get("From")})
    emit({"results": out, "nextPageToken": res.get("nextPageToken")})


@gmail.command("send")
@click.option("--to", "to_list", multiple=True, required=True)
@click.option("--cc", "cc_list", multiple=True)
@click.option("--subject", required=True)
@click.option("--body", required=True, help="Plain-text body.")
def send(to_list: tuple[str, ...], cc_list: tuple[str, ...], subject: str, body: str):
    """Send a new email."""
    svc = _service()
    raw = _raw_message(list(to_list), list(cc_list) or None, subject, body)
    res = _call(svc.users().messages().send(userId="me", body={"raw": raw}))
    emit({"id": res["id"], "threadId": res.get("threadId"), "labelIds": res.get("labelIds", [])})


@gmail.command("reply")
@click.argument("message_id")
@click.option("--body", required=True, help="Plain-text reply body.")
def reply(message_id: str, body: str):
    """Reply to a message within its thread."""
    svc = _service()
    orig = _call(svc.users().messages().get(userId="me", id=message_id, format="full"))
    headers = _headers(orig)
    in_reply_to = headers.get("Message-ID")
    subject = (headers.get("Subject") or "").lstrip("Re: ").strip() or "(no subject)"
    to = headers.get("From")

    msg = emaillib.EmailMessage()
    if to:
        msg["To"] = to
    msg["Subject"] = f"Re: {subject}" if not subject.lower().startswith("re:") else subject
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(bytes(msg)).decode("ascii")

    res = _call(svc.users().threads().messages().send(
        userId="me", id=orig["threadId"], body={"raw": raw}))
    emit({"id": res["id"], "threadId": orig["threadId"]})


@gmail.command("modify")
@click.argument("message_id")
@click.option("--add-labels", default=None, help="Comma-separated label IDs to add.")
@click.option("--remove-labels", default=None, help="Comma-separated label IDs to remove.")
def modify(message_id: str, add_labels: Optional[str], remove_labels: Optional[str]):
    """Add/remove labels on a message (e.g. mark read, archive)."""
    svc = _service()
    body: dict[str, Any] = {}
    if add_labels:
        body["addLabelIds"] = [x.strip() for x in add_labels.split(",") if x.strip()]
    if remove_labels:
        body["removeLabelIds"] = [x.strip() for x in remove_labels.split(",") if x.strip()]
    if not body:
        emit_error("Provide --add-labels and/or --remove-labels.")
    res = _call(svc.users().messages().modify(userId="me", id=message_id, body=body))
    emit({"id": res["id"], "labelIds": res.get("labelIds", [])})


@gmail.command("trash")
@click.argument("message_id")
def trash(message_id: str):
    """Move a message to Trash (recoverable)."""
    svc = _service()
    res = _call(svc.users().messages().modify(
        userId="me", id=message_id, body={"addLabelIds": ["TRASH"]}))
    emit({"id": res["id"], "labelIds": res.get("labelIds", [])})


@gmail.command("delete")
@click.argument("message_id")
def delete(message_id: str):
    """Permanently delete a message (not recoverable)."""
    svc = _service()
    _call(svc.users().messages().delete(userId="me", id=message_id))
    emit({"deleted": message_id})


@gmail.command("labels")
def labels():
    """List all labels in the account."""
    svc = _service()
    res = _call(svc.users().labels().list(userId="me"))
    emit({"labels": res.get("labels", [])})
