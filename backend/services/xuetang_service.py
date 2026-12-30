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
        dismissed = {
            r["hw_id"]
            for r in conn.execute("SELECT hw_id FROM dismissed_homeworks").fetchall()
        }
        custom_hws = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM custom_homeworks ORDER BY done ASC, deadline ASC, id DESC"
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
            if hw_id in dismissed:
                continue
            synced_homeworks.append(
                {
                    "id": hw_id,
                    "source": "xuetang",
                    "course": hw.get("course_name") or hw.get("course") or "Unknown Course",
                    "title": hw.get("title") or hw.get("name") or "Untitled Homework",
                    "deadline": hw.get("deadline") or hw.get("due_date") or "",
                    "submitted": bool(hw.get("submitted", False)),
                    "done": bool(hw.get("submitted", False)),
                }
            )

        raw_notices = (
            data.get("notifications")
            or data.get("unread_notices")
            or data.get("announcements")
            or []
        )
        for n in raw_notices:
            notifications.append(
                {
                    "id": str(n.get("id") or n.get("title") or ""),
                    "course": n.get("course_name") or n.get("course") or "",
                    "title": n.get("title") or "Notification",
                    "published_at": n.get("publish_time") or n.get("created_at") or n.get("date") or "",
                    "publisher": n.get("publisher") or "",
                }
            )
    else:
        error_info = res.get("error") or {"code": "UNKNOWN", "message": "Unable to fetch xuetang overview"}

    merged_homeworks = [
        {
            "id": f"custom:{hw['id']}",
            "custom_id": hw["id"],
            "source": "custom",
            "course": hw["course"],
            "title": hw["title"],
            "deadline": hw["deadline"] or "",
            "done": bool(hw["done"]),
            "notes": hw.get("notes") or "",
        }
        for hw in custom_hws
    ] + synced_homeworks

    return {
        "ok": auth_ok,
        "error": error_info,
        "warnings": warnings,
        "homeworks": merged_homeworks,
        "notifications": notifications,
    }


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
