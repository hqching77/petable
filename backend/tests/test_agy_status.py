import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts import report_ai_status as reporter
from services import ai_status_service


ACTIVE = "0e46e29f-b27e-430b-b48e-b69585ddd4f4"
IDLE = "9089f590-feea-4be9-9715-45d383776295"


class AgyStatusTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=root))
        self.cli = self.enterContext(patch.object(reporter.subprocess, "run"))
        self.directory = root / ".gemini" / "antigravity-cli"
        self.directory.mkdir(parents=True)

    def test_status_column_only_in_both_collectors(self):
        self.cli.return_value.stdout = (
            "ID                                    SIZE     MODIFIED          STATUS  TITLE\n"
            + f"{IDLE}  9.4 MB  2026-12-30 19:55  idle    active project\n" * 21
            + f"{ACTIVE}  3.3 MB  2026-12-30 20:53  active  Create tablet screenshot AI interface\n"
        )
        with patch.object(ai_status_service, "_running_process_names", return_value=set()), \
                patch.object(ai_status_service, "collect_codex_sessions", return_value=({}, [])):
            local = ai_status_service.collect_local_ai_status()
        agent, sessions = reporter.collect_agy_sessions(set())
        self.assertEqual(self.cli.call_args.args[0], ["agy", "conversations", "list", "--limit", "0"])
        self.assertEqual(agent["session_count"], 1)
        for result in (sessions, local["sessions"]):
            self.assertEqual([s["id"] for s in result], ["agy:" + ACTIVE])
            self.assertEqual(result[0]["display_name"], "Create tablet screenshot AI interface")

    def test_idle_history_never_reappears(self):
        log = self.directory / "brain" / IDLE / ".system_generated" / "logs" / "transcript.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text('{"type":"USER_INPUT","content":"recent"}\n', encoding="utf8")
        self.cli.return_value.stdout = f"{IDLE}  9.4 MB  2026-12-30 19:55  idle    Active\n"
        self.assertEqual(reporter.collect_agy_sessions({"agy"})[1], [])
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("agy", 5), subprocess.CalledProcessError(1, "agy")):
            self.cli.side_effect = error
            self.assertEqual(reporter.collect_agy_sessions({"agy"})[0]["session_count"], 0)

    def test_only_active_sessions_can_contribute_to_waiting_count(self):
        with closing(sqlite3.connect(self.directory / "conversation_summaries.db")) as conn:
            conn.execute("""CREATE TABLE conversation_summaries
                         (conversation_id, title, workspace_uris, status, not_fully_idle, has_waiting_steps)""")
            for cid in [IDLE, ACTIVE]:
                conn.execute("INSERT INTO conversation_summaries VALUES (?, 'Chat', '[]', 'RUNNING', 1, 1)", (cid,))
            conn.commit()
        self.cli.return_value.stdout = (
            f"{IDLE}  9.4 MB  2026-12-30 19:55  idle    Untitled\n"
            f"{ACTIVE}  3.3 MB  2026-12-30 20:53  \x1b[32mactive\x1b[0m  Example\n"
        )
        agent, sessions = reporter.collect_agy_sessions({"agy"})
        self.assertEqual(agent["waiting_count"], 1)
        self.assertEqual([s["id"] for s in sessions], ["agy:" + ACTIVE])
        self.cli.return_value.stdout = f"{ACTIVE}  3.3 MB  2026-12-30 20:54  idle    Example\n"
        self.assertEqual(reporter.collect_agy_sessions({"agy"})[1], [])
