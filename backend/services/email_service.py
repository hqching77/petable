import asyncio
import email
from email.message import Message
from html.parser import HTMLParser
from email.header import decode_header
from email.utils import getaddresses, parsedate_to_datetime
import imaplib
import json
import os
import re
from typing import Any

from db import get_db
from services.llm import classify_email, verified_recommendation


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


# Preserve quote boundaries through HTML-to-text conversion, including clients
# that wrap the original email in a div without an "On ... wrote:" attribution.
_QUOTE_BREAK = "\ue000"


class _VisibleText(HTMLParser):
    """Collect text only, ignoring email styles, scripts and hidden preheaders."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []

    blocks = {"p", "div", "li", "tr", "section", "h1", "h2", "h3", "h4", "table", "blockquote"}

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "hr", "img", "input", "link", "meta", "source", "wbr", "area", "col", "embed"):
            if not self.hidden:
                self.parts.append("\n" if tag in ("br", "hr") else " ")
            return
        props = dict(attrs)
        if self.hidden or tag in ("head", "style", "script", "title", "template", "svg", "noscript") or (
            "hidden" in props or re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden|mso-hide\s*:\s*all)",
                                           props.get("style") or "", re.I)
        ):
            self.hidden.append(tag)
        elif tag == "blockquote" or (props.get("id") or "").lower() in {"divrplyfwdmsg", "replysplit", "appendonsend"} or (
            {"gmail_quote", "yahoo_quoted", "protonmail_quote", "moz-cite-prefix", "qqmail_quote"}
            & set((props.get("class") or "").lower().split())
        ):
            self.parts.append("\n" + _QUOTE_BREAK + "\n")
        elif tag in self.blocks:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                while self.hidden.pop() != tag:
                    pass
        elif tag in self.blocks:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


_QUOTE_HEADER = re.compile(
    r"^(?:On .{1,500} wrote\s*[:：]|.{1,400}(?:写道|寫道|写信道)\s*[:：]|"
    r"[-_]{2,}\s*(?:original message|原始邮件|原始郵件|邮件原文|原邮件|回复邮件)\s*[-_]{2,})$",
    re.I,
)
_QUOTE_FROM = re.compile(r"^(?:from|发件人|寄件者|发信人)\s*[:：]", re.I)
_QUOTE_META = re.compile(r"^(?:to|sent|date|cc|subject|收件人|抄送|发送时间|日期|主题|主旨|寄件日期)\s*[:：]", re.I)


def _split_reply(
    text: str, account: dict[str, Any] | None = None, recipients: list[str] | None = None,
) -> dict[str, Any]:
    """Keep the current reply separate from attributed and nested quoted messages."""
    lines = text.splitlines()
    own_addresses = {
        address.strip().casefold() for address in ((account or {}).get("email"), (account or {}).get("username"))
        if address and "@" in address
    }
    # Some THU replies quote only a display name. Match it only to a To/Cc
    # recipient whose address actually belongs to this mailbox.
    names = {
        name.strip().casefold() for name, address in getaddresses(recipients or [])
        if name and address.casefold() in own_addresses
    }
    parts = []
    body: list[str] = []
    header = ""
    quoted = False

    def finish():
        if not body:
            return
        addresses = {a.casefold() for a in re.findall(r"[\w.+%-]+@[\w.-]+\.[a-zA-Z]{2,}", header)}
        author = _QUOTE_FROM.sub("", header).strip(' "').casefold()
        from_me = bool(own_addresses & addresses) if addresses else author in names
        parts.append({"body": "\n".join(body), "header": header, "from_me": from_me})
        body.clear()

    reply = ""
    for i, raw in enumerate(lines):
        line = re.sub(r"^(?:\s*>\s*)+", "", raw).strip()
        if not line:
            continue
        is_sender = _QUOTE_FROM.match(line) and (quoted or any(
            _QUOTE_META.match(field.lstrip("> ")) for field in lines[i + 1:i + 5]
        ))
        boundary = line == _QUOTE_BREAK or _QUOTE_HEADER.fullmatch(line) or is_sender
        if boundary or (not quoted and raw.lstrip().startswith(">")):
            if not quoted:
                reply = "\n".join(body)
                body.clear()
                quoted = True
            elif body:
                finish()
                header = ""
            if boundary:
                if line != _QUOTE_BREAK and (is_sender or not line.startswith(("-", "_"))):
                    header = line
                continue
        if quoted and not body and (_QUOTE_META.match(line) or re.fullmatch(r"[-_]{4,}", line)):
            continue
        body.append(line)
    if quoted:
        finish()
    else:
        reply = "\n".join(body)
    return {"body": reply, "quoted": parts}


def _preview_text(body: str, html: bool = False, limit: int = 500) -> str:
    if html or re.search(r"<(?:html|head|style|body|table|div|p|script|span|br|a)\b", body, re.I):
        parser = _VisibleText()
        parser.feed(body)
        parser.close()
        body = "".join(parser.parts)
    body = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad\u034f]", "", body)
    # Legacy previews sometimes start with a stylesheet and end midway through a rule.
    body = re.sub(r"(?is)<!--.*?-->|/\*.*?\*/", " ", body)
    body = re.sub(r"(?im)(?:^|(?<=\}))\s*[^{}\n]{0,180}\{(?=\s*[-\w]+\s*:)[^{}]*(?:\}|$)", " ", body)
    body = re.sub(r"(?i)@(?:import|charset)\s+[^;]+;", " ", body)
    if re.search(r"@media\s|(?:box-sizing|text-size-adjust|mso-[\w-]+|border-collapse)\s*:|"
                 r"[\w.#*-]+\s*\{\s*[-\w]+\s*:|(?:^|;)\s*(?:font-size|line-height|display|padding|margin)\s*:", body, re.I):
        return ""
    if limit <= 500:
        primary = _split_reply(body)["body"]
        return " ".join(primary.split())[:limit]
    lines = (" ".join(line.split()) for line in body.splitlines())
    return "\n".join(line for line in lines if line)[:limit]


def _extract_snippet(msg: Message, limit: int = 500) -> str:
    if msg.get_content_disposition() == "attachment" or msg.get_filename():
        return ""
    if msg.get_content_maintype() == "multipart":
        parts = sorted(msg.get_payload(), key=lambda child: child.get_content_type() == "text/html")
        for part in parts:
            text = _extract_snippet(part, limit)
            if text:
                return text
        return ""
    if msg.get_content_type() not in ("text/plain", "text/html"):
        return ""
    payload = msg.get_payload(decode=True) or b""
    try:
        charset = msg.get_content_charset() or "utf-8"
        if charset.lower() in {"gb2312", "gbk"}:
            charset = "gb18030"
        text = payload.decode(charset, errors="replace")
    except LookupError:
        text = payload.decode("utf-8", errors="replace")
    return _preview_text(text, html=msg.get_content_type() == "text/html", limit=limit)


def _parse_imap_list_line(line: bytes) -> str | None:
    # Consume the flags and delimiter first. Mailbox names may contain spaces.
    match = re.fullmatch(rb'\(([^)]*)\)\s+(?:NIL|"(?:\\.|[^"\\])*")\s+(.+)', line, re.I)
    if not match:
        return None
    flags, raw = match.groups()
    if {b"\\noselect", b"\\nonexistent"} & set(flags.lower().split()):
        return None
    if raw.startswith(b'"'):
        if not raw.endswith(b'"'):
            return None
        raw = re.sub(rb'\\(["\\])', rb'\1', raw[1:-1])
    if not raw or any(c in raw for c in (b"\r", b"\n", b"\0")):
        return None
    return raw.decode("utf-8", errors="replace")


def _listed_folders(mail: imaplib.IMAP4_SSL) -> list[str]:
    status, data = mail.list()
    if status != "OK" or not data:
        return []
    folders = []
    for line in data:
        if isinstance(line, bytes):
            name = _parse_imap_list_line(line)
            # Exclude the unwanted Ryt label even when Gmail returns it in LIST.
            if name and name.strip().casefold() not in {"inbox", "ryt"} and name not in folders:
                folders.append(name)
    return folders


def _list_account_folders(account: dict[str, Any]) -> list[str]:
    try:
        with imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15) as mail:
            mail.login(account["username"], account["password"])
            return _listed_folders(mail)
    except (OSError, imaplib.IMAP4.error):
        return []


async def get_all_email_folders(account_email: str | None = None) -> dict[str, list[str]]:
    with get_db() as conn:
        accounts = [dict(row) for row in conn.execute(
            "SELECT * FROM email_accounts WHERE enabled = 1 AND (? IS NULL OR email = ?)",
            (account_email, account_email),
        )]
    lists = await asyncio.gather(*(asyncio.to_thread(_list_account_folders, acc) for acc in accounts))
    return {acc["email"]: folders for acc, folders in zip(accounts, lists)}


def _inbox_uids(mail: imaplib.IMAP4_SSL, account: dict[str, Any]) -> list[bytes]:
    """Gmail's INBOX spans all tabs. Other IMAP accounts use their selected INBOX."""
    host = account["imap_host"].strip().lower().rstrip(".")
    gmail = host in {"imap.gmail.com", "imap.googlemail.com"} or b"X-GM-EXT-1" in mail.capabilities
    criteria = ["UNDELETED"]
    if gmail:
        criteria.extend(["X-GM-RAW", '"in:inbox category:primary"'])
    status, data = mail.uid("search", None, *criteria)
    if status != "OK" or not data or not isinstance(data[0], bytes):
        raise RuntimeError("Cannot list Gmail Primary" if gmail else "Cannot list INBOX messages")
    return data[0].split()


def _fetch_account_raw(account: dict[str, Any], limit: int = 15) -> tuple[list[dict[str, Any]], set[str], dict[str, bool], list[str], str | None]:
    items: list[dict[str, Any]] = []
    inbox_uid_keys: set[str] = set()
    seen_map: dict[str, bool] = {}
    folders: list[str] = []
    try:
        mail = imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15)
        mail.login(account["username"], account["password"])
        if limit > 0:
            folders = _listed_folders(mail)
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("Cannot open INBOX")
        all_uids = _inbox_uids(mail, account)
        for uid in all_uids:
            inbox_uid_keys.add(f"{account['email']}::{uid.decode('ascii')}")

        # Refresh read flags even when the dashboard is only checking membership.
        if all_uids:
            status, data = mail.uid("search", None, "UNDELETED", "UNSEEN")
            if status == "OK" and data and isinstance(data[0], bytes):
                unread = set(data[0].split())
                seen_map = {
                    f"{account['email']}::{uid.decode('ascii')}": uid not in unread
                    for uid in all_uids
                }

        uids = all_uids[-limit:] if limit > 0 else []
        if limit > 0:
            # Repair pre-upgrade CSS previews even after they leave the newest page.
            with get_db() as conn:
                damaged = {
                    row["uid_key"] for row in conn.execute(
                        """SELECT uid_key, snippet FROM email_cache
                           WHERE account_email = ? AND folder = 'INBOX' AND snippet LIKE '%{%'""",
                        (account["email"],),
                    ) if not _preview_text(row["snippet"])
                }
            older = [uid for uid in all_uids[:-limit] if f"{account['email']}::{uid.decode('ascii')}" in damaged]
            uids = older[-limit:] + uids
        for uid_bytes in reversed(uids):
            uid = uid_bytes.decode("ascii", errors="ignore")
            uid_key = f"{account['email']}::{uid}"
            status_f, msg_data = mail.uid("fetch", uid_bytes, "(FLAGS BODY.PEEK[])")
            if status_f != "OK" or not msg_data or not msg_data[0]:
                continue
            meta_bytes = msg_data[0][0] if isinstance(msg_data[0], tuple) else b""
            raw_bytes = msg_data[0][1] if isinstance(msg_data[0], tuple) else None
            if not isinstance(raw_bytes, bytes):
                continue
            is_seen = b"\\seen" in meta_bytes.lower()
            seen_map[uid_key] = is_seen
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
                    "is_read": 1 if is_seen else 0,
                }
            )
        mail.logout()
        return items, inbox_uid_keys, seen_map, folders, None
    except Exception as exc:
        return [], inbox_uid_keys, seen_map, folders, f"{account['email']}: {exc}"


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

    failed: set[str] = set()
    providers = [name for name in ("GEMINI", "OPENAI") if os.getenv(name + "_API_KEY", "").strip()]
    errors: list[str] = []
    new_count = 0

    for acc in accounts:
        raw_items, inbox_uid_keys, seen_map, folders, err = await asyncio.to_thread(_fetch_account_raw, acc, limit_per_account)
        if err:
            errors.append(err)
            continue

        # Sync back changes made in original mailbox (read flags + removed/moved out of INBOX)
        with get_db() as conn:
            for ukey, is_seen in seen_map.items():
                conn.execute("UPDATE email_cache SET is_read = ? WHERE uid_key = ?", (1 if is_seen else 0, ukey))
            cached_inbox = conn.execute(
                "SELECT uid_key FROM email_cache WHERE account_email = ? AND folder = 'INBOX'",
                (acc["email"],),
            ).fetchall()
            for row in cached_inbox:
                if row["uid_key"] not in inbox_uid_keys:
                    conn.execute("DELETE FROM email_cache WHERE uid_key = ?", (row["uid_key"],))
            if limit_per_account == 0:
                continue
            cached = {
                row["uid_key"]: row
                for row in conn.execute(
                    "SELECT uid_key, classifier, classification_context FROM email_cache WHERE account_email = ?",
                    (acc["email"],),
                )
            }
            # Drop stale suggestions even when LIST returns an empty set.
            for row in conn.execute(
                "SELECT uid_key, recommended_folder FROM email_cache WHERE account_email = ? AND recommended_folder IS NOT NULL",
                (acc["email"],),
            ):
                if row["recommended_folder"] not in folders:
                    conn.execute("UPDATE email_cache SET recommended_folder = NULL WHERE uid_key = ?", (row["uid_key"],))

        context = _advice_context(folders, providers)
        for item in raw_items:
            previous = cached.get(item["uid_key"])
            if previous:
                with get_db() as conn:
                    conn.execute(
                        "UPDATE email_cache SET sender = ?, subject = ?, date = ?, snippet = ? WHERE uid_key = ?",
                        (item["sender"], item["subject"], item["date"], item["snippet"], item["uid_key"]),
                    )
            if previous and previous["classification_context"] == context:
                if previous["classifier"] != "Rules" or len(failed) >= len(providers):
                    continue
            verdict = await classify_email(
                item["sender"], item["subject"], item["snippet"] or "", folders, failed
            )
            if verdict["recommended_folder"] not in folders:
                verdict["recommended_folder"] = None
            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO email_cache
                    (uid_key, account_email, sender, subject, date, snippet, is_important, summary,
                     category, recommended_folder, is_read, classifier, classification_context, next_step)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(uid_key) DO UPDATE SET
                        is_important = excluded.is_important, summary = excluded.summary,
                        category = excluded.category, recommended_folder = excluded.recommended_folder,
                        classifier = excluded.classifier, classification_context = excluded.classification_context,
                        next_step = excluded.next_step
                    WHERE email_cache.folder = 'INBOX'
                    """,
                    (item["uid_key"], item["account_email"], item["sender"], item["subject"],
                     item["date"], item["snippet"], int(verdict["is_important"]), verdict["summary"],
                     verdict["category"], verdict["recommended_folder"], item.get("is_read", 0),
                     verdict["classifier"], context, verdict["next_step"]),
                )
            if previous is None:
                new_count += 1

    return {"synced_new": new_count, "accounts_checked": len(accounts), "errors": errors}


def _advice_context(folders: list[str], providers: list[str]) -> str:
    return json.dumps(["advice-v1", sorted(folders), providers])


async def get_email_advice(uid_key: str) -> dict[str, Any] | None:
    """Produce data for the preview. This operation cannot move mail or create a Todo."""
    with get_db() as conn:
        row = conn.execute(
            """SELECT m.*, a.imap_host, a.imap_port, a.username, a.password
               FROM email_cache m JOIN email_accounts a ON a.email = m.account_email
               WHERE m.uid_key = ? AND a.enabled = 1 AND m.folder = 'INBOX' COLLATE NOCASE""",
            (uid_key,),
        ).fetchone()
    if not row:
        return None
    folders = await asyncio.to_thread(_list_account_folders, dict(row))
    providers = [name for name in ("GEMINI", "OPENAI") if os.getenv(name + "_API_KEY", "").strip()]
    context = _advice_context(folders, providers)
    if row["classification_context"] == context and row["summary"] and row["category"]:
        verdict = dict(row)
    else:
        verdict = await classify_email(row["sender"], row["subject"], _preview_text(row["snippet"] or ""), folders)
        with get_db() as conn:
            conn.execute(
                """UPDATE email_cache SET summary = ?, next_step = ?, category = ?, recommended_folder = ?,
                          classifier = ?, classification_context = ?, is_important = ?
                   WHERE uid_key = ? AND folder = 'INBOX'""",
                (verdict["summary"], verdict["next_step"], verdict["category"], verdict["recommended_folder"],
                 verdict["classifier"], context, int(verdict["is_important"]), uid_key),
            )
    category = verdict["category"]
    return {
        "uid_key": uid_key, "folders": folders, "category": category,
        "summary": verdict["summary"], "next_step": None if category == "ad" else verdict["next_step"],
        "recommended_folder": verified_recommendation(category, verdict["recommended_folder"], folders),
        "todo_id": row["approved_todo_id"], "classifier": verdict["classifier"],
    }


def _read_preview(account: dict[str, Any], uid: str) -> dict[str, Any]:
    with imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15) as mail:
        mail.login(account["username"], account["password"])
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("Cannot open Inbox")
        status, data = mail.uid("fetch", uid, "(BODY.PEEK[])")
        if status == "OK":
            for part in data or []:
                if isinstance(part, tuple) and isinstance(part[1], bytes):
                    msg = email.message_from_bytes(part[1])
                    recipients = [_decode_mime(value) for field in ("To", "Cc") for value in msg.get_all(field, [])]
                    return _split_reply(_extract_snippet(msg, limit=12000), account, recipients)
    return {"body": "", "quoted": []}


async def get_email_preview(uid_key: str) -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            """SELECT a.*, m.snippet FROM email_cache m JOIN email_accounts a ON a.email = m.account_email
               WHERE m.uid_key = ? AND a.enabled = 1 AND m.folder = 'INBOX' COLLATE NOCASE""",
            (uid_key,),
        ).fetchone()
    if not row:
        return {"body": "", "error": "This message is no longer in the Inbox."}
    uid = uid_key.rsplit("::", 1)[-1]
    try:
        preview = await asyncio.to_thread(_read_preview, dict(row), uid)
    except (OSError, imaplib.IMAP4.error, RuntimeError, ValueError):
        cached = _preview_text(row["snippet"] or "")
        if cached:
            return {"body": cached, "quoted": [], "cached": True}
        return {"body": "", "quoted": [], "error": "Could not load the latest preview."}
    if preview["body"] or preview["quoted"]:
        with get_db() as conn:
            conn.execute("UPDATE email_cache SET snippet = ? WHERE uid_key = ?",
                         (" ".join(preview["body"].split())[:500], uid_key))
    return preview


def _mark_read_imap(account: dict[str, Any], folder: str, uid: str) -> tuple[bool, str]:
    try:
        mail = imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15)
        mail.login(account["username"], account["password"])
        mail.select(folder or "INBOX", readonly=False)
        status, _ = mail.uid("store", uid, "+FLAGS", "(\\Seen)")
        mail.logout()
        if status == "OK":
            return True, "Marked as read on mail server"
        return False, f"IMAP store returned {status}"
    except Exception as exc:
        return False, str(exc)


def _move_folder_imap(account: dict[str, Any], src_folder: str, uid: str, target_folder: str) -> tuple[bool, str]:
    try:
        with imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), timeout=15) as mail:
            mail.login(account["username"], account["password"])
            # Re-check LIST on the connection that will execute the move.
            if src_folder.upper() != "INBOX" or target_folder not in _listed_folders(mail):
                return False, "Folder unavailable for this account. Open the message again to refresh folders."
            if mail.select("INBOX", readonly=False)[0] != "OK":
                return False, "Cannot open INBOX"
            status, matches = mail.uid("search", None, "UID", uid, "UNDELETED")
            if status != "OK" or matches != [uid.encode("ascii")]:
                return False, "Message is no longer in the Inbox. Tap Sync."
            destination = '"' + target_folder.replace("\\", "\\\\").replace('"', '\\"') + '"'
            if b"MOVE" in mail.capabilities:
                if mail.uid("move", uid, destination)[0] != "OK":
                    return False, "The server could not move this message."
            else:
                if mail.uid("copy", uid, destination)[0] != "OK":
                    return False, "The server could not copy this message."
                if mail.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")[0] != "OK":
                    return False, "Copied, but the original remains in the Inbox. Tap Sync."
                # A global EXPUNGE would also remove unrelated deleted mail.
                if b"UIDPLUS" in mail.capabilities:
                    mail.uid("expunge", uid)
            return True, f"Moved to {target_folder}"
    except Exception as exc:
        return False, str(exc)


async def mark_email_read(uid_key: str) -> dict[str, Any]:
    with get_db() as conn:
        em = conn.execute("SELECT * FROM email_cache WHERE uid_key = ?", (uid_key,)).fetchone()
        if not em or em["folder"].upper() != "INBOX":
            return {"ok": False, "message": "Email not found"}
        acc = conn.execute("SELECT * FROM email_accounts WHERE email = ?", (em["account_email"],)).fetchone()
        if not acc:
            return {"ok": False, "message": "Email account not found"}
        folder = em["folder"] or "INBOX"
        acc_dict = dict(acc)

    uid = uid_key.split("::", 1)[-1]
    ok, msg = await asyncio.to_thread(_mark_read_imap, acc_dict, folder, uid)
    if ok:
        with get_db() as conn:
            conn.execute("UPDATE email_cache SET is_read = 1 WHERE uid_key = ?", (uid_key,))
    return {"ok": ok, "message": msg}


async def move_email_to_folder(uid_key: str, target_folder: str) -> dict[str, Any]:
    target = target_folder
    if not target or target.strip().casefold() in {"inbox", "ryt"}:
        return {"ok": False, "message": "Choose an available destination."}
    with get_db() as conn:
        em = conn.execute("SELECT * FROM email_cache WHERE uid_key = ?", (uid_key,)).fetchone()
        if not em or em["folder"].upper() != "INBOX":
            return {"ok": False, "message": "Email not found"}
        acc = conn.execute("SELECT * FROM email_accounts WHERE email = ?", (em["account_email"],)).fetchone()
        if not acc:
            return {"ok": False, "message": "Email account not found"}
        src_folder = em["folder"] or "INBOX"
        acc_dict = dict(acc)

    uid = uid_key.split("::", 1)[-1]
    ok, msg = await asyncio.to_thread(_move_folder_imap, acc_dict, src_folder, uid, target)
    if ok:
        with get_db() as conn:
            conn.execute(
                "UPDATE email_cache SET folder = ?, is_read = 1, recommended_folder = NULL WHERE uid_key = ?",
                (target, uid_key),
            )
    return {"ok": ok, "message": msg, "folder": target}


def get_cached_emails(important_only: bool = False, limit: int = 40) -> dict[str, Any]:
    inbox = """
        FROM email_cache AS m
        JOIN email_accounts AS a ON a.email = m.account_email
        WHERE a.enabled = 1 AND m.folder = 'INBOX' COLLATE NOCASE
    """
    with get_db() as conn:
        rows = conn.execute(
            """SELECT m.uid_key, m.account_email, a.label AS account_label, m.sender, m.subject, m.date, m.snippet,
                      m.is_important, m.is_read, m.folder"""
            + inbox + " AND (? = 0 OR m.is_important = 1) ORDER BY COALESCE(julianday(m.date), julianday(m.fetched_at, 'utc')) DESC, m.uid_key DESC LIMIT ?",
            (int(important_only), limit),
        ).fetchall()
        counts = conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(m.is_important), 0) AS important " + inbox
        ).fetchone()
    emails = [dict(row) for row in rows]
    for message in emails:
        message["snippet"] = _preview_text(message["snippet"] or "")
        message["account_label"] = (message["account_label"] or "").strip() or "Mail"
    return {"emails": emails, "counts": dict(counts)}
