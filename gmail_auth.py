"""
gmail_auth.py - log in to the project Gmail account (shared by the two Gmail scripts).

How it works, in plain words:
  - credentials.json is the app's "ID card" you downloaded from Google Cloud.
  - The first time, a browser window opens: log in as demopapertrail@gmail.com and click Allow.
    Google may warn "Google hasn't verified this app" - that is normal for a test app:
    click "Continue".
  - Google then gives us a pass, saved as a token file, so you don't log in every time.
  - credentials.json and token files are SECRET: never share or upload them (.gitignore).
  - EXPIRED PASS: while the Google app is in "Testing" mode, Google cancels these passes after
    about 7 days ("invalid_grant"). This file then deletes the old pass by itself and opens the
    browser login again - just log in as demopapertrail@gmail.com and click Allow.

Scopes = what the app may do. We ask for the minimum:
  - seed_gmail.py:   gmail.insert   (put the fake test emails into the inbox, nothing else)
  - gmail_intake.py: gmail.readonly (read emails; cannot send, delete or change anything)
  - reply_drafts.py --to-gmail: gmail.compose (create drafts; saved in its OWN token_drafts.json).
    Google's compose permission would also allow sending, but our code has no send function:
    the owner opens Gmail and clicks Send himself.
"""

from pathlib import Path

from google.auth.exceptions import RefreshError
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
    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            # Google cancelled the saved pass (normal after ~7 days in Testing mode).
            # Delete it and log in again, instead of stopping with a long error.
            print(f"The saved Gmail pass ({token_name}) has expired - logging in again.")
            token_path.unlink(missing_ok=True)
            creds = None
    if not creds or not creds.valid:
        print("A browser window will open. Log in as the PROJECT Gmail account "
              "(demopapertrail@gmail.com) and click Allow.")
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), scopes)
        creds = flow.run_local_server(port=0)
    token_path.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds)
