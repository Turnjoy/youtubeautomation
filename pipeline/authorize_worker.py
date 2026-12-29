"""Authorize YouTube analytics and Gmail scopes for the Cloudflare Worker."""
from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).resolve().parents[1]
SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]


def main():
    parser = argparse.ArgumentParser(description="Create the private secrets file for the Awakening YouTube monitor Worker.")
    parser.add_argument("--report-email", required=True, help="Address that should receive performance alerts and month-end reports")
    args = parser.parse_args()
    credential_file = ROOT / "client_secret.json"
    if not credential_file.is_file():
        raise SystemExit(f"Download a Google OAuth Desktop app JSON file to {credential_file}")
    flow = InstalledAppFlow.from_client_secrets_file(str(credential_file), SCOPES)
    credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent", include_granted_scopes="true")
    if not credentials.refresh_token:
        raise SystemExit("Google did not return a refresh token. Revoke the app from Google Account security and run this again.")
    dashboard_token = secrets.token_urlsafe(32)
    values = {
        "GOOGLE_CLIENT_ID": credentials.client_id,
        "GOOGLE_CLIENT_SECRET": credentials.client_secret,
        "GOOGLE_REFRESH_TOKEN": credentials.refresh_token,
        "REPORT_EMAIL": args.report_email,
        "DASHBOARD_TOKEN": dashboard_token,
    }
    secret_path = ROOT / ".worker-secrets.json"
    secret_path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
    print(f"Created {secret_path.name}. It is ignored by Git.")
    print("Dashboard token (save this securely; the page stores it only for the current browser session):")
    print(dashboard_token)
    print("Deploy Worker and upload these secrets with: cf deploy --secrets-file .worker-secrets.json")


if __name__ == "__main__":
    main()
