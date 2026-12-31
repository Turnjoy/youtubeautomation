"""Load owner-approved lessons for the current pipeline run."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_current_agent: ContextVar[str | None] = ContextVar("current_relay_agent", default=None)
_active_lessons: tuple[dict[str, str], ...] = ()
_load_attempted = False


def load_active_lessons() -> None:
    """Fetch lessons once per process; offline failures warn and leave the relay usable."""
    global _active_lessons, _load_attempted
    if _load_attempted:
        return
    _load_attempted = True

    base_url = os.environ.get("WORKER_URL", "").strip().rstrip("/")
    token = os.environ.get("DASHBOARD_TOKEN", "").strip()
    if not base_url or not token:
        print("Warning: shared lessons unavailable (WORKER_URL or DASHBOARD_TOKEN is missing); continuing without them.")
        return

    request = urllib.request.Request(
        f"{base_url}/api/boss/lessons",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "Awakening-Relay/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=3.0) as response:
            payload = response.read(1_000_001)
        if len(payload) > 1_000_000:
            raise ValueError("lesson response exceeded the size limit")
        data = json.loads(payload)
        entries = data.get("lessons") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ValueError("lesson response did not contain a lessons list")
        lessons = []
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("enabled") is not True:
                continue
            target = entry.get("target")
            message = entry.get("message")
            timestamp = entry.get("timestamp")
            if isinstance(target, str) and isinstance(message, str) and message.strip():
                lessons.append({
                    "target": target,
                    "message": message.strip(),
                    "timestamp": timestamp if isinstance(timestamp, str) else "",
                })
        _active_lessons = tuple(lessons)
    except urllib.error.HTTPError as error:
        print(f"Warning: shared lessons unavailable (Worker returned HTTP {error.code}); continuing without them.")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        print(f"Warning: shared lessons unavailable ({type(error).__name__}); continuing without them.")


def active_lesson_instructions(agent_name: str | None) -> str:
    if not agent_name:
        return ""
    ordered = sorted(_active_lessons, key=lambda lesson: lesson["timestamp"])
    global_rules = [lesson["message"] for lesson in ordered if lesson["target"] == "all"]
    agent_rules = [lesson["message"] for lesson in ordered if lesson["target"] == agent_name]
    sections = []
    if global_rules:
        sections.append("GLOBAL OWNER RULES:\n" + "\n".join(f"- {message}" for message in global_rules))
    if agent_rules:
        sections.append(f"OWNER RULES FOR {agent_name}:\n" + "\n".join(f"- {message}" for message in agent_rules))
    return "\n\n".join(sections)


def system_prompt_with_lessons(system_prompt: str) -> str:
    lessons = active_lesson_instructions(_current_agent.get())
    return f"{system_prompt}\n\n{lessons}" if lessons else system_prompt


@contextmanager
def agent_prompt_context(agent_name: str) -> Iterator[None]:
    token = _current_agent.set(agent_name)
    try:
        yield
    finally:
        _current_agent.reset(token)
