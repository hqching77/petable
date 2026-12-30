import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

import db
from services import email_service, llm


class MailTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}))

    async def test_rules(self):
        folders = ["INBOX", "School", "Newsletters", "Trash"]
        course = await llm.classify_email("", "Assignment deadline", "", folders)
        self.assertTrue(course["is_important"])
        self.assertEqual(course["recommended_folder"], "School")
        digest = await llm.classify_email("", "Weekly newsletter", "", folders)
        self.assertFalse(digest["is_important"])
        self.assertEqual(digest["recommended_folder"], "Newsletters")
        ambiguous = await llm.classify_email("", "Assignment deadline", "", folders + ["Academic"])
        self.assertIsNone(ambiguous["recommended_folder"])
        routine = await llm.classify_email("", "Service update", "", folders)
        self.assertFalse(routine["is_important"])
        self.assertIsNone(routine["recommended_folder"])

    async def test_provider_fallback_and_folder_validation(self):
        os.environ.update(GEMINI_API_KEY="test", OPENAI_API_KEY="test")
        reply = httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
                               json={"choices": [{"message": {"content": '{"is_important":false,"recommended_folder":"Trash"}'}}]})
        with patch.object(httpx.AsyncClient, "post", new_callable=AsyncMock) as post:
            post.side_effect = [httpx.ConnectTimeout("offline"), reply, reply]
            failed = set()
            for _ in range(2):
                result = await llm.classify_email("", "Update", "", ["INBOX", "Trash"], failed)
                self.assertEqual(result["classifier"], "OpenAI")
                self.assertIsNone(result["recommended_folder"])
                self.assertFalse(result["is_important"])
            self.assertEqual(post.await_count, 3)

    async def test_sync_and_counts(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "test.db"))
        db.init_db()
        db.init_db()
        with db.get_db() as conn:
            conn.execute("""INSERT INTO email_accounts (label,email,imap_host,username,password)
                            VALUES ('demo','demo@example.com','example.com','test','test')""")
        items = [
            dict(uid_key=f"demo@example.com::{i}", account_email="demo@example.com",
                 subject=subject, sender="Test", date="2026-01-01", snippet="", is_read=0)
            for i, subject in enumerate(["Invoice", "Weekly newsletter", "System update"])
        ]
        keys = {item["uid_key"] for item in items}
        folders = ["INBOX", "Finance"]
        with patch.object(email_service, "_fetch_account_raw", return_value=(items, keys, {}, folders, None)), \
                patch.object(email_service, "_move_folder_imap") as move:
            await email_service.sync_emails()
            important = email_service.get_cached_emails()
            self.assertEqual(important["counts"], {"total": 3, "important": 1})
            self.assertEqual(len(important["emails"]), 1)
            self.assertEqual(important["emails"][0]["recommended_folder"], "Finance")
            self.assertEqual(len(email_service.get_cached_emails(False)["emails"]), 3)
            folders.remove("Finance")
            await email_service.sync_emails()
            self.assertIsNone(email_service.get_cached_emails()["emails"][0]["recommended_folder"])
            move.assert_not_called()
