"""
seed_gmail.py - put the fake test emails (with their fake attachments) into the project inbox.

Run ONCE:
    python seed_gmail.py                 # the 20 original test emails (E01-E20)
    python seed_gmail.py --inbox unseen  # the 10 unseen test emails (U01-U10) - "new mail arrives" demo

Why not just send them from a personal Gmail?
  The senders in our test set (suppliers, clients) are fictional addresses that cannot send mail,
  and sending from your own Gmail would show YOUR address as the sender. Gmail's "insert" feature
  places a message directly into the inbox with the sender details we choose - nothing is sent
  over the internet and nobody receives anything.

Each email carries a hidden header "X-PaperTrail-Id: E01" etc., so gmail_intake.py can match it
to the answer key for evaluation.
"""

import argparse
import base64
import json
import mimetypes
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime
from pathlib import Path

from gmail_auth import gmail_service

ROOT = Path(__file__).parent
ATTACH_DIR = ROOT / "sample_inbox" / "attachments"
INBOX_FILES = {"sample": "emails.json", "unseen": "unseen_emails.json", "extra": "extra_emails.json"}
PROJECT_INBOX = "demopapertrail@gmail.com"


def build_message(e: dict) -> bytes:
    msg = EmailMessage()
    msg["From"] = f'{e["sender_name"]} <{e["sender_email"]}>'
    msg["To"] = PROJECT_INBOX
    msg["Subject"] = e["subject"]
    msg["Date"] = format_datetime(datetime.fromisoformat(e["received_at"]).astimezone())
    msg["X-PaperTrail-Id"] = e["id"]
    msg.set_content(e["body"])
    for a in e["attachments"]:
        path = ATTACH_DIR / a["filename"]
        maintype, subtype = (mimetypes.guess_type(path.name)[0] or "application/octet-stream").split("/")
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    return msg.as_bytes()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Insert again even if already seeded")
    parser.add_argument("--inbox", choices=list(INBOX_FILES), default="sample",
                        help="sample = E01-E20, unseen = U01-U10, extra = X01-X10")
    parser.add_argument("--file", help="Any other email file in the same format, e.g. "
                                       "sample_inbox/enquiry_emails.json (a teammate's set). Overrides --inbox.")
    args = parser.parse_args()

    if args.file:
        email_file = ROOT / args.file
        tag = email_file.stem
    else:
        email_file = ROOT / "sample_inbox" / INBOX_FILES[args.inbox]
        tag = "" if args.inbox == "sample" else args.inbox
    if not email_file.exists():
        raise SystemExit(f"{email_file} not found.")
    marker = ROOT / "outputs" / (f"gmail_seeded_{tag}.txt" if tag else "gmail_seeded.txt")
    if marker.exists() and not args.force:
        raise SystemExit(f"These test emails were already put in the inbox ({marker.relative_to(ROOT)}).\n"
                         "To do it again anyway: python seed_gmail.py "
                         + (f"--file {args.file}" if args.file else f"--inbox {args.inbox}") + " --force")

    emails = json.loads(email_file.read_text())
    service = gmail_service(["https://www.googleapis.com/auth/gmail.insert"], "token_seed.json")

    for e in emails:
        raw = base64.urlsafe_b64encode(build_message(e)).decode()
        service.users().messages().insert(
            userId="me",
            body={"raw": raw, "labelIds": ["INBOX", "UNREAD"]},
            internalDateSource="dateHeader",
        ).execute()
        print(f"Inserted {e['id']}: {e['subject']}")

    marker.parent.mkdir(exist_ok=True)
    marker.write_text(f"Seeded {len(emails)} emails on {datetime.now():%Y-%m-%d %H:%M}\n")
    print(f"\nDone: {len(emails)} test emails are now in {PROJECT_INBOX}. Open Gmail to see them.")


if __name__ == "__main__":
    main()
