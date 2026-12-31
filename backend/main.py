from contextlib import asynccontextmanager
from datetime import datetime
import os
from pathlib import Path
import subprocess
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv(Path(__file__).parent / ".env")

from db import get_db, init_db  # noqa: E402
from services.ai_status_service import get_ai_status, update_remote_ai_status  # noqa: E402
from services.email_service import (  # noqa: E402
    get_all_email_folders,
    get_cached_emails,
    get_email_advice,
    get_email_preview,
    mark_email_read,
    move_email_to_folder,
    sync_emails,
    test_imap_connection,
)
from services.llm import parse_voice_command  # noqa: E402
from services.xuetang_service import get_notice_detail, get_today_courses, get_xuetang_overview  # noqa: E402


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="petable API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Pydantic Models ---
class TodoCreate(BaseModel):
    title: str
    due_date: str | None = None
    priority: str = "normal"
    source: str = "manual"


class TodoUpdate(BaseModel):
    title: str | None = None
    done: bool | None = None
    due_date: str | None = None
    priority: str | None = None
    archived: bool | None = None
    deleted: bool | None = None


class TodoReorder(BaseModel):
    ordered_ids: list[int]


class HomeworkReorder(BaseModel):
    ordered_ids: list[str]


class HomeworkStateUpdate(BaseModel):
    status: str  # 'active' | 'done' | 'archived' | 'deleted'


class NoticeReadUpdate(BaseModel):
    read: bool = True


class CalendarEventFields(BaseModel):
    title: str
    start_time: str
    end_time: str | None = None
    location: str | None = None
    notes: str | None = None


class CalendarEventCreate(CalendarEventFields):
    source: str = "manual"


class CustomHomeworkCreate(BaseModel):
    course: str
    title: str
    deadline: str | None = None
    notes: str | None = None


class CustomHomeworkUpdate(BaseModel):
    done: bool | None = None
    title: str | None = None
    deadline: str | None = None


class EmailAccountCreate(BaseModel):
    label: str
    email: str
    imap_host: str
    imap_port: int = 993
    username: str
    password: str


class VoiceParseRequest(BaseModel):
    transcript: str
    auto_create: bool = True


class CourseSkipRequest(BaseModel):
    course_key: str


class AiReplyRequest(BaseModel):
    session_id: str
    agent: str
    text: str


class EmailAdvice(BaseModel):
    uid_key: str
    folders: list[str]
    category: str
    summary: str
    next_step: str | None
    recommended_folder: str | None
    todo_id: int | None
    classifier: str


class EmailMoveRequest(BaseModel):
    target_folder: str
    approved: Literal[True]


class EmailTodoApproval(BaseModel):
    title: str
    approved: Literal[True]


# --- Health ---
@app.get("/api/health")
def health():
    return {"ok": True, "service": "petable"}


# --- Todos ---
@app.get("/api/todos")
def list_todos():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM todos ORDER BY deleted ASC, archived ASC, done ASC, sort_order ASC, id ASC"
        ).fetchall()
        return {"todos": [dict(r) for r in rows]}


@app.post("/api/todos")
def create_todo(body: TodoCreate):
    with get_db() as conn:
        next_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM todos"
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO todos (title, due_date, priority, source, sort_order) VALUES (?, ?, ?, ?, ?)",
            (body.title.strip(), body.due_date, body.priority, body.source, next_order),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"todo": dict(row)}


@app.put("/api/todos/reorder")
def reorder_todos(body: TodoReorder):
    with get_db() as conn:
        for idx, todo_id in enumerate(body.ordered_ids, start=1):
            conn.execute(
                "UPDATE todos SET sort_order = ? WHERE id = ?",
                (idx, todo_id),
            )
        rows = conn.execute(
            "SELECT * FROM todos ORDER BY deleted ASC, archived ASC, done ASC, sort_order ASC, id ASC"
        ).fetchall()
        return {"todos": [dict(r) for r in rows]}


@app.patch("/api/todos/{todo_id}")
def update_todo(todo_id: int, body: TodoUpdate):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Todo not found")
        title = body.title if body.title is not None else existing["title"]
        done = int(body.done) if body.done is not None else existing["done"]
        due_date = body.due_date if body.due_date is not None else existing["due_date"]
        priority = body.priority if body.priority is not None else existing["priority"]
        archived = int(body.archived) if body.archived is not None else existing["archived"]
        deleted = int(body.deleted) if body.deleted is not None else existing["deleted"]
        conn.execute(
            "UPDATE todos SET title = ?, done = ?, due_date = ?, priority = ?, archived = ?, deleted = ? WHERE id = ?",
            (title, done, due_date, priority, archived, deleted, todo_id),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return {"todo": dict(row)}


@app.delete("/api/todos/{todo_id}")
def delete_todo(todo_id: int, permanent: bool = False):
    with get_db() as conn:
        if permanent:
            conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
        else:
            conn.execute("UPDATE todos SET deleted = 1, archived = 0 WHERE id = ?", (todo_id,))
    return {"ok": True}


# --- Calendar ---
@app.get("/api/calendar")
def list_calendar_events():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM calendar_events ORDER BY start_time ASC, id DESC"
        ).fetchall()
        return {"events": [dict(r) for r in rows]}


@app.post("/api/calendar")
def create_calendar_event(body: CalendarEventCreate):
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO calendar_events (title, start_time, end_time, location, notes, source) VALUES (?, ?, ?, ?, ?, ?)",
            (body.title.strip(), body.start_time, body.end_time, body.location, body.notes, body.source),
        )
        row = conn.execute("SELECT * FROM calendar_events WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"event": dict(row)}


@app.put("/api/calendar/{event_id}")
def update_calendar_event(event_id: int, body: CalendarEventFields):
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Event title is required")
    try:
        start = datetime.fromisoformat(body.start_time)
        end = datetime.fromisoformat(body.end_time) if body.end_time else None
        if end and end < start:
            raise HTTPException(status_code=422, detail="End time must be after the start")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid event date or time") from exc

    with get_db() as conn:
        cur = conn.execute(
            """UPDATE calendar_events SET title = ?, start_time = ?, end_time = ?, location = ?, notes = ?
               WHERE id = ?""",
            (title, body.start_time, body.end_time or None, body.location, body.notes, event_id),
        )
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="Event not found")
        row = conn.execute("SELECT * FROM calendar_events WHERE id = ?", (event_id,)).fetchone()
        return {"event": dict(row)}


@app.delete("/api/calendar/{event_id}")
def delete_calendar_event(event_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
    return {"ok": True}


# --- Xuetang (Notifications, Homework, Today's Courses) ---
@app.get("/api/xuetang/overview")
async def xuetang_overview():
    return await get_xuetang_overview()


@app.get("/api/xuetang/courses/today")
async def xuetang_courses_today(date: str | None = None):
    return await get_today_courses(date)


@app.post("/api/xuetang/courses/skip")
def skip_course(body: CourseSkipRequest):
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO skipped_courses (course_key) VALUES (?)", (body.course_key,))
    return {"ok": True}


@app.delete("/api/xuetang/courses/skip/{course_key:path}")
def unskip_course(course_key: str):
    with get_db() as conn:
        conn.execute("DELETE FROM skipped_courses WHERE course_key = ?", (course_key,))
    return {"ok": True}


@app.post("/api/xuetang/homeworks")
def add_custom_homework(body: CustomHomeworkCreate):
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO custom_homeworks (course, title, deadline, notes) VALUES (?, ?, ?, ?)",
            (body.course.strip(), body.title.strip(), body.deadline, body.notes),
        )
        row = conn.execute("SELECT * FROM custom_homeworks WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"homework": dict(row)}


@app.patch("/api/xuetang/homeworks/custom/{hw_id}")
def update_custom_homework(hw_id: int, body: CustomHomeworkUpdate):
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM custom_homeworks WHERE id = ?", (hw_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Custom homework not found")
        done = int(body.done) if body.done is not None else existing["done"]
        title = body.title if body.title is not None else existing["title"]
        deadline = body.deadline if body.deadline is not None else existing["deadline"]
        conn.execute(
            "UPDATE custom_homeworks SET done = ?, title = ?, deadline = ? WHERE id = ?",
            (done, title, deadline, hw_id),
        )
        row = conn.execute("SELECT * FROM custom_homeworks WHERE id = ?", (hw_id,)).fetchone()
        return {"homework": dict(row)}


@app.delete("/api/xuetang/homeworks/custom/{hw_id}")
def delete_custom_homework(hw_id: int, permanent: bool = False):
    with get_db() as conn:
        cid = f"custom:{hw_id}"
        if permanent:
            conn.execute("DELETE FROM custom_homeworks WHERE id = ?", (hw_id,))
            conn.execute("DELETE FROM homework_state WHERE hw_id = ?", (cid,))
        else:
            conn.execute(
                """
                INSERT INTO homework_state (hw_id, sort_order, status, updated_at)
                VALUES (?, 0, 'deleted', datetime('now', 'localtime'))
                ON CONFLICT(hw_id) DO UPDATE SET status = 'deleted', updated_at = datetime('now', 'localtime')
                """,
                (cid,),
            )
    return {"ok": True}


@app.put("/api/xuetang/homeworks/reorder")
def reorder_homeworks(body: HomeworkReorder):
    with get_db() as conn:
        for idx, hw_id in enumerate(body.ordered_ids, start=1):
            conn.execute(
                """
                INSERT INTO homework_state (hw_id, sort_order, status, updated_at)
                VALUES (?, ?, 'active', datetime('now', 'localtime'))
                ON CONFLICT(hw_id) DO UPDATE SET sort_order = excluded.sort_order, updated_at = datetime('now', 'localtime')
                """,
                (hw_id, idx),
            )
    return {"ok": True}


@app.patch("/api/xuetang/homeworks/state/{hw_id:path}")
def set_homework_state(hw_id: str, body: HomeworkStateUpdate):
    if body.status not in ("active", "done", "archived", "deleted"):
        raise HTTPException(status_code=400, detail="Invalid status")
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO homework_state (hw_id, sort_order, status, updated_at)
            VALUES (?, 0, ?, datetime('now', 'localtime'))
            ON CONFLICT(hw_id) DO UPDATE SET status = excluded.status, updated_at = datetime('now', 'localtime')
            """,
            (hw_id, body.status),
        )
        if hw_id.startswith("custom:"):
            try:
                cid = int(hw_id.split(":", 1)[1])
                conn.execute(
                    "UPDATE custom_homeworks SET done = ? WHERE id = ?",
                    (1 if body.status == "done" else 0, cid),
                )
            except ValueError:
                pass
    return {"ok": True, "hw_id": hw_id, "status": body.status}


@app.post("/api/xuetang/homeworks/dismiss/{hw_id:path}")
def dismiss_synced_homework(hw_id: str):
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO dismissed_homeworks (hw_id) VALUES (?)", (hw_id,))
        conn.execute(
            """
            INSERT INTO homework_state (hw_id, sort_order, status, updated_at)
            VALUES (?, 0, 'deleted', datetime('now', 'localtime'))
            ON CONFLICT(hw_id) DO UPDATE SET status = 'deleted', updated_at = datetime('now', 'localtime')
            """,
            (hw_id,),
        )
    return {"ok": True}


@app.post("/api/xuetang/notices/read/{notice_id:path}")
def set_notice_read(notice_id: str, body: NoticeReadUpdate):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO notice_state (notice_id, is_read, updated_at)
            VALUES (?, ?, datetime('now', 'localtime'))
            ON CONFLICT(notice_id) DO UPDATE SET is_read = excluded.is_read, updated_at = datetime('now', 'localtime')
            """,
            (notice_id, 1 if body.read else 0),
        )
    return {"ok": True, "notice_id": notice_id, "read": body.read}


@app.get("/api/xuetang/notices/detail/{notice_id:path}")
async def xuetang_notice_detail(notice_id: str, course: str | None = None):
    return await get_notice_detail(notice_id, course)


# --- Email (IMAP + Ad Filter) ---
@app.get("/api/email/accounts")
def list_email_accounts():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, label, email, imap_host, imap_port, username, enabled FROM email_accounts ORDER BY id ASC"
        ).fetchall()
        return {"accounts": [dict(r) for r in rows]}


@app.post("/api/email/accounts")
def add_email_account(body: EmailAccountCreate):
    with get_db() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO email_accounts (label, email, imap_host, imap_port, username, password)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (body.label.strip(), body.email.strip(), body.imap_host.strip(), body.imap_port, body.username.strip(), body.password),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        row = conn.execute(
            "SELECT id, label, email, imap_host, imap_port, username, enabled FROM email_accounts WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return {"account": dict(row)}


@app.delete("/api/email/accounts/{account_id}")
def delete_email_account(account_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM email_accounts WHERE id = ?", (account_id,))
    return {"ok": True}


@app.post("/api/email/accounts/test")
async def test_new_email_account(body: EmailAccountCreate):
    import asyncio
    return await asyncio.to_thread(
        test_imap_connection, body.imap_host, body.imap_port, body.username, body.password
    )


@app.post("/api/email/accounts/{account_id}/test")
async def test_saved_email_account(account_id: int):
    import asyncio
    with get_db() as conn:
        row = conn.execute("SELECT * FROM email_accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Account not found")
        acc = dict(row)
    return await asyncio.to_thread(
        test_imap_connection, acc["imap_host"], acc["imap_port"], acc["username"], acc["password"]
    )


@app.get("/api/emails")
def list_emails(important_only: bool = False):
    return get_cached_emails(important_only=important_only)


@app.get("/api/emails/folders")
async def list_email_folders(account_email: str | None = None):
    return {"folders": await get_all_email_folders(account_email)}


@app.post("/api/emails/sync")
async def trigger_email_sync(inbox_only: bool = False):
    if inbox_only:
        return await sync_emails(limit_per_account=0)
    return await sync_emails()


@app.get("/api/emails/preview/{uid_key:path}")
async def preview_email(uid_key: str):
    return await get_email_preview(uid_key)


@app.post("/api/emails/advice/{uid_key:path}", response_model=EmailAdvice)
async def email_advice(uid_key: str):
    result = await get_email_advice(uid_key)
    if result is None:
        raise HTTPException(status_code=404, detail="Message no longer in Inbox")
    return result


@app.post("/api/emails/todo/{uid_key:path}")
def approve_email_todo(uid_key: str, body: EmailTodoApproval):
    # Serialize approvals so a double tap cannot create a second task.
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """SELECT m.next_step, m.category, m.approved_todo_id FROM email_cache m
               JOIN email_accounts a ON a.email = m.account_email
               WHERE m.uid_key = ? AND m.folder = 'INBOX' AND a.enabled = 1""",
            (uid_key,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message no longer in Inbox")
        todo_id = row["approved_todo_id"]
        if todo_id is None:
            if row["category"] == "ad" or not row["next_step"] or row["next_step"] != body.title:
                raise HTTPException(status_code=409, detail="Suggestion changed. Reopen the message.")
            todo_id = conn.execute(
                """INSERT INTO todos(title, source, sort_order)
                   SELECT ?, 'email', COALESCE(MAX(sort_order), 0) + 1 FROM todos""",
                (body.title,),
            ).lastrowid
            conn.execute("UPDATE email_cache SET approved_todo_id = ? WHERE uid_key = ?", (todo_id, uid_key))
        todo = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        if not todo:
            raise HTTPException(status_code=409, detail="This Todo has already been removed.")
        return {"todo": dict(todo)}


@app.post("/api/emails/read/{uid_key:path}")
async def mark_email_as_read(uid_key: str):
    return await mark_email_read(uid_key)


@app.post("/api/emails/move/{uid_key:path}")
async def move_email_folder(uid_key: str, body: EmailMoveRequest):
    return await move_email_to_folder(uid_key, body.target_folder)


# --- AI Status ---
@app.get("/api/ai-status")
def read_ai_status():
    return get_ai_status()


@app.post("/api/ai-status/report")
def report_ai_status(payload: dict[str, Any]):
    return update_remote_ai_status(payload)


@app.post("/api/ai-status/reply")
def create_ai_reply(body: AiReplyRequest):
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO ai_replies (session_id, agent, text) VALUES (?, ?, ?)",
            (body.session_id, body.agent, body.text.strip()),
        )
        row = conn.execute("SELECT * FROM ai_replies WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"reply": dict(row)}


@app.get("/api/ai-status/replies")
def list_ai_replies(session_id: str | None = None):
    with get_db() as conn:
        if session_id:
            rows = conn.execute(
                "SELECT * FROM ai_replies WHERE session_id = ? ORDER BY id DESC LIMIT 20",
                (session_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM ai_replies ORDER BY id DESC LIMIT 30"
            ).fetchall()
        return {"replies": [dict(r) for r in rows]}


@app.get("/api/ai-status/reporter.py")
def download_ai_reporter():
    script_path = Path(__file__).parent.parent / "scripts" / "report_ai_status.py"
    if not script_path.is_file():
        raise HTTPException(status_code=404, detail="Reporter script not found")
    return FileResponse(script_path, media_type="text/x-python", filename="report_ai_status.py")


# --- Voice Command ---
@app.post("/api/voice/parse")
async def voice_parse(body: VoiceParseRequest):
    parsed = await parse_voice_command(body.transcript)
    created = None
    if body.auto_create and parsed.get("title"):
        intent = parsed.get("intent", "todo")
        if intent == "calendar" and parsed.get("start_time"):
            created = create_calendar_event(
                CalendarEventCreate(
                    title=parsed["title"],
                    start_time=parsed["start_time"],
                    end_time=parsed.get("end_time"),
                    location=parsed.get("location"),
                    source="voice",
                )
            )
        elif intent == "homework":
            created = add_custom_homework(
                CustomHomeworkCreate(
                    course=parsed.get("course") or "General",
                    title=parsed["title"],
                    deadline=parsed.get("due_date"),
                )
            )
        else:
            created = create_todo(
                TodoCreate(
                    title=parsed["title"],
                    due_date=parsed.get("due_date"),
                    priority=parsed.get("priority") or "normal",
                    source="voice",
                )
            )
    return {"parsed": parsed, "created": created}


# --- System Update (GitHub pull + rebuild + restart) ---
def _running_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent.parent,
            text=True, timeout=5, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


_RUNNING_COMMIT = _running_commit()


@app.get("/api/system/update/status")
def system_update_status():
    root = Path(__file__).resolve().parent.parent
    commit = ""
    branch = ""
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=root, text=True, timeout=5
        ).strip()
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, text=True, timeout=5
        ).strip()
    except Exception:
        pass
    log_path = root / "scripts" / "auto_update.log"
    recent_log: list[str] = []
    if log_path.is_file():
        try:
            recent_log = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]
        except OSError:
            pass
    return {"ok": True, "branch": branch, "commit": commit, "running_commit": _RUNNING_COMMIT,
            "recent_log": recent_log}


@app.post("/api/system/update")
def trigger_system_update(
    token: str | None = None,
    x_update_token: str | None = Header(default=None),
):
    required = os.getenv("UPDATE_TOKEN", "").strip()
    if required and (token != required and x_update_token != required):
        raise HTTPException(status_code=403, detail="Invalid update token")

    root = Path(__file__).resolve().parent.parent
    script = root / "scripts" / "auto_update.ps1"
    if not script.is_file():
        raise HTTPException(status_code=404, detail="auto_update.ps1 not found")

    # Log manual trigger immediately so /api/system/update/status confirms it ran
    try:
        from datetime import datetime
        log_path = root / "scripts" / "auto_update.log"
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Manual update triggered via API.\n")
    except OSError:
        pass

    # Prefer Windows Scheduled Task so updater runs completely outside uvicorn's process tree
    if os.name == "nt":
        try:
            proc = subprocess.run(
                ["schtasks", "/run", "/tn", "petable-auto-update"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if proc.returncode == 0:
                return {"ok": True, "started": True, "via": "scheduled_task", "message": "Fetch & update triggered"}
        except Exception:
            pass

    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script),
        "-LogUpToDate",
    ]
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    subprocess.Popen(
        cmd,
        cwd=root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )
    return {"ok": True, "started": True, "via": "subprocess", "message": "Fetch & update triggered"}


# --- Serve built frontend PWA if present ---
FRONTEND_DIST = Path(__file__).parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
