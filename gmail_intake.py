"""
gmail_intake.py - INTAKE: read the project Gmail inbox and hand each email to the triage agent.

Usage:
    python gmail_intake.py                 # read the inbox only and save it (no AI)
    python gmail_intake.py --mode rules    # read + triage with keyword rules
    python gmail_intake.py --mode agent    # read + triage with the Email Triage Agent
    python evaluate.py --suffix _gmail     # grade the Gmail run against the answer key

What intake does (plain code, no AI):
  1. Connects to Gmail with READ-ONLY permission (it cannot send, delete or change anything).
  2. Lists the emails in the inbox.
  3. For each email: reads sender, subject, date and text.
  4. Downloads attachments to inbox_attachments/<email id>/ (for Person 2's document pipeline).
  5. Turns each email into the same EmailItem "form" the agent already understands.
Then the same triage code as the sample inbox runs on them.
"""

import argparse
import base64
import json
import re
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from gmail_auth import gmail_service
from run_inbox import process
from schemas import Attachment, EmailItem

ROOT = Path(__file__).parent
SAVE_DIR = ROOT / "inbox_attachments"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def header(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")


def walk_parts(part: dict):
    """An email is a tree of parts (text, html, attachments). Visit every part."""
    yield part
    for p in part.get("parts", []) or []:
        yield from walk_parts(p)


def decode(data: str) -> str:
    return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")


def to_email_item(service, msg: dict) -> EmailItem:
    payload = msg["payload"]
    headers = payload.get("headers", [])
    name, address = parseaddr(header(headers, "From"))
    email_id = header(headers, "X-PaperTrail-Id") or f"G-{msg['id'][:8]}"

    body, attachments = "", []
    for part in walk_parts(payload):
        filename = part.get("filename")
        if filename:
            # Download the attachment and keep it for the document pipeline.
            att_id = part["body"].get("attachmentId")
            data = part["body"].get("data")
            if att_id:
                data = service.users().messages().attachments().get(
                    userId="me", messageId=msg["id"], id=att_id).execute()["data"]
            folder = SAVE_DIR / email_id
            folder.mkdir(parents=True, exist_ok=True)
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
            (folder / safe_name).write_bytes(base64.urlsafe_b64decode(data.encode()))
            attachments.append(Attachment(filename=filename, mime_type=part.get("mimeType", "")))
        elif part.get("mimeType") == "text/plain" and part["body"].get("data") and not body:
            body = decode(part["body"]["data"])

    if not body:
        body = msg.get("snippet", "")
    try:
        received = parsedate_to_datetime(header(headers, "Date")).isoformat()
    except (TypeError, ValueError):
        received = ""

    return EmailItem(id=email_id, sender_name=name or address, sender_email=address,
                     subject=header(headers, "Subject"), body=body.strip(),
                     received_at=received, attachments=attachments)


def read_inbox(max_emails: int) -> list[EmailItem]:
    service = gmail_service(SCOPES, "token.json")
    listing = service.users().messages().list(userId="me", labelIds=["INBOX"],
                                              maxResults=max_emails).execute()
    items = []
    for ref in listing.get("messages", []):
        msg = service.users().messages().get(userId="me", id=ref["id"], format="full").execute()
        items.append(to_email_item(service, msg))
    items.sort(key=lambda e: e.id)
    return items


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["none", "rules", "single", "agent"], default="none")
    parser.add_argument("--max", type=int, default=50, help="How many inbox emails to read")
    args = parser.parse_args()

    emails = read_inbox(args.max)
    (ROOT / "outputs").mkdir(exist_ok=True)
    (ROOT / "outputs" / "gmail_inbox.json").write_text(
        json.dumps([e.model_dump() for e in emails], indent=2, ensure_ascii=False))
    print(f"Read {len(emails)} emails from Gmail. Attachments saved in inbox_attachments/.")
    for e in emails:
        files = ", ".join(a.filename for a in e.attachments) or "-"
        print(f"  {e.id:<11} {e.sender_email[:34]:<35} {e.subject[:40]:<41} {files}")

    if args.mode != "none":
        process(emails, args.mode, suffix="_gmail")
        print("Next: python evaluate.py --suffix _gmail")


if __name__ == "__main__":
    main()
