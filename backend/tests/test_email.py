import os
from email.message import EmailMessage
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

import db
from services import email_service, llm


class MailTests(unittest.IsolatedAsyncioTestCase):
    def test_html_preview_and_legacy_css(self):
        message = EmailMessage()
        message.set_content("""
            <html><head><style>96 *{box-sizing:border-box} @media only screen {}</style></head>
            <body><div style="display: none">tracker</div><script>hidden()</script>
            <p>Stay <b>alert</b> &amp; safe.</p><div>Check the sender.</div></body></html>
        """, subtype="html")
        self.assertEqual(email_service._extract_snippet(message), "Stay alert & safe. Check the sender.")
        self.assertEqual(email_service._preview_text("96 *{box-sizing:border-box} .desktop_hide{display:"), "")
        mixed = EmailMessage()
        mixed.set_content("Please check your account.")
        mixed.add_alternative("<p>Other text</p>", subtype="html")
        self.assertEqual(email_service._extract_snippet(mixed), "Please check your account.")

    def test_move_requires_fresh_account_folder(self):
        account = dict(imap_host="example.com", imap_port=993, username="demo", password="test")
        mail = MagicMock()
        mail.list.return_value = ("OK", [
            b'(\\HasNoChildren) "/" "INBOX"', b'(\\NoSelect) "/" "Ryt"',
            b'(\\HasNoChildren) "/" "My Receipts"', b'(\\NonExistent) "/" "Old"',
        ])
        with patch.object(email_service.imaplib, "IMAP4_SSL") as client:
            client.return_value.__enter__.return_value = mail
            self.assertEqual(email_service._list_account_folders(account), ["My Receipts"])
            self.assertFalse(email_service._move_folder_imap(account, "INBOX", "1", "Ryt")[0])
            mail.uid.assert_not_called()
            mail.list.return_value = ("NO", [])
            self.assertEqual(email_service._list_account_folders(account), [])
            self.assertFalse(email_service._move_folder_imap(account, "INBOX", "1", "My Receipts")[0])
            mail.uid.assert_not_called()

    def test_membership_refresh_keeps_seen_mail(self):
        account = dict(email="me@test.com", imap_host="example.com", imap_port=993, username="me", password="test")
        with patch.object(email_service.imaplib, "IMAP4_SSL") as client:
            mail = client.return_value
            mail.list.return_value = ("OK", [])
            mail.select.return_value = ("OK", [b"1"])
            mail.uid.return_value = ("OK", [b"101"])
            items, keys, _, _, error = email_service._fetch_account_raw(account, 0)
            self.assertIsNone(error)
            self.assertEqual(items, [])
            self.assertEqual(keys, {"me@test.com::101"})
            mail.uid.assert_called_once_with("search", None, "UNDELETED")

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
            with db.get_db() as conn:
                conn.execute("UPDATE email_cache SET is_read=1 WHERE uid_key=?", (items[1]["uid_key"],))
                conn.execute("UPDATE email_cache SET folder='Other' WHERE uid_key=?", (items[0]["uid_key"],))
            self.assertEqual(email_service.get_cached_emails()["counts"], {"total": 2, "important": 0})
            self.assertEqual(email_service.get_cached_emails()["emails"], [])
            keys.remove(items[2]["uid_key"])
            items.clear()
            await email_service.sync_emails(limit_per_account=0)
            inbox = email_service.get_cached_emails(False)
            self.assertEqual(inbox["counts"], {"total": 1, "important": 0})
            self.assertTrue(inbox["emails"][0]["is_read"])
            move.return_value = (True, "Moved")
            await email_service.move_email_to_folder(inbox["emails"][0]["uid_key"], "Notes")
            self.assertEqual(email_service.get_cached_emails(False)["counts"]["total"], 0)
