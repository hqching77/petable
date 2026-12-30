import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import db
from main import app


class CalendarTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "calendar.db"))
        self.client = self.enterContext(TestClient(app))
        self.fields = dict(title="Study", start_time="2026-03-01T15:00", end_time="2026-03-01T16:00",
                           location="Library", notes="Bring book")
        result = self.client.post("/api/calendar", json={**self.fields, "source": "voice"})
        self.original = result.json()["event"]
        self.path = f"/api/calendar/{self.original['id']}"

    def test_edit_preserves_identity_and_source(self):
        fields = dict(title="Lab", start_time="2026-03-02T08:30", end_time=None, location="", notes="Kit")
        response = self.client.put(self.path, json=fields)
        self.assertEqual(response.status_code, 200)
        expected = {**self.original, **fields}
        self.assertEqual(response.json()["event"], expected)
        self.assertEqual(self.client.get("/api/calendar").json()["events"], [expected])
        self.client.delete(self.path)
        self.assertEqual(self.client.put(self.path, json=fields).status_code, 404)
        self.assertEqual(self.client.get("/api/calendar").json()["events"], [])

    def test_invalid_edit_preserves_saved_event(self):
        for change in ({"title": " "}, {"start_time": "invalid"}, {"end_time": "2026-03-01T14:00"}):
            response = self.client.put(self.path, json={**self.fields, **change})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/api/calendar").json()["events"], [self.original])
