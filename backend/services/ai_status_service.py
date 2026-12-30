import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# Reuse the standalone multi-session collector when running in local/auto mode
_SCRIPTS_DIR = str(Path(__file__).resolve().parent.parent.parent / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from report_ai_status import collect_local_ai_status as _collect_sessions  # noqa: E402

# In-memory store for remote push reports (when petable runs on spare PC)
_REMOTE_REPORT: dict[str, Any] = {}
_REMOTE_UPDATED_AT: float = 0.0
_REMOTE_TTL_SECONDS = 120.0


def collect_local_ai_status() -> dict[str, Any]:
    data = _collect_sessions()
    data["source"] = "local"
    data["connected"] = True
    return data


def _normalize_sessions(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """If an older reporter pushed only `agents` without `sessions`, synthesize fallback session rows."""
    sessions = payload.get("sessions")
    if isinstance(sessions, list):
        return sessions
    synthesized: list[dict[str, Any]] = []
    for ag in payload.get("agents") or []:
        st = ag.get("status") or "offline"
        if st == "working":
            state, label = "working", "Replying..."
        elif st == "idle":
            state, label = "done", "Done replying"
        else:
            state, label = "offline", "Offline"
        synthesized.append(
            {
                "id": f"legacy:{ag.get('id', 'agent')}",
                "agent_id": ag.get("id") or "agent",
                "agent_name": "AGY" if "antigravity" in str(ag.get("id", "")) else "Codex",
                "title": ag.get("last_task") or ag.get("name") or "Session",
                "workspace": "",
                "state": state,
                "state_label": label,
                "last_message": "Update report_ai_status.py on Main PC for multi-session view",
                "updated_at": ag.get("last_active") or payload.get("updated_at"),
                "updated_ts": 0,
            }
        )
    return synthesized


def update_remote_ai_status(payload: dict[str, Any]) -> dict[str, Any]:
    global _REMOTE_REPORT, _REMOTE_UPDATED_AT
    report = dict(payload)
    report["source"] = "remote"
    report["connected"] = True
    report["updated_at"] = datetime.now().isoformat(timespec="seconds")
    report["sessions"] = _normalize_sessions(report)
    _REMOTE_REPORT = report
    _REMOTE_UPDATED_AT = time.time()
    return _REMOTE_REPORT


def _waiting_remote_status(stale: bool = False) -> dict[str, Any]:
    host = _REMOTE_REPORT.get("host") if stale else None
    last_seen = _REMOTE_REPORT.get("updated_at") if stale else None
    msg = (
        f"Main PC offline (last {last_seen.split('T')[-1]})"
        if stale and last_seen
        else "Waiting for Main PC reporter..."
    )
    return {
        "source": "remote",
        "connected": False,
        "host": host,
        "updated_at": last_seen,
        "agents": [
            {
                "id": "antigravity-cli",
                "name": "Antigravity CLI",
                "status": "offline",
                "process_running": False,
                "working_count": 0,
                "waiting_count": 0,
                "done_count": 0,
                "session_count": 0,
                "last_active": None,
                "last_task": msg,
            },
            {
                "id": "codex-vscode",
                "name": "Codex (VSCode)",
                "status": "offline",
                "process_running": False,
                "working_count": 0,
                "waiting_count": 0,
                "done_count": 0,
                "session_count": 0,
                "last_active": None,
                "last_task": msg,
            },
        ],
        "sessions": [],
    }


def get_ai_status() -> dict[str, Any]:
    mode = os.getenv("AI_STATUS_MODE", "auto").strip().lower()
    if _REMOTE_REPORT:
        if (time.time() - _REMOTE_UPDATED_AT) <= _REMOTE_TTL_SECONDS:
            return _REMOTE_REPORT
        if mode == "remote":
            return _waiting_remote_status(stale=True)
    if mode == "remote":
        return _waiting_remote_status(stale=False)
    return collect_local_ai_status()
