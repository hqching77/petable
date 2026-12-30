import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# The downloadable reporter supplies both local session detectors.
sys.path.append(str(Path(__file__).resolve().parents[2]))
from scripts.report_ai_status import collect_agy_sessions, collect_codex_sessions  # noqa: E402

# In-memory store for remote push reports (when petable runs on spare PC)
_REMOTE_REPORT: dict[str, Any] = {}
_REMOTE_UPDATED_AT: float = 0.0
_REMOTE_TTL_SECONDS = 120.0


def _running_process_names() -> set[str]:
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Process | Select-Object -ExpandProperty ProcessName"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return {line.strip().lower() for line in proc.stdout.splitlines() if line.strip()}
    except Exception:
        return set()


def collect_local_ai_status() -> dict[str, Any]:
    procs = _running_process_names()

    agy_agent, agy_sessions = collect_agy_sessions(procs)
    codex_agent, codex_sessions = collect_codex_sessions(procs)
    all_sessions = agy_sessions + codex_sessions
    all_sessions.sort(key=lambda s: (s["state"] != "waiting", -s["updated_ts"]))

    return {
        "source": "local",
        "connected": bool(all_sessions),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "sessions": all_sessions,
        "agents": [agy_agent, codex_agent],
    }


def update_remote_ai_status(payload: dict[str, Any]) -> dict[str, Any]:
    global _REMOTE_REPORT, _REMOTE_UPDATED_AT
    _REMOTE_REPORT = payload
    _REMOTE_REPORT["source"] = "remote"
    _REMOTE_REPORT["connected"] = True
    _REMOTE_REPORT["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _REMOTE_UPDATED_AT = time.time()
    return _REMOTE_REPORT


def get_ai_status() -> dict[str, Any]:
    if _REMOTE_REPORT and (time.time() - _REMOTE_UPDATED_AT) <= _REMOTE_TTL_SECONDS:
        return _REMOTE_REPORT
    return collect_local_ai_status()
