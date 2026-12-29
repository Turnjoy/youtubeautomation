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
    credentials = flow.run_local_server(
        port=0,
        open_browser=True,
        authorization_prompt_message="Open this Google sign-in URL if the browser does not open automatically:\n{url}",
        success_message="Google authorization is complete. You can close this browser tab.",
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
    )
    if not credentials.refresh_token:
        raise SystemExit("Google did not return a refresh token. Revoke the app from Google Account security and run this again.")
    dashboard_token = secrets.token_urlsafe(32)
    secret_path = ROOT / ".worker-secrets.json"
    env_path = ROOT / ".env"
    existing = {}
    if secret_path.is_file():
        try:
            existing = json.loads(secret_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    env_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    env_values = {
        line.split("=", 1)[0].strip(): line.split("=", 1)[1].strip().strip("\"'")
        for line in env_lines
        if "=" in line and not line.lstrip().startswith("#")
    }
    report_api_secret = existing.get("REPORT_API_SECRET") or env_values.get("REPORT_API_SECRET") or secrets.token_urlsafe(36)
    values = {
        "GOOGLE_CLIENT_ID": credentials.client_id,
        "GOOGLE_CLIENT_SECRET": credentials.client_secret,
        "GOOGLE_REFRESH_TOKEN": credentials.refresh_token,
        "REPORT_EMAIL": args.report_email,
        "DASHBOARD_TOKEN": dashboard_token,
        "REPORT_API_SECRET": report_api_secret,
    }
    secret_path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
    env_updates = {
        "WORKER_URL": "https://awakening-youtube-monitor.turnjoyawakening.workers.dev",
        "REPORT_API_SECRET": report_api_secret,
    }
    written = set()
    updated_lines = []
    for line in env_lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in env_updates:
            if key not in written:
                updated_lines.append(f"{key}={env_updates[key]}")
                written.add(key)
        else:
            updated_lines.append(line)
    updated_lines.extend(f"{key}={value}" for key, value in env_updates.items() if key not in written)
    env_path.write_text("\n".join(updated_lines).rstrip() + "\n", encoding="utf-8")
    print(f"Created {secret_path.name}. It is ignored by Git.")
    print("Dashboard token (save this securely; the page stores it only for the current browser session):")
    print(dashboard_token)
    print("Deploy Worker and upload these secrets with: cf deploy --secrets-file .worker-secrets.json")


if __name__ == "__main__":
    main()
