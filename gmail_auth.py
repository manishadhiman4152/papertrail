"""
gmail_auth.py - log in to the project Gmail account (shared by the two Gmail scripts).

How it works, in plain words:
  - credentials.json is the app's "ID card" you downloaded from Google Cloud.
  - The first time, a browser window opens: log in as demopapertrail@gmail.com and click Allow.
    Google may warn "Google hasn't verified this app" - that is normal for a test app:
    click "Continue".
  - Google then gives us a pass, saved as a token file, so you don't log in every time.
  - credentials.json and token files are SECRET: never share or upload them (.gitignore).

Scopes = what the app may do. We ask for the minimum:
  - seed_gmail.py:   gmail.insert   (put the fake test emails into the inbox, nothing else)
  - gmail_intake.py: gmail.readonly (read emails; cannot send, delete or change anything)
  - reply_drafts.py --to-gmail: gmail.compose (create drafts; saved in its OWN token_drafts.json).
    Google's compose permission would also allow sending, but our code has no send function:
    the owner opens Gmail and clicks Send himself.
"""

from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).parent
CREDENTIALS = ROOT / "credentials.json"


def gmail_service(scopes: list[str], token_name: str):
    if not CREDENTIALS.exists():
        raise SystemExit("credentials.json not found. Put it in the papertrail-email folder.")
    token_path = ROOT / token_name
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            print("A browser window will open. Log in as the PROJECT Gmail account and click Allow.")
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), scopes)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds)
