#!/usr/bin/env python3
"""One-time local OAuth setup for the Live Light Legends YouTube channel."""
import argparse
import json
import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

EXPECTED_CHANNEL_ID = "UC8V5edY-YK1KGGmQBHTnvRg"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

parser = argparse.ArgumentParser(
    description="Authorise the Live Light Legends YouTube channel and save a local OAuth token file."
)
parser.add_argument(
    "client_secrets",
    nargs="?",
    default="client_secret.json",
    help="Path to the OAuth Desktop app client JSON downloaded from Google Cloud.",
)
parser.add_argument(
    "--output",
    default="youtube_token.json",
    help="Local output path for the token JSON (must not be committed to Git).",
)
args = parser.parse_args()

client_secrets = Path(args.client_secrets).expanduser().resolve()
if not client_secrets.is_file():
    raise SystemExit(
        f"OAuth client file not found: {client_secrets}\n"
        "Download an OAuth Client ID JSON for a Desktop app from Google Cloud Console."
    )

flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES)
credentials = flow.run_local_server(
    host="localhost",
    port=0,
    open_browser=True,
    access_type="offline",
    prompt="consent",
)
if not credentials.refresh_token:
    raise SystemExit(
        "Google did not return a refresh token. Revoke this app's access in your Google Account "
        "and run this setup again with offline access and consent."
    )

youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
result = youtube.channels().list(part="id,snippet", mine=True).execute()
channels = result.get("items", [])
match = next((channel for channel in channels if channel.get("id") == EXPECTED_CHANNEL_ID), None)
if not match:
    actual = ", ".join(
        f"{c.get('snippet', {}).get('title', 'Unknown')} ({c.get('id', 'no ID')})"
        for c in channels
    ) or "none returned"
    raise SystemExit(
        "The Google account you authorised does not return the expected channel.\n"
        f"Expected: {EXPECTED_CHANNEL_ID}\nReturned: {actual}\n"
        "Sign in with the Google account that owns or manages the target channel."
    )

output = Path(args.output).expanduser().resolve()
output.write_text(credentials.to_json(), encoding="utf-8")
try:
    output.chmod(0o600)
except OSError:
    pass

token_data = json.loads(output.read_text(encoding="utf-8"))
print(f"Authorised YouTube channel: {match.get('snippet', {}).get('title')} ({EXPECTED_CHANNEL_ID})")
print(f"Saved local token details to: {output}")
print("\nAdd these values as GitHub Actions repository secrets:")
print("  YOUTUBE_CLIENT_ID     = client_id in this JSON")
print("  YOUTUBE_CLIENT_SECRET = client_secret in this JSON")
print("  YOUTUBE_REFRESH_TOKEN = refresh_token in this JSON")
print("\nDo not paste these credentials into chat or commit the JSON file.")
