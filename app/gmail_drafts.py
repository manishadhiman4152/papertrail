"""
app/gmail_drafts.py - optional: put an approved reply into Gmail > Drafts. It never sends.

Off by default. Turn on with PAPERTRAIL_GMAIL_DRAFTS=1 in .env after Person 1's Gmail setup
(credentials.json). Uses the same compose permission and token file as reply_drafts.py
(token_drafts.json), and only ever calls drafts().create - the owner sends from Gmail himself.
"""

import base64
from email.message import EmailMessage


def create_draft(to: str, subject: str, body: str) -> str:
    from gmail_auth import gmail_service          # Person 1's Gmail login helper

    writer = gmail_service(["https://www.googleapis.com/auth/gmail.compose"], "token_drafts.json")
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    created = writer.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return created["id"]
