"""
Standalone AI multi-session status reporter for your Main PC when petable runs on a spare PC.
Tracks multiple concurrent Antigravity CLI and Codex (VSCode / CLI) sessions,
including whether each session is actively replying, waiting for input, or done replying.

Zero third-party dependencies — Python 3.9+ stdlib only.

Usage on Main PC:
    python report_ai_status.py --server http://<SPARE-PC-IP>:8000 --interval 10
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_SESSIONS_PER_AGENT = 8
MAX_SESSION_AGE_SECONDS = 48 * 3600  # Show sessions active in the last 48h


def _clean_text(text: str | None, limit: int = 100) -> str:
    if not text:
        return ""
    # Strip <USER_REQUEST> or similar XML wrappers
    text = re.sub(r"</?[A-Z_]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _parse_iso_to_ts(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    s = str(raw).strip()
    if not s:
        return 0.0
    # Normalize fractional seconds to max 6 digits and handle Z / space separator
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _ts_to_local_iso(ts: float) -> str | None:
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _basename_from_uri_or_path(raw: str | None) -> str:
    if not raw:
        return ""
    s = raw.strip()
    if s.startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        s = urllib.parse.unquote(parsed.path or "")
    s = s.rstrip("/\\")
    if not s:
        return ""
    return Path(s).name


def _read_tail_lines(path: Path, max_bytes: int = 49152, max_lines: int = 60) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                chunk = f.read()
                nl = chunk.find(b"\n")
                if nl != -1:
                    chunk = chunk[nl + 1 :]
            else:
                chunk = f.read()
        lines = chunk.decode("utf-8", errors="replace").splitlines()
        return lines[-max_lines:]
    except OSError:
        return []


def _read_head_line(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            first = f.readline().strip()
        if first:
            obj = json.loads(first)
            if isinstance(obj, dict):
                return obj
    except Exception:
        pass
    return None


def _running_process_names() -> set[str]:
    system = platform.system().lower()
    try:
        if system == "windows":
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Process | Select-Object -ExpandProperty ProcessName"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return {line.strip().lower() for line in proc.stdout.splitlines() if line.strip()}
        proc = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=5)
        return {Path(line.strip()).name.lower() for line in proc.stdout.splitlines() if line.strip()}
    except Exception:
        return set()


# ---------------------------------------------------------------------------
# Antigravity CLI multi-session collector
# ---------------------------------------------------------------------------
def _inspect_agy_transcript(transcript_path: Path) -> dict[str, Any]:
    """Read tail of transcript.jsonl to infer latest prompt, reply snippet, and state."""
    info: dict[str, Any] = {"state": None, "last_user": "", "last_reply": "", "mtime": 0.0}
    if not transcript_path.is_file():
        return info
    try:
        info["mtime"] = transcript_path.stat().st_mtime
    except OSError:
        return info

    lines = _read_tail_lines(transcript_path, max_bytes=65536, max_lines=40)
    last_step = None
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if last_step is None:
            last_step = obj
        step_type = str(obj.get("type") or "")
        if step_type == "USER_INPUT" and not info["last_user"]:
            info["last_user"] = _clean_text(obj.get("content"), 90)
        elif step_type == "PLANNER_RESPONSE" and not info["last_reply"]:
            content = obj.get("content")
            if isinstance(content, str) and content.strip():
                info["last_reply"] = _clean_text(content, 140)
                info["full_reply"] = content.strip()[:4000]

    if last_step:
        stype = str(last_step.get("type") or "")
        status = str(last_step.get("status") or "").upper()
        has_tools = bool(last_step.get("tool_calls"))
        age = time.time() - info["mtime"]
        if stype == "PLANNER_RESPONSE" and status == "DONE" and not has_tools:
            info["state"] = "done"
        elif age <= 180:
            info["state"] = "working"
        else:
            info["state"] = "done"
    return info


def collect_agy_sessions(procs: set[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    home = Path.home()
    agy_dir = home / ".gemini" / "antigravity-cli"
    agy_running = any(p in procs for p in ("antigravity", "agy", "antigravity-cli"))
    now = time.time()
    sessions: list[dict[str, Any]] = []

    db_path = agy_dir / "conversation_summaries.db"
    if db_path.is_file():
        try:
            uri = f"file:{db_path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT conversation_id, title, preview, last_modified_time,
                       workspace_uris, status, not_fully_idle, has_waiting_steps
                FROM conversation_summaries
                WHERE non_top_level = 0 AND killed = 0
                ORDER BY last_modified_time DESC
                LIMIT ?
                """,
                (MAX_SESSIONS_PER_AGENT,),
            ).fetchall()
            conn.close()

            for row in rows:
                cid = str(row["conversation_id"])
                ts = _parse_iso_to_ts(row["last_modified_time"])
                tr_path = agy_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
                tr_info = _inspect_agy_transcript(tr_path)
                ts = max(ts, tr_info["mtime"])
                if ts > 0 and (now - ts) > MAX_SESSION_AGE_SECONDS and len(sessions) >= 3:
                    continue

                raw_status = str(row["status"] or "").upper()
                not_idle = bool(row["not_fully_idle"])
                waiting = bool(row["has_waiting_steps"])
                age = (now - ts) if ts > 0 else 1e9

                if waiting:
                    state, label = "waiting", "Needs input"
                elif ("RUNNING" in raw_status or not_idle) and age <= 900:
                    state, label = "working", "Replying..."
                elif tr_info["state"] == "working" and age <= 180 and agy_running:
                    state, label = "working", "Replying..."
                else:
                    state, label = "done", "Done replying"

                workspace = ""
                try:
                    uris = json.loads(row["workspace_uris"] or "[]")
                    if isinstance(uris, list) and uris:
                        workspace = _basename_from_uri_or_path(str(uris[0]))
                except Exception:
                    pass

                title = _clean_text(row["title"], 70) or _clean_text(row["preview"], 70) or tr_info["last_user"] or cid[:8]
                last_msg = tr_info["last_reply"] or tr_info["last_user"] or label

                sessions.append(
                    {
                        "id": f"agy:{cid}",
                        "agent_id": "antigravity-cli",
                        "agent_name": "AGY",
                        "agent": "Antigravity CLI",
                        "title": title,
                        "display_name": title,
                        "workspace": workspace,
                        "directory": workspace,
                        "state": state,
                        "status": state,
                        "state_label": label,
                        "last_message": last_msg,
                        "summary": last_msg,
                        "full_reply": tr_info.get("full_reply") or last_msg,
                        "updated_at": _ts_to_local_iso(ts),
                        "last_active": _ts_to_local_iso(ts),
                        "updated_ts": round(ts, 1),
                    }
                )
        except Exception:
            pass

    # Fallback: scan brain/*/transcript.jsonl if DB unavailable or empty
    if not sessions and (agy_dir / "brain").is_dir():
        candidates: list[tuple[float, str, Path]] = []
        for child in (agy_dir / "brain").iterdir():
            if not child.is_dir():
                continue
            tr_path = child / ".system_generated" / "logs" / "transcript.jsonl"
            if tr_path.is_file():
                try:
                    candidates.append((tr_path.stat().st_mtime, child.name, tr_path))
                except OSError:
                    pass
        candidates.sort(key=lambda x: x[0], reverse=True)
        for mtime, cid, tr_path in candidates[:MAX_SESSIONS_PER_AGENT]:
            tr_info = _inspect_agy_transcript(tr_path)
            state = tr_info["state"] or "done"
            label = "Replying..." if state == "working" else "Idle"
            sessions.append(
                {
                    "id": f"agy:{cid}",
                    "agent_id": "antigravity-cli",
                    "agent_name": "AGY",
                    "title": tr_info["last_user"] or cid[:8],
                    "workspace": "",
                    "state": state,
                    "state_label": label,
                    "last_message": tr_info["last_reply"] or label,
                    "updated_at": _ts_to_local_iso(mtime),
                    "updated_ts": round(mtime, 1),
                }
            )

    working_cnt = sum(1 for s in sessions if s["state"] == "working")
    waiting_cnt = sum(1 for s in sessions if s["state"] == "waiting")
    done_cnt = sum(1 for s in sessions if s["state"] == "done")

    if working_cnt > 0:
        agg_status = "working"
    elif waiting_cnt > 0:
        agg_status = "waiting"
    elif sessions or agy_running:
        agg_status = "done" if done_cnt > 0 else "idle"
    else:
        agg_status = "offline"

    summary_parts = []
    if working_cnt:
        summary_parts.append(f"{working_cnt} replying")
    if waiting_cnt:
        summary_parts.append(f"{waiting_cnt} waiting")
    if done_cnt:
        summary_parts.append(f"{done_cnt} done")
    summary_text = ", ".join(summary_parts) if summary_parts else ("No recent sessions" if agy_dir.exists() else "Not found on Main PC")

    latest_ts = max((s["updated_ts"] for s in sessions), default=0.0)
    agent = {
        "id": "antigravity-cli",
        "name": "Antigravity CLI",
        "status": agg_status,
        "process_running": agy_running,
        "working_count": working_cnt,
        "waiting_count": waiting_cnt,
        "done_count": done_cnt,
        "session_count": len(sessions),
        "last_active": _ts_to_local_iso(latest_ts),
        "last_task": summary_text,
    }
    return agent, sessions


# ---------------------------------------------------------------------------
# Codex (VSCode / CLI) multi-session collector
# ---------------------------------------------------------------------------
def _codex_request_label(payload: dict[str, Any]) -> str | None:
    kind = payload.get("type")
    if kind in ("request_user_input", "request_user_input_request"):
        return "Needs input"
    if kind in ("exec_approval_request", "apply_patch_approval_request", "request_permissions", "approval_request",
                "request_permissions_request", "elicitation_request"):
        return "Needs approval"
    if kind not in ("function_call", "custom_tool_call"):
        return None

    name = str(payload.get("name") or "").split(".")[-1]
    if name in ("request_user_input", "request_user_input_async", "ask_user"):
        return "Needs input"
    if name == "request_permissions":
        return "Needs approval"
    if name not in ("exec", "exec_command", "shell", "shell_command"):
        return None
    args = payload.get("arguments") or payload.get("input") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            # Codex desktop wraps exec_command in a JavaScript tool call.
            if name == "exec" and re.search(
                r"""\btools\.exec_command\s*\(\s*\{.*?\bsandbox_permissions["']?\s*:\s*["']require_escalated["']""",
                args, re.DOTALL,
            ):
                return "Needs approval"
    if isinstance(args, dict) and args.get("sandbox_permissions") == "require_escalated":
        return "Needs approval"
    return None


def _asks_for_confirmation(reply: str) -> bool:
    return bool(re.search(
        r"\b(?:please confirm|can you confirm|should I|shall I|do you (?:want|allow) me to|"
        r"would you like me to|may I proceed|please approve|waiting for your (?:approval|confirmation))\b"
        r"|请(?:你)?确认|是否(?:允许|继续)|需要你(?:确认|批准)|要我.{0,40}吗[？?]",
        reply[-600:], re.IGNORECASE,
    ))


def _codex_turn_state(events: list[dict[str, Any]], age: float) -> tuple[str, str]:
    # Only an observed turn boundary or a corresponding result resolves a request.
    pending: dict[str, str] = {}
    state = ("working", "Replying...") if age <= 15 else ("idle", "Idle")
    active = ("working", "Replying...") if age <= 180 else ("idle", "Idle")
    last_message = ""
    for event in events:
        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        role = payload.get("role")
        if kind in ("task_started", "turn_started", "user_message") or (kind == "message" and role == "user"):
            pending.clear()
            last_message = ""
            state = active
        elif kind in ("turn_aborted", "turn_cancelled", "turn_failed"):
            pending.clear()
            last_message = ""
            state = ("done", "Stopped")
        elif kind in ("task_complete", "turn_complete"):
            pending.clear()
            final = payload.get("last_agent_message") or last_message
            state = ("waiting", "Needs input") if _asks_for_confirmation(str(final)) else ("done", "Done replying")
        elif kind == "agent_message" or (kind == "message" and role == "assistant"):
            content = payload.get("message") or payload.get("content") or payload.get("text") or ""
            if isinstance(content, list):
                content = " ".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
            last_message = str(content)
            if payload.get("phase") == "final_answer":
                state = ("waiting", "Needs input") if _asks_for_confirmation(last_message) else ("done", "Done replying")
            else:
                state = active
        elif kind in ("function_call_output", "custom_tool_call_output", "exec_approval_response", "approval_response",
                      "apply_patch_approval_response", "request_user_input_response",
                      "request_permissions_response", "exec_command_end", "patch_apply_end"):
            key = payload.get("call_id") or payload.get("request_id") or payload.get("id")
            if key or kind.endswith("_response") or kind.endswith("_end"):
                pending.pop(str(key or ""), None)
            state = active
        elif label := _codex_request_label(payload):
            key = payload.get("call_id") or payload.get("request_id") or payload.get("id")
            pending[str(key or "")] = label
        elif kind in ("function_call", "custom_tool_call", "reasoning", "agent_reasoning", "agent_reasoning_raw_content"):
            state = active
    if pending:
        return "waiting", "Needs approval" if "Needs approval" in pending.values() else "Needs input"
    return state


def _inspect_codex_rollout(path: Path) -> dict[str, Any]:
    """Inspect rollout JSONL file to determine if Codex session is working, waiting, or done replying."""
    info: dict[str, Any] = {
        "state": "done",
        "state_label": "Done replying",
        "workspace": "",
        "last_user": "",
        "last_reply": "",
        "mtime": 0.0,
    }
    if not path.is_file():
        return info
    try:
        mtime = path.stat().st_mtime
        info["mtime"] = mtime
    except OSError:
        return info

    # Extract workspace cwd from first line (session_meta)
    head = _read_head_line(path)
    if head:
        payload = head.get("payload") if isinstance(head.get("payload"), dict) else head
        cwd = payload.get("cwd") or head.get("cwd")
        if isinstance(cwd, str):
            info["workspace"] = _basename_from_uri_or_path(cwd)

    lines = _read_tail_lines(path, max_bytes=262144, max_lines=300)
    events = []
    for line in lines:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    # Windows can keep the file mtime stale until Codex closes its log handle.
    for event in reversed(events):
        stamp = _parse_iso_to_ts(event.get("timestamp"))
        if stamp > 0:
            info["mtime"] = stamp
            break
    info["state"], info["state_label"] = _codex_turn_state(events, time.time() - info["mtime"])

    for obj in reversed(events):
        top_type = obj.get("type")
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        ptype = payload.get("type")

        # Extract last assistant/user text for preview
        if top_type == "event_msg":
            if ptype == "agent_message" and not info["last_reply"]:
                raw_txt = str(payload.get("message") or payload.get("text") or "").strip()
                if raw_txt:
                    info["last_reply"] = _clean_text(raw_txt, 140)
                    info["full_reply"] = raw_txt[:4000]
            elif ptype == "user_message" and not info["last_user"]:
                info["last_user"] = _clean_text(payload.get("message") or payload.get("text"), 90)
        elif top_type == "response_item" and ptype == "message":
            role = str(payload.get("role") or "")
            content = payload.get("content")
            extracted = ""
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        extracted = part["text"]
                        break
            elif isinstance(content, str):
                extracted = content
            if role == "assistant" and extracted and not info["last_reply"]:
                info["last_reply"] = _clean_text(extracted, 140)
                info["full_reply"] = extracted.strip()[:4000]
            elif role == "user" and extracted and not info["last_user"]:
                info["last_user"] = _clean_text(extracted, 90)

    return info


def _find_codex_rollout_files(codex_dir: Path) -> dict[str, Path]:
    """Map session_id -> rollout file path for recent files under ~/.codex/sessions."""
    sessions_root = codex_dir / "sessions"
    if not sessions_root.is_dir():
        return {}
    found: list[tuple[float, Path]] = []
    # Walk recent date folders (newest first) to keep scanning fast
    try:
        for p in sessions_root.rglob("*.jsonl"):
            try:
                found.append((p.stat().st_mtime, p))
            except OSError:
                pass
    except OSError:
        return {}
    found.sort(key=lambda x: x[0], reverse=True)
    by_id: dict[str, Path] = {}
    uuid_re = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
    for _, path in found[:40]:
        m = uuid_re.search(path.name)
        sid = m.group(1) if m else path.stem
        if sid not in by_id:
            by_id[sid] = path
    return by_id


def collect_codex_sessions(procs: set[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    codex_dir = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    codex_running = any(p in procs for p in ("codex", "code"))
    now = time.time()

    rollout_map = _find_codex_rollout_files(codex_dir)
    meta_by_id: dict[str, dict[str, Any]] = {}

    # 1. Read session_index.jsonl (thread names & updated_at)
    index_path = codex_dir / "session_index.jsonl"
    if index_path.is_file():
        for line in _read_tail_lines(index_path, max_bytes=131072, max_lines=200):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = str(obj.get("id") or obj.get("session_id") or "").strip()
            if not sid:
                continue
            title = _clean_text(obj.get("thread_name") or obj.get("title") or obj.get("summary"), 70)
            ts = _parse_iso_to_ts(obj.get("updated_at") or obj.get("timestamp"))
            prev = meta_by_id.get(sid)
            if not prev or ts >= prev["updated_ts"]:
                meta_by_id[sid] = {
                    "id": sid,
                    "title": title or (prev["title"] if prev else ""),
                    "workspace": _basename_from_uri_or_path(obj.get("cwd")) or (prev["workspace"] if prev else ""),
                    "updated_ts": ts,
                    "rollout_path": rollout_map.get(sid),
                }

    # 2. Also read state_5.sqlite threads table if present
    state_db = codex_dir / "state_5.sqlite"
    if state_db.is_file():
        try:
            uri = f"file:{state_db.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "threads" in tables:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(threads)").fetchall()}
                if "id" in cols:
                    select_cols = [c for c in ("id", "title", "cwd", "updated_at", "rollout_path", "archived") if c in cols]
                    order_col = "updated_at" if "updated_at" in cols else "rowid"
                    rows = conn.execute(
                        f"SELECT {', '.join(select_cols)} FROM threads ORDER BY {order_col} DESC LIMIT 20"
                    ).fetchall()
                    for row in rows:
                        if "archived" in cols and row["archived"]:
                            continue
                        sid = str(row["id"])
                        ts = _parse_iso_to_ts(row["updated_at"]) if "updated_at" in cols else 0.0
                        title = _clean_text(row["title"], 70) if "title" in cols else ""
                        cwd = _basename_from_uri_or_path(row["cwd"]) if "cwd" in cols else ""
                        rpath = Path(row["rollout_path"]) if ("rollout_path" in cols and row["rollout_path"]) else rollout_map.get(sid)
                        prev = meta_by_id.get(sid)
                        if not prev:
                            meta_by_id[sid] = {
                                "id": sid,
                                "title": title,
                                "workspace": cwd,
                                "updated_ts": ts,
                                "rollout_path": rpath,
                            }
                        else:
                            if not prev["title"] and title:
                                prev["title"] = title
                            if not prev["workspace"] and cwd:
                                prev["workspace"] = cwd
                            if not prev["rollout_path"] and rpath:
                                prev["rollout_path"] = rpath
                            prev["updated_ts"] = max(prev["updated_ts"], ts)
            conn.close()
        except Exception:
            pass

    # 3. Include any recent rollout files not yet in session_index / sqlite
    for sid, rpath in rollout_map.items():
        if sid not in meta_by_id:
            try:
                mtime = rpath.stat().st_mtime
            except OSError:
                mtime = 0.0
            meta_by_id[sid] = {
                "id": sid,
                "title": "",
                "workspace": "",
                "updated_ts": mtime,
                "rollout_path": rpath,
            }

    # Sort by most recently updated and inspect rollout files
    sorted_meta = sorted(meta_by_id.values(), key=lambda m: m["updated_ts"], reverse=True)
    sessions: list[dict[str, Any]] = []

    for item in sorted_meta[: MAX_SESSIONS_PER_AGENT * 2]:
        rpath = item.get("rollout_path")
        rollout_info = _inspect_codex_rollout(rpath) if isinstance(rpath, Path) and rpath.is_file() else None
        ts = max(item["updated_ts"], rollout_info["mtime"] if rollout_info else 0.0)
        if ts > 0 and (now - ts) > MAX_SESSION_AGE_SECONDS and len(sessions) >= 3:
            continue

        if rollout_info:
            state = rollout_info["state"]
            label = rollout_info["state_label"]
            workspace = item["workspace"] or rollout_info["workspace"]
            title = item["title"] or rollout_info["last_user"] or item["id"][:8]
            last_msg = rollout_info["last_reply"] or rollout_info["last_user"] or label
        else:
            age = (now - ts) if ts > 0 else 1e9
            state = "working" if age <= 30 else "idle"
            label = "Replying..." if state == "working" else "Idle"
            workspace = item["workspace"]
            title = item["title"] or item["id"][:8]
            last_msg = label

        sessions.append(
            {
                "id": f"codex:{item['id']}",
                "agent_id": "codex-vscode",
                "agent_name": "Codex",
                "agent": "Codex (VSCode)",
                "title": title,
                "display_name": title,
                "workspace": workspace,
                "directory": workspace,
                "state": state,
                "status": state,
                "state_label": label,
                "last_message": last_msg,
                "summary": last_msg,
                "full_reply": (rollout_info.get("full_reply") if rollout_info else None) or last_msg,
                "updated_at": _ts_to_local_iso(ts),
                "last_active": _ts_to_local_iso(ts),
                "updated_ts": round(ts, 1),
            }
        )

    sessions.sort(key=lambda session: (session["state"] != "waiting", -session["updated_ts"]))
    sessions = sessions[:MAX_SESSIONS_PER_AGENT]
    working_cnt = sum(1 for s in sessions if s["state"] == "working")
    waiting_cnt = sum(1 for s in sessions if s["state"] == "waiting")
    done_cnt = sum(1 for s in sessions if s["state"] == "done")

    if waiting_cnt > 0:
        agg_status = "waiting"
    elif working_cnt > 0:
        agg_status = "working"
    elif sessions or codex_running:
        agg_status = "done" if done_cnt > 0 else "idle"
    else:
        agg_status = "offline"

    summary_parts = []
    if working_cnt:
        summary_parts.append(f"{working_cnt} replying")
    if waiting_cnt:
        summary_parts.append(f"{waiting_cnt} waiting")
    if done_cnt:
        summary_parts.append(f"{done_cnt} done")
    summary_text = ", ".join(summary_parts) if summary_parts else ("No recent sessions" if codex_dir.exists() else "Not found on Main PC")

    latest_ts = max((s["updated_ts"] for s in sessions), default=0.0)
    agent = {
        "id": "codex-vscode",
        "name": "Codex (VSCode)",
        "status": agg_status,
        "process_running": codex_running,
        "working_count": working_cnt,
        "waiting_count": waiting_cnt,
        "done_count": done_cnt,
        "session_count": len(sessions),
        "last_active": _ts_to_local_iso(latest_ts),
        "last_task": summary_text,
    }
    return agent, sessions


def collect_local_ai_status() -> dict[str, Any]:
    procs = _running_process_names()
    agy_agent, agy_sessions = collect_agy_sessions(procs)
    codex_agent, codex_sessions = collect_codex_sessions(procs)

    # Keep prompts that need user action visible first.
    priority = {"waiting": 0, "working": 1, "done": 2, "idle": 3, "offline": 4}
    all_sessions = sorted(
        agy_sessions + codex_sessions,
        key=lambda s: (priority.get(s["state"], 9), -float(s.get("updated_ts") or 0.0)),
    )

    return {
        "source": "remote",
        "host": socket.gethostname(),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "agents": [agy_agent, codex_agent],
        "sessions": all_sessions,
    }


def push_once(server_url: str) -> dict[str, Any]:
    payload = collect_local_ai_status()
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/api/ai-status/report",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # Bypass system HTTP proxy when talking to LAN/campus spare PC
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        resp.read()
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Push Main PC Antigravity CLI & Codex multi-session status to petable")
    parser.add_argument("--server", required=True, help="petable server URL, e.g. http://192.168.1.50:8000")
    parser.add_argument("--interval", type=int, default=10, help="Push interval in seconds (default: 10)")
    parser.add_argument("--once", action="store_true", help="Print collected payload once and exit without pushing")
    args = parser.parse_args()

    if args.once:
        print(json.dumps(collect_local_ai_status(), ensure_ascii=False, indent=2))
        return

    print(f"[petable-reporter] Host={socket.gethostname()} -> {args.server} every {args.interval}s (Ctrl+C to stop)")
    while True:
        try:
            payload = push_once(args.server)
            n = len(payload.get("sessions") or [])
            w = sum(1 for s in payload.get("sessions") or [] if s.get("state") == "working")
            print(f"[{datetime.now().strftime('%H:%M:%S')}] pushed ok ({n} sessions, {w} replying)", flush=True)
        except Exception as exc:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] push failed: {exc}", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
