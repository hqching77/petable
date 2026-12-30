import json
import re
import subprocess
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

# In-memory store for remote push reports (when petable runs on spare PC)
_REMOTE_REPORT: dict[str, Any] = {}
_REMOTE_UPDATED_AT: float = 0.0
_REMOTE_TTL_SECONDS = 120.0


def _clean_reply_text(text: str | None) -> str:
    if not text:
        return ""
    # Replace markdown file links [App.jsx](file:///C:/...) with just App.jsx
    cleaned = re.sub(r"\[([^\]]+)\]\(file:///[^)]+\)", r"\1", text)
    # Strip any remaining raw file:/// paths
    cleaned = re.sub(r"file:///[^\s\)\]]+", "", cleaned)
    return cleaned.strip()


def _first_sentence(text: str | None) -> str:
    cleaned = _clean_reply_text(text)
    if not cleaned:
        return ""
    cleaned = re.sub(r"[*`#]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    m = re.match(r"^(.+?[.!?。！？])(?:\s|$)", cleaned)
    if m and len(m.group(1)) >= 6:
        return m.group(1)[:140]
    return cleaned[:140]


def _dir_basename(path_str: str | None) -> str:
    if not path_str:
        return ""
    p = path_str.replace("\\", "/").rstrip("/")
    return p.split("/")[-1] if p else ""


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


def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                t = item.get("text") or item.get("output_text") or item.get("content")
                if isinstance(t, str):
                    parts.append(t)
        return "\n".join(p.strip() for p in parts if p and p.strip()).strip()
    return ""


def _collect_codex_sessions(codex_dir: Path, is_running: bool) -> list[dict[str, Any]]:
    sessions: list[dict[str, Any]] = []
    if not codex_dir.exists():
        return sessions

    # Map session id -> thread_name from session_index.jsonl
    index_names: dict[str, str] = {}
    idx_file = codex_dir / "session_index.jsonl"
    if idx_file.exists():
        try:
            for line in idx_file.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
                try:
                    obj = json.loads(line)
                    sid = str(obj.get("id") or obj.get("session_id") or "")
                    name = str(obj.get("thread_name") or obj.get("title") or "").strip()
                    if sid and name:
                        index_names[sid] = name
                except json.JSONDecodeError:
                    pass
        except OSError:
            pass

    sessions_root = codex_dir / "sessions"
    if not sessions_root.exists():
        return sessions

    try:
        files = sorted(sessions_root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:5]
    except OSError:
        files = []

    for f in files:
        try:
            mtime = f.stat().st_mtime
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        cwd = ""
        sid = f.stem
        last_reply = ""
        for line in lines[:25]:
            try:
                obj = json.loads(line)
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
                if not cwd and isinstance(payload, dict) and payload.get("cwd"):
                    cwd = str(payload["cwd"])
                if isinstance(payload, dict) and payload.get("id") and obj.get("type") == "session_meta":
                    sid = str(payload["id"])
            except json.JSONDecodeError:
                pass

        for line in reversed(lines[-120:]):
            try:
                obj = json.loads(line)
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else obj
                if not isinstance(payload, dict):
                    continue
                role = payload.get("role") or obj.get("role")
                ev_type = payload.get("type") or obj.get("type")
                if role == "assistant" or ev_type in ("agent_message", "assistant_message"):
                    txt = _extract_text_from_content(payload.get("content") or payload.get("message") or payload.get("text"))
                    if txt:
                        last_reply = txt[:4000]
                        break
            except json.JSONDecodeError:
                pass

        sessions.append(
            {
                "id": f"codex:{sid}",
                "agent": "Codex (VSCode)",
                "agent_id": "codex-vscode",
                "directory": _dir_basename(cwd) or "codex",
                "cwd": cwd,
                "session_name": index_names.get(sid) or _dir_basename(cwd) or sid[:12],
                "status": _status_from_activity(mtime, is_running),
                "last_active": datetime.fromtimestamp(mtime).isoformat(timespec="minutes"),
                "summary": _first_sentence(last_reply) or "Active Codex session",
                "full_reply": _clean_reply_text(last_reply) or "No assistant reply recorded yet.",
            }
        )
    return sessions


def _extract_project_dir(text: str) -> str:
    # Unescape JSON-style double backslashes and ignore \n / \r
    clean = text.replace("\\\\", "/").replace("\\n", " ").replace("\\r", " ")
    for m in re.finditer(r"([A-Za-z]:/[^\"'<>\s\)\]\\,;]+)", clean):
        raw = m.group(1).rstrip("/")
        low = raw.lower()
        if any(skip in low for skip in (".gemini", ".local", "antigravity-cli", "appdata", "program files", "windows/system32")):
            continue
        parts = [p for p in raw.split("/") if p]
        for idx, part in enumerate(parts):
            if part.lower() in ("2025", "2026", "2027", "projects", "repos", "code", "workspace") and idx + 1 < len(parts):
                return parts[idx + 1]
        if len(parts) >= 2 and "." in parts[-1]:
            return parts[-2]
        if parts:
            return parts[-1]
    return ""


def _active_agy_presence_ids(agy_dir: Path) -> set[str]:
    """Return conversation UUIDs referenced by live presence files (modified within 5 min)."""
    ids: set[str] = set()
    presence_dir = agy_dir / "presence"
    if not presence_dir.exists():
        return ids
    now = time.time()
    uuid_re = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
    try:
        for p in presence_dir.iterdir():
            try:
                if (now - p.stat().st_mtime) > 300:
                    continue
                for m in uuid_re.findall(p.name):
                    ids.add(m.lower())
                if p.is_file() and p.stat().st_size < 65536:
                    txt = p.read_text(encoding="utf-8", errors="replace")
                    for m in uuid_re.findall(txt):
                        ids.add(m.lower())
            except OSError:
                continue
    except OSError:
        pass
    return ids


def _collect_agy_sessions(agy_dir: Path, is_running: bool) -> list[dict[str, Any]]:
    sessions: list[dict[str, Any]] = []
    brain_root = agy_dir / "brain"
    if not brain_root.exists():
        return sessions

    active_ids = _active_agy_presence_ids(agy_dir)
    now = time.time()

    try:
        tfiles = sorted(
            brain_root.rglob("transcript.jsonl"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:10]
    except OSError:
        tfiles = []

    for tf in tfiles:
        try:
            mtime = tf.stat().st_mtime
            conv_id = tf.parent.parent.parent.name if len(tf.parents) >= 3 else tf.parent.name
            # Only show currently open AGY chats (matching active presence, or active within 15 min while running)
            if active_ids:
                if conv_id.lower() not in active_ids:
                    continue
            else:
                if not is_running or (now - mtime) > 900:
                    continue
            lines = tf.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        project_dir = ""
        last_reply = ""
        first_user = ""

        for line in lines[:40]:
            if not project_dir:
                project_dir = _extract_project_dir(line)
            try:
                obj = json.loads(line)
                if not first_user and obj.get("type") == "USER_INPUT":
                    raw_u = _extract_text_from_content(obj.get("content"))
                    m_req = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw_u, re.DOTALL)
                    clean_u = (m_req.group(1) if m_req else raw_u).strip()
                    if clean_u:
                        first_user = clean_u.splitlines()[0][:60]
            except json.JSONDecodeError:
                pass

        for line in reversed(lines[-100:]):
            if not project_dir:
                project_dir = _extract_project_dir(line)
            try:
                obj = json.loads(line)
                if obj.get("type") == "PLANNER_RESPONSE" or str(obj.get("source") or "").upper() == "MODEL":
                    txt = _extract_text_from_content(obj.get("content"))
                    if txt and not txt.startswith("Created At:"):
                        last_reply = txt[:4000]
                        break
            except json.JSONDecodeError:
                pass

        sessions.append(
            {
                "id": f"agy:{conv_id}",
                "agent": "Antigravity CLI",
                "agent_id": "antigravity-cli",
                "directory": project_dir or "antigravity",
                "cwd": project_dir,
                "session_name": first_user or conv_id[:10],
                "status": _status_from_activity(mtime, is_running),
                "last_active": datetime.fromtimestamp(mtime).isoformat(timespec="minutes"),
                "summary": _first_sentence(last_reply) or "Active Antigravity session",
                "full_reply": _clean_reply_text(last_reply) or "No assistant reply recorded yet.",
            }
        )
    return sessions


def _apply_display_names(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # If multiple sessions share the same directory, show session_name; otherwise show directory
    dir_counts = Counter(s.get("directory") or "" for s in sessions)
    for s in sessions:
        d = s.get("directory") or ""
        if d and dir_counts[d] == 1:
            s["display_name"] = d
        else:
            s["display_name"] = s.get("session_name") or d or s["id"]
    return sessions


def collect_local_ai_status() -> dict[str, Any]:
    home = Path.home()
    procs = _running_process_names()

    agy_running = any(p in procs for p in ("antigravity", "agy", "antigravity-cli"))
    codex_running = any(p in procs for p in ("codex", "code"))

    agy_sessions = _collect_agy_sessions(home / ".gemini" / "antigravity-cli", agy_running)
    codex_sessions = _collect_codex_sessions(home / ".codex", codex_running)
    all_sessions = _apply_display_names(agy_sessions + codex_sessions)
    all_sessions.sort(key=lambda s: s.get("last_active") or "", reverse=True)

    agy_top = agy_sessions[0] if agy_sessions else None
    codex_top = codex_sessions[0] if codex_sessions else None

    return {
        "source": "local",
        "connected": bool(all_sessions),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "sessions": all_sessions[:8],
        "agents": [
            {
                "id": "antigravity-cli",
                "name": "Antigravity CLI",
                "status": agy_top["status"] if agy_top else ("idle" if agy_running else "offline"),
                "process_running": agy_running,
                "last_active": agy_top["last_active"] if agy_top else None,
                "last_task": agy_top["summary"] if agy_top else "No active session",
            },
            {
                "id": "codex-vscode",
                "name": "Codex (VSCode)",
                "status": codex_top["status"] if codex_top else ("idle" if codex_running else "offline"),
                "process_running": codex_running,
                "last_active": codex_top["last_active"] if codex_top else None,
                "last_task": codex_top["summary"] if codex_top else "No active session",
            },
        ],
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
