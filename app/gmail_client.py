"""
app/gmail_client.py - put an approved reply into Gmail > Drafts, or send it (Person 4, Manisha).

Both are OFF by default and need Person 1's Gmail setup (credentials.json):
    PAPERTRAIL_GMAIL_DRAFTS=1   "Save as draft" also creates a Gmail draft
    PAPERTRAIL_GMAIL_SEND=1     "Send" really sends the reply from the app
They use the same compose permission and token file as Person 1's reply_drafts.py
(token_drafts.json), so the owner signs in once.

send_reply() is only ever called from app/actions.py after a human clicked Send AND confirmed,
and only to the address the email came from. When Person 1's Gmail intake recorded which Gmail
message an email came from (outputs/gmail_seen_*.json), the reply goes into the same conversation.
"""

import base64
import json
from email.message import EmailMessage

from .config import ROOT, settings

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
TOKEN = "token_drafts.json"


def _service():
    from gmail_auth import gmail_service          # Person 1's Gmail login helper
    return gmail_service(SCOPES, TOKEN)


def _message(to: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    return msg


def _raw(msg: EmailMessage) -> str:
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def create_draft(to: str, subject: str, body: str) -> str:
    created = _service().users().drafts().create(
        userId="me", body={"message": {"raw": _raw(_message(to, subject, body))}}).execute()
    return created["id"]


def gmail_id_for(email_id: str) -> str | None:
    """Person 1 keeps 'Gmail message id -> our email id' in outputs/gmail_seen_<mode>.json."""
    for folder in {settings.outputs, ROOT / "outputs"}:
        for f in sorted(folder.glob("gmail_seen_*.json")):
            try:
                seen = json.loads(f.read_text(encoding="utf-8", errors="replace"))
            except ValueError:
                continue
            for gid, eid in seen.items():
                if eid == email_id:
                    return gid
    return None


def send_reply(to: str, subject: str, body: str, email_id: str) -> dict:
    """Send ONE reply. Threads it under the original email when the Gmail id is known."""
    service = _service()
    msg = _message(to, subject, body)
    request = {}
    gid = gmail_id_for(email_id)
    if gid:
        original = service.users().messages().get(
            userId="me", id=gid, format="metadata",
            metadataHeaders=["Message-ID", "References"]).execute()
        headers = {h["name"].lower(): h["value"] for h in original["payload"].get("headers", [])}
        if headers.get("message-id"):
            msg["In-Reply-To"] = headers["message-id"]
            msg["References"] = (headers.get("references", "") + " " + headers["message-id"]).strip()
        request["threadId"] = original.get("threadId")
    request["raw"] = _raw(msg)
    sent = service.users().messages().send(userId="me", body=request).execute()
    return {"gmail_message_id": sent.get("id"), "thread_id": sent.get("threadId"), "threaded": bool(gid)}
