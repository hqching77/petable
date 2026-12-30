import asyncio
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import imaplib
import re
from typing import Any

from db import get_db
from services.llm import classify_email


def _decode_mime(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for chunk, encoding in parts:
        if isinstance(chunk, bytes):
            try:
                out.append(chunk.decode(encoding or "utf-8", errors="replace"))
            except LookupError:
                out.append(chunk.decode("utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out).strip()


def _extract_snippet(msg: email.message.Message) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp.lower():
                continue
            if ctype == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    body = payload.decode(charset, errors="replace")
                    break
        if not body:
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        html = payload.decode(charset, errors="replace")
                        body = re.sub(r"<[^>]+>", " ", html)
                        break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            body = payload.decode(charset, errors="replace")
            if msg.get_content_type() == "text/html":
                body = re.sub(r"<[^>]+>", " ", body)

    body = re.sub(r"\s+", " ", body).strip()
    return body[:500]


def _fetch_account_raw(account: dict[str, Any], limit: int = 15) -> tuple[list[dict[str, Any]], str | None]:
    items: list[dict[str, Any]] = []
    try:
        mail = imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15)
        mail.login(account["username"], account["password"])
        mail.select("INBOX", readonly=True)
        status, data = mail.uid("search", None, "ALL")
        if status != "OK" or not data or not data[0]:
            mail.logout()
            return [], None

        uids = data[0].split()[-limit:]
        for uid_bytes in reversed(uids):
            uid = uid_bytes.decode("ascii", errors="ignore")
            uid_key = f"{account['email']}::{uid}"
            status_f, msg_data = mail.uid("fetch", uid_bytes, "(RFC822)")
            if status_f != "OK" or not msg_data or not msg_data[0]:
                continue
            raw_bytes = msg_data[0][1]
            if not isinstance(raw_bytes, bytes):
                continue
            msg = email.message_from_bytes(raw_bytes)
            sender = _decode_mime(msg.get("From"))
            subject = _decode_mime(msg.get("Subject")) or "(No Subject)"
            raw_date = msg.get("Date")
            iso_date = raw_date or ""
            if raw_date:
                try:
                    iso_date = parsedate_to_datetime(raw_date).isoformat(timespec="minutes")
                except Exception:
                    iso_date = raw_date
            snippet = _extract_snippet(msg)
            items.append(
                {
                    "uid_key": uid_key,
                    "account_email": account["email"],
                    "sender": sender,
                    "subject": subject,
                    "date": iso_date,
                    "snippet": snippet,
                }
            )
        mail.logout()
        return items, None
    except Exception as exc:
        return [], f"{account['email']}: {exc}"


def test_imap_connection(imap_host: str, imap_port: int, username: str, password: str) -> dict[str, Any]:
    try:
        mail = imaplib.IMAP4_SSL(imap_host.strip(), int(imap_port), timeout=15)
        mail.login(username.strip(), password)
        status, data = mail.select("INBOX", readonly=True)
        msg_count = int(data[0]) if status == "OK" and data and data[0] else 0
        mail.logout()
        return {"ok": True, "message": f"Connected! INBOX has {msg_count} messages."}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}


async def sync_emails(limit_per_account: int = 15) -> dict[str, Any]:
    with get_db() as conn:
        accounts = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM email_accounts WHERE enabled = 1 ORDER BY id ASC"
            ).fetchall()
        ]
        existing_keys = {
            r["uid_key"]
            for r in conn.execute("SELECT uid_key FROM email_cache").fetchall()
        }

    errors: list[str] = []
    new_count = 0

    for acc in accounts:
        raw_items, err = await asyncio.to_thread(_fetch_account_raw, acc, limit_per_account)
        if err:
            errors.append(err)
            continue

        for item in raw_items:
            if item["uid_key"] in existing_keys:
                continue
            verdict = await classify_email(item["sender"], item["subject"], item["snippet"])
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO email_cache
                    (uid_key, account_email, sender, subject, date, snippet, is_important, summary, category)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["uid_key"],
                        item["account_email"],
                        item["sender"],
                        item["subject"],
                        item["date"],
                        item["snippet"],
                        1 if verdict["is_important"] else 0,
                        verdict["summary"],
                        verdict["category"],
                    ),
                )
            existing_keys.add(item["uid_key"])
            new_count += 1

    return {"synced_new": new_count, "accounts_checked": len(accounts), "errors": errors}


def get_cached_emails(important_only: bool = True, limit: int = 40) -> list[dict[str, Any]]:
    with get_db() as conn:
        if important_only:
            rows = conn.execute(
                "SELECT * FROM email_cache WHERE is_important = 1 ORDER BY date DESC, fetched_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM email_cache ORDER BY date DESC, fetched_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
