"""
gmail_intake.py - INTAKE: read the project Gmail inbox and hand each NEW email to the triage agent.

Usage:
    python gmail_intake.py                     # just list what is in the inbox (no AI, nothing saved as done)
    python gmail_intake.py --mode agent        # triage only the NEW emails with the Email Triage Agent
    python gmail_intake.py --mode agent --watch 60   # keep checking every 60 seconds (Ctrl + C to stop)
    python gmail_intake.py --mode agent --all  # process EVERY inbox email again (start over)
    python evaluate.py --suffix _gmail         # grade the Gmail run against the answer key

What intake does (plain code, no AI):
  1. Connects to Gmail with READ-ONLY permission (it cannot send, delete or change anything).
  2. Lists the emails in the inbox (incoming only - never our own drafts or sent replies).
  3. Task #34 - NEW EMAILS ONLY: it skips every email it has already processed.
     Because the permission is read-only, we cannot mark emails as "read" in Gmail.
     So intake keeps its own list of finished emails in outputs/gmail_seen_<mode>.json
     (like an HR "applications already screened" list). Delete that file, or use --all, to start over.
  4. For each new email: reads sender, subject, date and text, and downloads attachments
     to inbox_attachments/<email id>/ (for Person 2's document pipeline).
  5. Turns each email into the same EmailItem "form" the agent already understands, and runs triage.
     New results are ADDED to the results saved earlier (outputs/results_<mode>_gmail.jsonl).
"""

import argparse
import base64
import json
import re
import time
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from gmail_auth import gmail_service
from run_inbox import process
from schemas import Attachment, EmailItem

ROOT = Path(__file__).parent
OUT = ROOT / "outputs"
SAVE_DIR = ROOT / "inbox_attachments"
INBOX_FILE = OUT / "gmail_inbox.json"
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


# ----- Task #34: remember which emails are already done -----

def seen_file(mode: str) -> Path:
    return OUT / f"gmail_seen_{mode}.json"


def load_seen(mode: str) -> dict:
    """Gmail message id -> our email id, for every email this mode already processed."""
    path = seen_file(mode)
    return json.loads(path.read_text()) if path.exists() else {}


def save_seen(mode: str, seen: dict):
    seen_file(mode).write_text(json.dumps(seen, indent=2))


def list_inbox_ids(service, max_emails: int) -> list[str]:
    # Only INCOMING mail: never our own drafts or sent replies (they can sit in an inbox conversation).
    listing = service.users().messages().list(userId="me", labelIds=["INBOX"], q="-in:drafts -in:sent",
                                              maxResults=max_emails).execute()
    return [ref["id"] for ref in listing.get("messages", [])]


def fetch(service, gmail_ids: list[str]) -> list[tuple[str, EmailItem]]:
    """Download the full emails (and their attachments) for these Gmail ids only."""
    items = []
    for gid in gmail_ids:
        msg = service.users().messages().get(userId="me", id=gid, format="full").execute()
        if {"DRAFT", "SENT"} & set(msg.get("labelIds", [])):
            continue   # double check: our own draft or sent reply is not an incoming email
        items.append((gid, to_email_item(service, msg)))
    items.sort(key=lambda pair: pair[1].id)
    return items


def save_inbox_copy(emails: list[EmailItem]):
    """Keep outputs/gmail_inbox.json up to date (review_projects.py and file_documents.py read it)."""
    known = {}
    if INBOX_FILE.exists():
        known = {e["id"]: e for e in json.loads(INBOX_FILE.read_text())}
    for e in emails:
        known[e.id] = e.model_dump()
    INBOX_FILE.write_text(json.dumps(sorted(known.values(), key=lambda e: e["id"]),
                                     indent=2, ensure_ascii=False))


def print_list(emails: list[EmailItem]):
    for e in emails:
        files = ", ".join(a.filename for a in e.attachments) or "-"
        print(f"  {e.id:<11} {e.sender_email[:34]:<35} {e.subject[:40]:<41} {files}")


def check_once(service, mode: str, max_emails: int, process_all: bool) -> int:
    """One round: find new inbox emails, triage them, remember them. Returns how many were new."""
    OUT.mkdir(exist_ok=True)
    inbox_ids = list_inbox_ids(service, max_emails)

    if mode == "none":
        pairs = fetch(service, inbox_ids)
        emails = [e for _, e in pairs]
        save_inbox_copy(emails)
        print(f"Read {len(emails)} emails from Gmail (list only, nothing triaged).")
        print_list(emails)
        return len(emails)

    seen = {} if process_all else load_seen(mode)
    new_ids = [gid for gid in inbox_ids if gid not in seen]
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] Inbox: {len(inbox_ids)} emails, already processed: {len(inbox_ids) - len(new_ids)}, "
          f"new: {len(new_ids)}")
    if not new_ids:
        return 0

    pairs = fetch(service, new_ids)
    emails = [e for _, e in pairs]
    save_inbox_copy(emails)
    print("New emails:")
    print_list(emails)
    process(emails, mode, suffix="_gmail", merge=not process_all, keep_ids=set(seen.values()))

    # Remember them only AFTER triage finished, so a crash never "loses" an email.
    for gid, e in pairs:
        seen[gid] = e.id
    save_seen(mode, seen)
    return len(new_ids)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["none", "rules", "single", "agent"], default="none")
    parser.add_argument("--max", type=int, default=50, help="How many inbox emails to look at")
    parser.add_argument("--all", action="store_true", help="Process every inbox email again")
    parser.add_argument("--watch", type=int, default=0, metavar="SECONDS",
                        help="Keep checking for new emails every N seconds (Ctrl + C to stop)")
    args = parser.parse_args()

    service = gmail_service(SCOPES, "token.json")
    check_once(service, args.mode, args.max, args.all)

    if args.watch and args.mode != "none":
        print(f"\nWatching the inbox every {args.watch} seconds. Press Ctrl + C to stop.")
        try:
            while True:
                time.sleep(args.watch)
                check_once(service, args.mode, args.max, process_all=False)
        except KeyboardInterrupt:
            print("\nStopped watching.")

    if args.mode != "none":
        print("Next: python evaluate.py --suffix _gmail   (or --inbox unseen --suffix _gmail for U01-U10)")


if __name__ == "__main__":
    main()
