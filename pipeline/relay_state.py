"""Durable local checkpoints and dashboard controls for the daily relay."""
from __future__ import annotations

import json
import re
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar

from pipeline.lessons import agent_prompt_context
from pipeline.reporter import redact_sensitive, report_status, sync_relay_state

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "state" / "relay_state.json"
T = TypeVar("T")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_state() -> dict[str, Any]:
    try:
        current = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        current = {}
    defaults: dict[str, Any] = {
        "active_topic": "",
        "current_role": "",
        "completed_roles": [],
        "failed_role": "",
        "last_error": "",
        "paused": False,
        "next_topic_override": "",
        "updated_at": _now(),
        "episodes_completed_this_week": 0,
        "week_key": datetime.now().strftime("%G-W%V"),
        "remote_revision": 0,
    }
    defaults.update(current if isinstance(current, dict) else {})
    if not isinstance(defaults.get("completed_roles"), list):
        defaults["completed_roles"] = []
    return defaults


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = _now()
    temporary = STATE_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(STATE_PATH)
    sync_relay_state(state)


def start_topic(state: dict[str, Any], topic: str, workflow: str = "youtube") -> None:
    if state.get("active_topic") != topic or state.get("workflow") != workflow:
        state.update({"active_topic": topic, "workflow": workflow, "current_role": "", "completed_roles": [], "fallback_roles": [], "failed_role": "", "last_error": "", "package_status": "running"})
    current_week = datetime.now().strftime("%G-W%V")
    if state.get("week_key") != current_week:
        state["week_key"] = current_week
        state["episodes_completed_this_week"] = 0
    save_state(state)


def _apply_remote(state: dict[str, Any], remote: dict[str, Any] | None) -> None:
    if not remote:
        return
    revision = int(remote.get("revision", 0) or 0)
    if revision <= int(state.get("remote_revision", 0) or 0):
        return
    action = remote.get("action")
    if action == "pause":
        state["paused"] = True
    elif action == "resume":
        state["paused"] = False
    elif action == "retry_role":
        role = str(remote.get("role", ""))
        if role:
            state["completed_roles"] = [item for item in state["completed_roles"] if item != role]
            state["fallback_roles"] = [item for item in state.get("fallback_roles", []) if item != role]
            if role in {"Voice Producer", "Visual Producer"}:
                state["completed_roles"] = [item for item in state["completed_roles"] if item != "Video Assembler"]
                state["requested_role"] = role
            elif role == "Video Assembler":
                state["requested_role"] = role
            if role in {"Voice Producer", "Visual Producer", "Video Assembler"}:
                state["completed_roles"] = [
                    item for item in state["completed_roles"]
                    if item not in {"Video Ready Collector", "YouTube Uploader"}
                ]
            state["current_role"] = role
            state["failed_role"] = ""
            state["last_error"] = ""
    elif action == "set_topic":
        state["next_topic_override"] = str(remote.get("topic", "")).strip()[:300]
    elif action == "clear_failure":
        state["failed_role"] = ""
        state["last_error"] = ""
    state["remote_revision"] = revision
    save_state(state)


def sync_controls(state: dict[str, Any]) -> None:
    from pipeline.reporter import get_relay_control
    try:
        _apply_remote(state, get_relay_control())
    except Exception:
        pass


def wait_if_paused(state: dict[str, Any]) -> None:
    while True:
        sync_controls(state)
        if not state.get("paused"):
            return
        time.sleep(15)


class RelayRoleFailed(Exception):
    """A role failed; the checkpoint is saved and the caller should stop this run."""


def run_role(state: dict[str, Any], role: str, stage: str, topic: str, operation: Callable[..., T], *args: Any, skip_value: Any = None, **kwargs: Any) -> T:
    sync_controls(state)
    wait_if_paused(state)
    if role in state["completed_roles"]:
        return skip_value
    state["current_role"] = role
    state["failed_role"] = ""
    state["last_error"] = ""
    save_state(state)
    report_status(role, stage, topic, "running")
    try:
        with agent_prompt_context(role):
            result = operation(*args, **kwargs)
    except Exception:
        detail = redact_sensitive(traceback.format_exc())[-2000:]
        summary = detail.strip().splitlines()[-1] if detail.strip() else "Unknown role error"
        gemini_code = re.search(r"Gemini HTTP (\d+)", detail)
        gemini_message = re.search(r'"message"\s*:\s*"([^"\r\n]+)', detail)
        if gemini_code:
            summary = f"Gemini API HTTP {gemini_code.group(1)}"
            if gemini_message:
                summary += f": {gemini_message.group(1)}"
        else:
            error_lines = [line.strip() for line in detail.splitlines() if re.match(r"^[\w.]+(?:Error|Exception):", line.strip())]
            if error_lines:
                summary = error_lines[-1]
        state["failed_role"] = role
        state["last_error"] = detail
        state["current_role"] = role
        save_state(state)
        report_status(role, stage, topic, "failed", detail)
        print(f"{role} error: {summary[:500]}")
        raise RelayRoleFailed(f"{role} failed; saved checkpoint for the next daily run")
    state["completed_roles"].append(role)
    state["current_role"] = ""
    state["failed_role"] = ""
    state["last_error"] = ""
    save_state(state)
    report_status(role, stage, topic, "passed")
    return result
