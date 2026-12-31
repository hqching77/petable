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
    def test_split_gmail_reply_and_nested_history(self):
        msg = EmailMessage()
        msg.set_content("""
            <p>Yes, 3pm works.</p>
            <div class="gmail_quote"><div class="gmail_attr">On Wed, Alex &lt;me@example.com&gt; wrote:</div>
            <blockquote>Can we meet at 3?
            <div class="gmail_quote">On Tue, Lee &lt;lee@example.com&gt; wrote:
            <blockquote>Please arrange a time.</blockquote></div></blockquote></div>
        """, subtype="html")
        self.assertEqual(email_service._extract_snippet(msg), "Yes, 3pm works.")
        text = email_service._extract_snippet(msg, limit=12000)
        result = email_service._split_reply(text, {"email": "Me@example.com"})
        self.assertEqual(result["body"], "Yes, 3pm works.")
        self.assertEqual([(m["from_me"], m["body"]) for m in result["quoted"]],
                         [(True, "Can we meet at 3?"), (False, "Please arrange a time.")])

    def test_split_thu_original_and_plaintext_quotes(self):
        text = ("周四下午可以。\n-----原始邮件-----\n发件人：小王 <me@thu.edu.cn>\n"
                "发送时间：周三 16:00\n收件人：老师\n主题：预约\n老师您好，周四有空吗？")
        result = email_service._split_reply(text, {"email": "me@thu.edu.cn"})
        self.assertEqual(result["body"], "周四下午可以。")
        self.assertTrue(result["quoted"][0]["from_me"])
        self.assertEqual(result["quoted"][0]["body"], "老师您好，周四有空吗？")
        reply = email_service._split_reply("OK\nOn Tue, Me <me@example.com> wrote:\n> Hi\n> Hello",
                                           {"email": "me@example.com"})
        self.assertEqual(reply["quoted"][0]["body"], "Hi\nHello")
        self.assertTrue(reply["quoted"][0]["from_me"])
        anonymous = email_service._split_reply("Yes\n> Are you free?")
        self.assertFalse(anonymous["quoted"][0]["from_me"])
        self.assertEqual(email_service._split_reply("Plain message.")["quoted"], [])

    def test_name_only_quote_must_match_mailbox_recipient(self):
        account = {"email": "student@thu.example"}
        recipients = ['"王同学" <student@thu.example>', 'Lee <other@thu.example>']
        for author, own in (("王同学", True), ("Lee", False), ("王同学 <other@thu.example>", False)):
            text = f"可以。\n-----原始邮件-----\n发件人： {author}\n主题：预约\n请问什么时候方便？"
            result = email_service._split_reply(text, account, recipients)
            self.assertEqual(result["quoted"][0]["from_me"], own)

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
            mail.uid.side_effect = [("OK", [b"101"]), ("OK", [b""])]
            items, keys, flags, _, error = email_service._fetch_account_raw(account, 0)
            self.assertIsNone(error)
            self.assertEqual(items, [])
            self.assertEqual(keys, {"me@test.com::101"})
            self.assertEqual(flags, {"me@test.com::101": True})
            self.assertEqual(mail.uid.call_args_list[0].args, ("search", None, "UNDELETED"))
            self.assertEqual(mail.uid.call_args_list[1].args, ("search", None, "UNDELETED", "UNSEEN"))

    def test_primary_and_inbox_search_are_distinct(self):
        mail = MagicMock(capabilities=())
        mail.uid.return_value = ("OK", [b"22 23"])
        self.assertEqual(email_service._inbox_uids(mail, {"imap_host": "imap.gmail.com"}), [b"22", b"23"])
        mail.uid.assert_called_once_with("search", None, "UNDELETED", "X-GM-RAW", '"in:inbox category:primary"')
        mail.uid.reset_mock()
        mail.uid.return_value = ("OK", [b"33"])
        self.assertEqual(email_service._inbox_uids(mail, {"imap_host": "imap.tsinghua.edu.cn"}), [b"33"])
        mail.uid.assert_called_once_with("search", None, "UNDELETED")
        mail.uid.return_value = ("NO", [None])
        with self.assertRaises(RuntimeError):
            email_service._inbox_uids(mail, {"imap_host": "imap.gmail.com"})

    async def test_dashboard_matches_primary_and_thu(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "test.db"))
        db.init_db()
        with db.get_db() as conn:
            for label, host in (("Gmail", "imap.gmail.com"), ("THU", "imap.tsinghua.edu.cn")):
                address = label.lower() + "@test.com"
                conn.execute("""INSERT INTO email_accounts (label,email,imap_host,username,password)
                                VALUES (?,?,?,?,?)""", (label, address, host, "user", "example"))
            for name, uid, date, folder in (
                ("gmail", 11, "2026-12-30T23:00+08:00", "INBOX"),
                ("gmail", 12, "2026-12-30T12:10+00:00", "INBOX"),
                ("gmail", 13, "2026-12-30T20:26+08:00", "INBOX"),
                ("thu", 14, "2026-12-30T21:00+08:00", "Important"),
                ("thu", 15, "2026-12-30T18:42+08:00", "INBOX"),
            ):
                addr = name + "@test.com"
                conn.execute("""INSERT INTO email_cache
                             (uid_key,account_email,sender,subject,date,folder,snippet,is_read)
                             VALUES (?,?,?,?,?,?,?,?)""",
                             (f"{addr}::{uid}", addr, "Sender", f"Message {uid}", date, folder,
                              '96 *{box-sizing:border-box} .desktop_hide{display:', int(uid == 12)))

        def inbox(host, *args, **kwargs):
            mail = MagicMock(capabilities=())
            mail.select.return_value = ("OK", [b"3"])
            if host == "imap.gmail.com":
                mail.uid.side_effect = [("OK", [b"12 13"]), ("OK", [b"11 12"])]
            else:
                mail.uid.side_effect = [("OK", [b"15"]), ("OK", [b""])]
            return mail

        with patch.object(email_service.imaplib, "IMAP4_SSL", side_effect=inbox):
            response = await email_service.sync_emails(limit_per_account=0)
        self.assertEqual(response["errors"], [])
        result = email_service.get_cached_emails(False)
        self.assertEqual(result["counts"]["total"], 3)
        messages = result["emails"]
        self.assertEqual([(m["account_label"], m["is_read"], m["subject"]) for m in messages], [
            ("Gmail", 1, "Message 13"), ("Gmail", 0, "Message 12"), ("THU", 1, "Message 15"),
        ])
        self.assertTrue(all(not m["snippet"] for m in messages))

        html = EmailMessage()
        html.set_content("""<head><style>96 *{box-sizing:border-box} .mobile {display:none}</style></head>
            <div style="display:none">secret</div><p>Stay alert.</p><p>Check your account.</p>""", subtype="html")
        with patch.object(email_service.imaplib, "IMAP4_SSL") as client:
            mail = client.return_value.__enter__.return_value
            mail.select.return_value = ("OK", [b"2"])
            mail.uid.return_value = ("OK", [(b"1 (UID 12 BODY[]", html.as_bytes())])
            preview = await email_service.get_email_preview(messages[1]["uid_key"])
            self.assertEqual(preview["body"], "Stay alert.\nCheck your account.")
            mail.select.assert_called_once_with("INBOX", readonly=True)
            mail.uid.assert_called_once_with("fetch", "12", "(BODY.PEEK[])")
        repaired = email_service.get_cached_emails(False)["emails"][1]
        self.assertEqual(repaired["snippet"], "Stay alert. Check your account.")
        self.assertFalse(repaired["is_read"])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}))

    async def test_ad_can_only_suggest_exact_user_folder(self):
        for other in (["Trash", "Deleted", "[Gmail]/Trash", "To delete"], []):
            ad = await llm.classify_email("", "Special discount", "Unsubscribe", other)
            self.assertEqual(ad["category"], "ad")
            self.assertIsNone(ad["recommended_folder"])
            self.assertIsNone(ad["next_step"])
        folders = ["Ryt", "Trash", "To be delete", "Finance"]
        ad = await llm.classify_email("", "Flash sale", "Unsubscribe", folders)
        self.assertEqual(ad["recommended_folder"], "To be delete")
        notice = await llm.classify_email("", "Protect yourself from scams", "Unsubscribe", folders)
        self.assertEqual(notice["category"], "security")
        self.assertNotEqual(notice["recommended_folder"], "To be delete")
        self.assertTrue(notice["next_step"])
        mail = MagicMock()
        mail.list.return_value = ("OK", [b'() "/" "Ryt"', b'() "/" "Finance"', b'() "/" "To be delete"'])
        self.assertEqual(email_service._listed_folders(mail), ["Finance", "To be delete"])

    async def test_structured_mail_choices(self):
        response = {"is_important": True, "category": "academic", "summary": "Reply by Friday.",
                    "next_step": "Confirm the appointment", "recommended_folder": "Ryt", "_provider": "OpenAI"}
        with patch.object(llm, "_call_llm", return_value=response) as classify:
            verdict = await llm.classify_email("", "Meeting", "", ["School", "Ryt", "To be delete", "Trash"])
            schema = classify.call_args.kwargs["schema"]
            self.assertEqual(schema["properties"]["recommended_folder"]["enum"], ["School", None])
            self.assertFalse(schema["additionalProperties"])
            self.assertIsNone(verdict["recommended_folder"])
            self.assertEqual(verdict["next_step"], "Confirm the appointment")
            response.update(category="ad", recommended_folder="School")
            ad = await llm.classify_email("", "Sale", "", ["School", "To be delete"])
            self.assertEqual(ad["recommended_folder"], "To be delete")
            self.assertIsNone(ad["next_step"])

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
                               json={"choices": [{"message": {"content": '{"is_important":false,"category":"other","summary":"Test update","next_step":null,"recommended_folder":"Trash"}'}}]})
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
            important = email_service.get_cached_emails(True)
            self.assertEqual(important["counts"], {"total": 3, "important": 1})
            self.assertEqual(len(important["emails"]), 1)
            self.assertNotIn("recommended_folder", important["emails"][0])
            with patch.object(email_service, "_list_account_folders", return_value=["Finance"]):
                advice = await email_service.get_email_advice(important["emails"][0]["uid_key"])
                self.assertEqual(advice["recommended_folder"], "Finance")
            self.assertEqual(len(email_service.get_cached_emails(False)["emails"]), 3)
            folders.remove("Finance")
            await email_service.sync_emails()
            with patch.object(email_service, "_list_account_folders", return_value=[]):
                advice = await email_service.get_email_advice(important["emails"][0]["uid_key"])
                self.assertIsNone(advice["recommended_folder"])
            move.assert_not_called()
            with db.get_db() as conn:
                conn.execute("UPDATE email_cache SET is_read=1 WHERE uid_key=?", (items[1]["uid_key"],))
                conn.execute("UPDATE email_cache SET folder='Other' WHERE uid_key=?", (items[0]["uid_key"],))
            self.assertEqual(email_service.get_cached_emails(True)["counts"], {"total": 2, "important": 0})
            self.assertEqual(email_service.get_cached_emails(True)["emails"], [])
            keys.remove(items[2]["uid_key"])
            items.clear()
            await email_service.sync_emails(limit_per_account=0)
            inbox = email_service.get_cached_emails(False)
            self.assertEqual(inbox["counts"], {"total": 1, "important": 0})
            self.assertTrue(inbox["emails"][0]["is_read"])
            move.return_value = (True, "Moved")
            await email_service.move_email_to_folder(inbox["emails"][0]["uid_key"], "Notes")
            self.assertEqual(email_service.get_cached_emails(False)["counts"]["total"], 0)
