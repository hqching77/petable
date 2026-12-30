import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.report_ai_status import _codex_turn_state, _inspect_codex_rollout, collect_codex_sessions
from services.ai_status_service import collect_local_ai_status


def event(kind, **values):
    return {"type": "event_msg", "payload": {"type": kind, **values}}


def item(kind, **values):
    return {"type": "response_item", "payload": {"type": kind, **values}}


class CodexStatusTests(unittest.TestCase):
    def test_open_windows_log_with_stale_file_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "current.jsonl"
            now = time.time()
            record = dict(event("task_started"), timestamp=now)
            path.write_text(json.dumps(record) + "\n", encoding="utf8")
            os.utime(path, (now, now - 3600))
            self.assertEqual(_inspect_codex_rollout(path)["state"], "working")

    def test_parallel_calls_and_approval(self):
        events = [
            event("task_started"),
            item("custom_tool_call", name="exec", call_id="a", status="completed",
                 input='await tools.exec_command({cmd:"git push",sandbox_permissions:"require_escalated"})'),
            item("function_call_output", call_id="b"),
            event("token_count"),
        ]
        self.assertEqual(_codex_turn_state(events, 3600), ("waiting", "Needs approval"))
        events.append(item("custom_tool_call_output", call_id="a"))
        self.assertEqual(_codex_turn_state(events, 1)[0], "working")
        events.append(event("task_complete"))
        self.assertEqual(_codex_turn_state(events, 1)[0], "done")

    def test_input_survives_inactivity(self):
        events = [item("function_call", name="request_user_input", call_id="a"), event("token_count")]
        self.assertEqual(_codex_turn_state(events, 7200), ("waiting", "Needs input"))
        self.assertEqual(_codex_turn_state(events + [event("turn_aborted")], 1), ("done", "Stopped"))
        self.assertEqual(_codex_turn_state(events + [event("user_message")], 1)[0], "working")

    def test_confirmation_at_end_of_turn(self):
        for message in ("Should I push these changes?", "请确认是否继续？"):
            events = [item("message", role="assistant", phase="final_answer",
                           content=[{"type": "output_text", "text": message}]), event("task_complete")]
            self.assertEqual(_codex_turn_state(events, 600), ("waiting", "Needs input"))
            events.extend([event("task_started"), event("task_complete", last_agent_message="Pushed.")])
            self.assertEqual(_codex_turn_state(events, 600)[0], "done")

    def test_old_activity_and_normal_commands(self):
        events = [item("function_call", name="exec_command", arguments='{"cmd":"echo require_escalated"}')]
        self.assertEqual(_codex_turn_state(events, 1)[0], "working")
        self.assertEqual(_codex_turn_state(events, 600)[0], "idle")
        events.append(item("function_call", name="exec_command", call_id="c",
                           arguments='{"sandbox_permissions":"require_escalated"}'))
        self.assertEqual(_codex_turn_state(events, 600)[0], "waiting")

    def test_reporter_and_local_server_agree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions = root / "sessions"
            sessions.mkdir()
            path = sessions / "rollout-1.jsonl"
            events = [event("exec_approval_request", call_id="x")] + [event("token_count")] * 80
            path.write_text("".join(json.dumps(e) + "\n" for e in events) + '{"partial":', encoding="utf8")
            os.utime(path, (path.stat().st_atime, path.stat().st_mtime - 7200))
            self.assertEqual(_inspect_codex_rollout(path)["state"], "waiting")
            with patch.dict(os.environ, {"CODEX_HOME": directory}), patch("pathlib.Path.home", return_value=root), \
                    patch("services.ai_status_service._running_process_names", return_value=set()):
                agent, remote = collect_codex_sessions(set())
                local = collect_local_ai_status()["sessions"]
                self.assertEqual(agent["status"], "waiting")
                self.assertEqual(remote[0]["state"], "waiting")
                self.assertEqual(local[0]["state_label"], "Needs approval")
