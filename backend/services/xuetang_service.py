import asyncio
import json
import os
import subprocess
from datetime import datetime
from typing import Any

from db import get_db


def _run_xt_cli(args: list[str]) -> dict[str, Any]:
    cli = os.getenv("XT_CLI_PATH", "xt-cli").strip() or "xt-cli"
    cmd = [cli, *args, "--json"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        stdout = (proc.stdout or "").strip()
        if stdout:
            try:
                parsed = json.loads(stdout)
                parsed["_exit_code"] = proc.returncode
                return parsed
            except json.JSONDecodeError:
                pass
        return {
            "ok": False,
            "_exit_code": proc.returncode,
            "error": {
                "code": "CLI_ERROR",
                "message": (proc.stderr or stdout or f"xt-cli exited with code {proc.returncode}").strip(),
            },
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "_exit_code": -1,
            "error": {"code": "NOT_FOUND", "message": f"xt-cli not found at '{cli}'"},
        }
    except Exception as exc:
        return {
            "ok": False,
            "_exit_code": -1,
            "error": {"code": "EXCEPTION", "message": str(exc)},
        }


async def get_xuetang_overview() -> dict[str, Any]:
    res = await asyncio.to_thread(_run_xt_cli, ["overview"])

    with get_db() as conn:
        hw_states = {
            r["hw_id"]: {"sort_order": int(r["sort_order"] or 0), "status": r["status"] or "active"}
            for r in conn.execute("SELECT hw_id, sort_order, status FROM homework_state").fetchall()
        }
        notice_states = {
            r["notice_id"]: bool(r["is_read"])
            for r in conn.execute("SELECT notice_id, is_read FROM notice_state").fetchall()
        }
        custom_hws = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM custom_homeworks ORDER BY id ASC"
            ).fetchall()
        ]

    synced_homeworks: list[dict[str, Any]] = []
    notifications: list[dict[str, Any]] = []
    warnings: list[str] = []
    auth_ok = bool(res.get("ok"))
    error_info = None

    if auth_ok:
        data = res.get("data") or {}
        warnings = data.get("warnings") or []

        raw_hws = (
            data.get("homeworks")
            or data.get("pending_homeworks")
            or data.get("deadlines")
            or []
        )
        for hw in raw_hws:
            hw_id = str(hw.get("id") or hw.get("homework_id") or f"{hw.get('course_name', '')}:{hw.get('title', '')}")
            st = hw_states.get(hw_id)
            default_status = "done" if bool(hw.get("submitted", False)) else "active"
            status = st["status"] if st else default_status
            sort_order = st["sort_order"] if st else 0
            synced_homeworks.append(
                {
                    "id": hw_id,
                    "source": "xuetang",
                    "course_id": hw.get("course_id") or "",
                    "course": (hw.get("course_name") or hw.get("course") or "Unknown Course").strip(),
                    "title": (hw.get("title") or hw.get("name") or "Untitled Homework").strip(),
                    "deadline": hw.get("deadline") or hw.get("due_date") or "",
                    "time_remaining": hw.get("time_remaining") or "",
                    "urgency": hw.get("urgency") or "",
                    "description": hw.get("description") or "",
                    "url": hw.get("url") or "",
                    "submitted": bool(hw.get("submitted", False)),
                    "status": status,
                    "done": status == "done",
                    "archived": status == "archived",
                    "deleted": status == "deleted",
                    "sort_order": sort_order,
                }
            )

        raw_notices = (
            data.get("notifications")
            or data.get("unread_notices")
            or data.get("announcements")
            or []
        )
        for n in raw_notices:
            nid = str(n.get("id") or n.get("title") or "")
            local_read = notice_states.get(nid)
            is_read = local_read if local_read is not None else bool(n.get("has_read", False))
            notifications.append(
                {
                    "id": nid,
                    "course_id": n.get("course_id") or "",
                    "course": (n.get("course_name") or n.get("course") or "").strip(),
                    "title": (n.get("title") or "Notification").strip(),
                    "content": n.get("content") or "",
                    "url": n.get("url") or "",
                    "marked_important": bool(n.get("marked_important", False)),
                    "published_at": n.get("publish_time") or n.get("created_at") or n.get("date") or "",
                    "publisher": n.get("publisher") or "",
                    "read": is_read,
                }
            )
    else:
        error_info = res.get("error") or {"code": "UNKNOWN", "message": "Unable to fetch xuetang overview"}

    custom_items: list[dict[str, Any]] = []
    for hw in custom_hws:
        cid = f"custom:{hw['id']}"
        st = hw_states.get(cid)
        default_status = "done" if bool(hw["done"]) else "active"
        status = st["status"] if st else default_status
        sort_order = st["sort_order"] if st else 0
        custom_items.append(
            {
                "id": cid,
                "custom_id": hw["id"],
                "source": "custom",
                "course_id": "",
                "course": hw["course"],
                "title": hw["title"],
                "deadline": hw["deadline"] or "",
                "time_remaining": "",
                "urgency": "",
                "description": hw.get("notes") or "",
                "url": "",
                "submitted": status == "done",
                "status": status,
                "done": status == "done",
                "archived": status == "archived",
                "deleted": status == "deleted",
                "sort_order": sort_order,
                "notes": hw.get("notes") or "",
            }
        )

    status_rank = {"active": 0, "done": 1, "archived": 2, "deleted": 3}

    def hw_sort_key(item: dict[str, Any]):
        so = int(item.get("sort_order") or 0)
        # Items explicitly ordered (sort_order > 0) come first in ascending order,
        # then unordered items by deadline ascending (blank deadlines last)
        has_order = 0 if so > 0 else 1
        dl = item.get("deadline") or "9999-99-99"
        return (status_rank.get(item.get("status", "active"), 9), has_order, so, dl, item["id"])

    merged_homeworks = sorted(custom_items + synced_homeworks, key=hw_sort_key)

    # Unread notices first (newest first), then read notices
    notifications.sort(key=lambda n: (1 if n["read"] else 0, -(datetime.fromisoformat(n["published_at"].replace("Z", "+00:00")).timestamp() if _is_iso(n.get("published_at")) else 0)))

    return {
        "ok": auth_ok,
        "error": error_info,
        "warnings": warnings,
        "homeworks": merged_homeworks,
        "notifications": notifications,
    }


def _is_iso(s: str | None) -> bool:
    if not s:
        return False
    try:
        datetime.fromisoformat(s.replace("Z", "+00:00"))
        return True
    except Exception:
        return False


async def get_notice_detail(notice_id: str, course: str | None = None) -> dict[str, Any]:
    args = ["notices", "show", notice_id]
    if course:
        args.extend(["--course", course])
    res = await asyncio.to_thread(_run_xt_cli, args)
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error"), "notice": None}
    data = res.get("data") or {}
    notice = data.get("notice") if isinstance(data, dict) and isinstance(data.get("notice"), dict) else data
    return {"ok": True, "error": None, "notice": notice}


async def get_today_courses(date_str: str | None = None) -> dict[str, Any]:
    target = date_str or datetime.now().strftime("%Y%m%d")
    args = ["calendar", "list", "--from", target, "--to", target]
    if os.getenv("XT_CLI_GRADUATE", "false").lower() == "true":
        args.append("--graduate")

    res = await asyncio.to_thread(_run_xt_cli, args)
    if not res.get("ok"):
        return {
            "ok": False,
            "date": target,
            "courses": [],
            "error": res.get("error"),
        }

    with get_db() as conn:
        skipped_keys = {
            r["course_key"]
            for r in conn.execute("SELECT course_key FROM skipped_courses").fetchall()
        }

    data = res.get("data") or {}
    raw_items = data if isinstance(data, list) else (data.get("items") or data.get("events") or data.get("courses") or [])
    courses = []
    for item in raw_items:
        course_name = item.get("course_name") or item.get("course") or item.get("title") or "Course"
        start_time = item.get("start_time") or item.get("start") or ""
        course_key = f"{course_name}::{start_time}".strip()
        courses.append(
            {
                "course_key": course_key,
                "course": course_name,
                "start_time": start_time,
                "end_time": item.get("end_time") or item.get("end") or "",
                "room": item.get("location") or item.get("room") or "",
                "status": item.get("status") or "",
                "date": item.get("date") or target,
                "skipped": course_key in skipped_keys,
            }
        )

    return {"ok": True, "date": target, "courses": courses, "error": None}
