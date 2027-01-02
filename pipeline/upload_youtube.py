"""Resumable YouTube upload using a local OAuth Desktop credential."""
from __future__ import annotations

import os
import time
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
ROOT = Path(__file__).resolve().parents[1]


def youtube_client():
    secret = Path(os.environ.get("YOUTUBE_CLIENT_SECRET_FILE", ROOT / "client_secret.json")).expanduser()
    token = ROOT / "token.json"
    if not secret.exists():
        raise FileNotFoundError(f"Add your OAuth Desktop client file at {secret}")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
        token.write_text(creds.to_json(), encoding="utf-8")
    youtube = build("youtube", "v3", credentials=creds)
    try:
        mine = youtube.channels().list(part="snippet", mine=True).execute().get("items", [])
        if mine:
            snippet = mine[0]["snippet"]
            name = snippet.get("title", "")
            handle = snippet.get("customUrl", "")
            print(f"Authenticated YouTube channel: {name} {handle}".strip())
            expected = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID")
            if expected and mine[0]["id"] != expected:
                raise RuntimeError("Authenticated channel ID does not match YOUTUBE_EXPECTED_CHANNEL_ID")
            if not expected and name.casefold() != "awakening":
                raise RuntimeError("Authenticated channel title does not match Awakening; set YOUTUBE_EXPECTED_CHANNEL_ID if the channel uses a different title")
            if handle and handle.casefold().lstrip("@") != "awakening-f1x":
                raise RuntimeError("Authenticated channel handle does not match @Awakening-f1x")
    except HttpError as exc:
        if exc.resp.status == 403 and b"quotaExceeded" in exc.content:
            raise RuntimeError("YouTube API quota exceeded; stopping without retry.") from exc
        raise
    return youtube


def upload(video_path: str | Path, title: str, description: str, tags=None, category_id="27", privacy="unlisted") -> str:
    path = Path(video_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError("privacy must be private, unlisted, or public")
    youtube = youtube_client()
    request = youtube.videos().insert(
        part="snippet,status",
        body={"snippet": {"title": title[:100], "description": description, "tags": (tags or ["Awakening", "documentary"])[:500], "categoryId": category_id},
              "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}},
        media_body=MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True),
    )
    response = None
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"Upload {status.progress() * 100:.0f}%")
        except HttpError as exc:
            if exc.resp.status == 403 and b"quotaExceeded" in exc.content:
                raise RuntimeError("YouTube API quota exceeded; stopping without retry.") from exc
            if exc.resp.status >= 500:
                time.sleep(2)
                continue
            raise
    return response["id"]
