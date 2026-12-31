import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import db
from main import app
from services import email_service


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        import os
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": "", "GEMINI_API_KEY": ""}))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "mail.db"))
        self.client = self.enterContext(TestClient(app))
        self.enterContext(patch.object(email_service, "_list_account_folders", return_value=["School", "To be delete"]))
        self.move = self.enterContext(patch.object(email_service, "_move_folder_imap", return_value=(True, "Moved")))
        with db.get_db() as conn:
            conn.execute("""INSERT INTO email_accounts (label,email,imap_host,username,password)
                            VALUES ('Test','demo@test.com','imap.test','test','test')""")
            for uid, subject in [(1, "Assignment deadline"), (2, "Discount promotion")]:
                conn.execute("""INSERT INTO email_cache (uid_key,account_email,sender,subject,snippet)
                                VALUES (?, 'demo@test.com','Teacher',?,?)""",
                             (f"demo@test.com::{uid}", subject, subject))

    def test_suggestion_needs_approval_and_is_idempotent(self):
        key = "demo@test.com::1"
        response = self.client.post("/api/emails/advice/" + key)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["recommended_folder"], "School")
        self.assertTrue(result["summary"])
        self.assertTrue(result["next_step"])
        self.assertIsNone(result["todo_id"])
        self.assertEqual(self.client.get("/api/todos").json()["todos"], [])
        route = "/api/emails/todo/" + key
        title = result["next_step"]
        self.assertEqual(self.client.post(route, json={"title": title}).status_code, 422)
        self.assertEqual(self.client.post(route, json={"title": "changed", "approved": True}).status_code, 409)
        self.assertEqual(self.client.get("/api/todos").json()["todos"], [])
        for _ in range(2):
            task = self.client.post(route, json={"title": title, "approved": True}).json()["todo"]
            self.assertEqual(task["title"], title)
        self.assertEqual(len(self.client.get("/api/todos").json()["todos"]), 1)
        self.assertEqual(self.client.post("/api/emails/advice/" + key).json()["todo_id"], task["id"])
        self.move.assert_not_called()

    def test_ads_require_explicit_move(self):
        key = "demo@test.com::2"
        result = self.client.post("/api/emails/advice/" + key).json()
        self.assertEqual(result["recommended_folder"], "To be delete")
        self.assertIsNone(result["next_step"])
        route = "/api/emails/move/" + key
        for fields in ({}, {"approved": False}):
            self.assertEqual(self.client.post(route, json={"target_folder": "To be delete", **fields}).status_code, 422)
        self.move.assert_not_called()
        response = self.client.post(route, json={"approved": True, "target_folder": "To be delete"})
        self.assertTrue(response.json()["ok"])
        self.move.assert_called_once()
        self.assertEqual(self.client.get("/api/todos").json()["todos"], [])
