from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv(Path(__file__).parent / ".env")

from db import get_db, init_db  # noqa: E402
from services.ai_status_service import get_ai_status, update_remote_ai_status  # noqa: E402
from services.email_service import get_cached_emails, sync_emails, test_imap_connection  # noqa: E402
from services.llm import parse_voice_command  # noqa: E402
from services.xuetang_service import get_today_courses, get_xuetang_overview  # noqa: E402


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


class CalendarEventCreate(BaseModel):
    title: str
    start_time: str
    end_time: str | None = None
    location: str | None = None
    notes: str | None = None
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


# --- Health ---
@app.get("/api/health")
def health():
    return {"ok": True, "service": "petable"}


# --- Todos ---
@app.get("/api/todos")
def list_todos():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM todos ORDER BY done ASC, due_date IS NULL, due_date ASC, id DESC"
        ).fetchall()
        return {"todos": [dict(r) for r in rows]}


@app.post("/api/todos")
def create_todo(body: TodoCreate):
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO todos (title, due_date, priority, source) VALUES (?, ?, ?, ?)",
            (body.title.strip(), body.due_date, body.priority, body.source),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"todo": dict(row)}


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
        conn.execute(
            "UPDATE todos SET title = ?, done = ?, due_date = ?, priority = ? WHERE id = ?",
            (title, done, due_date, priority, todo_id),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return {"todo": dict(row)}


@app.delete("/api/todos/{todo_id}")
def delete_todo(todo_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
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
def delete_custom_homework(hw_id: int):
    with get_db() as conn:
        conn.execute("DELETE FROM custom_homeworks WHERE id = ?", (hw_id,))
    return {"ok": True}


@app.post("/api/xuetang/homeworks/dismiss/{hw_id:path}")
def dismiss_synced_homework(hw_id: str):
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO dismissed_homeworks (hw_id) VALUES (?)", (hw_id,))
    return {"ok": True}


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
def list_emails(important_only: bool = True):
    return {"emails": get_cached_emails(important_only=important_only)}


@app.post("/api/emails/sync")
async def trigger_email_sync():
    return await sync_emails()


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
