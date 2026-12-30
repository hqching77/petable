import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# In-memory store for remote push reports (when petable runs on spare PC)
_REMOTE_REPORT: dict[str, Any] = {}
_REMOTE_UPDATED_AT: float = 0.0
_REMOTE_TTL_SECONDS = 120.0


def _latest_mtime(paths: list[Path]) -> float:
    latest = 0.0
    for p in paths:
        if not p.exists():
            continue
        try:
            if p.is_file():
                latest = max(latest, p.stat().st_mtime)
            elif p.is_dir():
                latest = max(latest, p.stat().st_mtime)
                for child in list(p.iterdir())[:40]:
                    try:
                        latest = max(latest, child.stat().st_mtime)
                    except OSError:
                        pass
        except OSError:
            pass
    return latest


def _tail_jsonl_text(path: Path, keys: tuple[str, ...]) -> str | None:
    if not path.exists():
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in reversed(lines[-20:]):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                for k in keys:
                    val = obj.get(k)
                    if isinstance(val, str) and val.strip():
                        return val.strip()[:100]
            except json.JSONDecodeError:
                continue
    except OSError:
        return None
    return None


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


def _status_from_activity(last_ts: float, is_running: bool) -> str:
    now = time.time()
    age = now - last_ts if last_ts > 0 else 1e9
    if age <= 120:
        return "working"
    if is_running or age <= 1800:
        return "idle"
    return "offline"


def collect_local_ai_status() -> dict[str, Any]:
    home = Path.home()
    procs = _running_process_names()

    # 1. Antigravity CLI
    agy_dir = home / ".gemini" / "antigravity-cli"
    agy_mtime = _latest_mtime(
        [
            agy_dir / "history.jsonl",
            agy_dir / "conversations",
            agy_dir / "brain",
            agy_dir / "cli.log",
        ]
    )
    agy_running = any(p in procs for p in ("antigravity", "agy", "antigravity-cli"))
    agy_last_task = _tail_jsonl_text(
        agy_dir / "history.jsonl",
        ("prompt", "text", "message", "title", "command", "input"),
    )
    agy_status = _status_from_activity(agy_mtime, agy_running)

    # 2. Codex in VSCode
    codex_dir = home / ".codex"
    codex_mtime = _latest_mtime(
        [
            codex_dir / "session_index.jsonl",
            codex_dir / "history.jsonl",
            codex_dir / "sessions",
            codex_dir / "state_5.sqlite-wal",
        ]
    )
    codex_running = any(p in procs for p in ("codex", "code"))
    codex_last_task = _tail_jsonl_text(
        codex_dir / "session_index.jsonl",
        ("thread_name", "title", "summary", "prompt"),
    ) or _tail_jsonl_text(
        codex_dir / "history.jsonl",
        ("text", "prompt", "message"),
    )
    codex_status = _status_from_activity(codex_mtime, codex_running)

    return {
        "source": "local",
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "agents": [
            {
                "id": "antigravity-cli",
                "name": "Antigravity CLI",
                "status": agy_status,
                "process_running": agy_running,
                "last_active": datetime.fromtimestamp(agy_mtime).isoformat(timespec="minutes") if agy_mtime > 0 else None,
                "last_task": agy_last_task or ("Detected local state" if agy_dir.exists() else "Not found on this machine"),
            },
            {
                "id": "codex-vscode",
                "name": "Codex (VSCode)",
                "status": codex_status,
                "process_running": codex_running,
                "last_active": datetime.fromtimestamp(codex_mtime).isoformat(timespec="minutes") if codex_mtime > 0 else None,
                "last_task": codex_last_task or ("Detected local state" if codex_dir.exists() else "Not found on this machine"),
            },
        ],
    }


def update_remote_ai_status(payload: dict[str, Any]) -> dict[str, Any]:
    global _REMOTE_REPORT, _REMOTE_UPDATED_AT
    _REMOTE_REPORT = payload
    _REMOTE_REPORT["source"] = "remote"
    _REMOTE_REPORT["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _REMOTE_UPDATED_AT = time.time()
    return _REMOTE_REPORT


def get_ai_status() -> dict[str, Any]:
    if _REMOTE_REPORT and (time.time() - _REMOTE_UPDATED_AT) <= _REMOTE_TTL_SECONDS:
        return _REMOTE_REPORT
    return collect_local_ai_status()
