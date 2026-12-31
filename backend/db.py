import sqlite3
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "petable.db"


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                due_date TEXT,
                priority TEXT NOT NULL DEFAULT 'normal',
                source TEXT NOT NULL DEFAULT 'manual',
                sort_order INTEGER NOT NULL DEFAULT 0,
                archived INTEGER NOT NULL DEFAULT 0,
                deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS calendar_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT,
                location TEXT,
                notes TEXT,
                source TEXT NOT NULL DEFAULT 'manual',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS custom_homeworks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course TEXT NOT NULL,
                title TEXT NOT NULL,
                deadline TEXT,
                done INTEGER NOT NULL DEFAULT 0,
                notes TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS dismissed_homeworks (
                hw_id TEXT PRIMARY KEY,
                dismissed_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS homework_state (
                hw_id TEXT PRIMARY KEY,
                sort_order INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS notice_state (
                notice_id TEXT PRIMARY KEY,
                is_read INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS email_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                imap_host TEXT NOT NULL,
                imap_port INTEGER NOT NULL DEFAULT 993,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS email_cache (
                uid_key TEXT PRIMARY KEY,
                account_email TEXT NOT NULL,
                sender TEXT NOT NULL,
                subject TEXT NOT NULL,
                date TEXT,
                snippet TEXT,
                is_important INTEGER NOT NULL DEFAULT 0,
                summary TEXT,
                category TEXT,
                folder TEXT NOT NULL DEFAULT 'INBOX',
                recommended_folder TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                fetched_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS skipped_courses (
                course_key TEXT PRIMARY KEY,
                skipped_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS ai_replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            """
        )
        # Safe migrations for existing databases
        for col_sql in (
            "ALTER TABLE email_cache ADD COLUMN folder TEXT NOT NULL DEFAULT 'INBOX'",
            "ALTER TABLE email_cache ADD COLUMN next_step TEXT",
            "ALTER TABLE email_cache ADD COLUMN approved_todo_id INTEGER",
            "ALTER TABLE email_cache ADD COLUMN recommended_folder TEXT",
            "ALTER TABLE email_cache ADD COLUMN classifier TEXT",
            "ALTER TABLE email_cache ADD COLUMN classification_context TEXT",
            "ALTER TABLE email_cache ADD COLUMN is_read INTEGER NOT NULL DEFAULT 0",
        ):
            try:
                conn.execute(col_sql)
            except sqlite3.OperationalError:
                pass

        # Migrate existing todos table columns
        todo_cols = {row["name"] for row in conn.execute("PRAGMA table_info(todos)").fetchall()}
        if "sort_order" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE todos SET sort_order = id WHERE sort_order = 0")
        if "archived" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        if "deleted" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0")

        # Migrate legacy dismissed_homeworks into homework_state as deleted
        conn.execute(
            """
            INSERT OR IGNORE INTO homework_state (hw_id, sort_order, status)
            SELECT hw_id, 0, 'deleted' FROM dismissed_homeworks
            """
        )


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
