"""Best-effort, asynchronous status reports for the Awakening Cloudflare Worker."""
from __future__ import annotations

import atexit
import json
import os
import queue
import threading
import time
import traceback
from pathlib import Path
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

T = TypeVar("T")
_reports: queue.Queue[tuple[str, dict[str, object]]] = queue.Queue(maxsize=256)
_start_lock = threading.Lock()
_started = False
_report_problem_logged = False


def _send_reports() -> None:
    global _report_problem_logged
    while True:
        path, payload = _reports.get()
        try:
            base_url = os.environ.get("WORKER_URL", "").strip().rstrip("/")
            secret = os.environ.get("REPORT_API_SECRET", "").strip()
            if not base_url or not secret:
                continue
            request = urllib.request.Request(
                f"{base_url}{path}",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {secret}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": "Awakening-Relay/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=1.5):
                pass
        except urllib.error.HTTPError as error:
            if not _report_problem_logged:
                print(f"Worker status reporting received HTTP {error.code}; verify WORKER_URL and REPORT_API_SECRET.")
                _report_problem_logged = True
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            if not _report_problem_logged:
                print(f"Worker status reporting is unavailable ({type(error).__name__}); local relay continues.")
                _report_problem_logged = True
        finally:
            _reports.task_done()


def _ensure_worker() -> None:
    global _started
    if _started:
        return
    with _start_lock:
        if not _started:
            threading.Thread(target=_send_reports, name="awakening-status-reporter", daemon=True).start()
            _started = True


def _finish_pending_reports() -> None:
    deadline = time.monotonic() + 2.5
    while _reports.unfinished_tasks and time.monotonic() < deadline:
        time.sleep(0.025)


atexit.register(_finish_pending_reports)


def _queue_report(path: str, payload: dict[str, object]) -> None:
    try:
        _ensure_worker()
        _reports.put_nowait((path, payload))
    except Exception:
        pass


def redact_sensitive(value: str) -> str:
    """Remove known environment secret values before local or remote persistence."""
    result = str(value or "")
    for key, secret in os.environ.items():
        if secret and len(secret) >= 8 and any(part in key.upper() for part in ("KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")):
            result = result.replace(secret, "[REDACTED]")
    return result


def report_status(agent_name: str, stage: str, topic: str, status: str, message: str = "") -> None:
    """Queue a best-effort report. Missing configuration or network never fails a pipeline."""
    if status not in {"running", "passed", "failed"} or stage not in {"youtube", "book", "utility"}:
        return
    safe_message = redact_sensitive(message)[:2000]
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agent_name": str(agent_name)[:80],
        "stage": stage,
        "current_topic": str(topic or "")[:300],
        "status": status,
        "message": safe_message,
        "retry_passed": "false",
    }
    _queue_report("/api/report", payload)


def sync_relay_state(state: dict[str, object]) -> None:
    """Queue a compact checkpoint snapshot for the authenticated dashboard."""
    snapshot = json.loads(json.dumps(state, ensure_ascii=False))
    snapshot["last_error"] = redact_sensitive(str(snapshot.get("last_error", "")))[:2000]
    _queue_report("/api/relay/state", {"relay_state": snapshot})


def get_relay_control() -> dict[str, object] | None:
    """Read the latest dashboard control command without failing the local run offline."""
    base_url = os.environ.get("WORKER_URL", "").strip().rstrip("/")
    token = os.environ.get("DASHBOARD_TOKEN", "").strip()
    if not token:
        try:
            values = json.loads((Path(__file__).resolve().parents[1] / ".worker-secrets.json").read_text(encoding="utf-8"))
            token = str(values.get("DASHBOARD_TOKEN", "")).strip()
        except (OSError, json.JSONDecodeError, AttributeError):
            token = ""
    if not base_url or not token:
        return None
    try:
        request = urllib.request.Request(
            f"{base_url}/api/relay",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "Awakening-Relay/1.0",
            },
        )
        with urllib.request.urlopen(request, timeout=2.0) as response:
            body = json.loads(response.read())
            return body.get("control") if isinstance(body, dict) else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def run_reported(agent_name: str, stage: str, topic: str, operation: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run one pipeline role and report its lifecycle while preserving its return/errors."""
    report_status(agent_name, stage, topic, "running")
    try:
        result = operation(*args, **kwargs)
    except Exception:
        report_status(agent_name, stage, topic, "failed", traceback.format_exc()[-2000:])
        raise
    report_status(agent_name, stage, topic, "passed")
    return result
