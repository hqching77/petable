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
    """Normalize session items from either new or legacy reporters so UI always has full fields."""
    sessions = payload.get("sessions")
    if isinstance(sessions, list):
        normalized: list[dict[str, Any]] = []
        for s in sessions:
            if not isinstance(s, dict):
                continue
            item = dict(s)
            agent_id = item.get("agent_id") or (
                "antigravity-cli" if "agy" in str(item.get("id", "")).lower() or "antigravity" in str(item.get("agent", "")).lower() else "codex-vscode"
            )
            item["agent_id"] = agent_id
            item["agent_name"] = item.get("agent_name") or ("AGY" if agent_id == "antigravity-cli" else "Codex")
            item["agent"] = item.get("agent") or ("Antigravity CLI" if agent_id == "antigravity-cli" else "Codex (VSCode)")
            raw_state = item.get("state") or item.get("status") or "done"
            if raw_state == "idle":
                raw_state = "done"
            item["state"] = raw_state
            item["status"] = raw_state
            if not item.get("state_label"):
                item["state_label"] = (
                    "Replying..." if raw_state == "working" else "Needs input" if raw_state == "waiting" else "Done replying"
                )
            workspace = item.get("workspace") or item.get("directory") or ""
            item["workspace"] = workspace
            item["directory"] = workspace
            title = item.get("display_name") or item.get("title") or item.get("session_name") or workspace or str(item.get("id", ""))[:10]
            item["title"] = title
            item["display_name"] = item.get("display_name") or title
            summary = item.get("summary") or item.get("last_message") or item["state_label"]
            item["last_message"] = item.get("last_message") or summary
            item["summary"] = summary
            item["full_reply"] = item.get("full_reply") or item["last_message"]
            item["updated_at"] = item.get("updated_at") or item.get("last_active") or payload.get("updated_at")
            item["last_active"] = item.get("last_active") or item["updated_at"]
            normalized.append(item)
        return normalized

    synthesized: list[dict[str, Any]] = []
    for ag in payload.get("agents") or []:
        st = ag.get("status") or "offline"
        if st == "working":
            state, label = "working", "Replying..."
        elif st == "idle":
            state, label = "done", "Done replying"
        else:
            state, label = "offline", "Offline"
        agent_id = ag.get("id") or "agent"
        synthesized.append(
            {
                "id": f"legacy:{agent_id}",
                "agent_id": agent_id,
                "agent_name": "AGY" if "antigravity" in str(agent_id) else "Codex",
                "agent": ag.get("name") or agent_id,
                "title": ag.get("last_task") or ag.get("name") or "Session",
                "display_name": ag.get("name") or "Session",
                "workspace": "",
                "directory": "",
                "state": state,
                "status": state,
                "state_label": label,
                "last_message": ag.get("last_task") or label,
                "summary": ag.get("last_task") or label,
                "full_reply": ag.get("last_task") or "No reply yet.",
                "updated_at": ag.get("last_active") or payload.get("updated_at"),
                "last_active": ag.get("last_active") or payload.get("updated_at"),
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
