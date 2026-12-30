# Petable contributor guide

Petable is a tablet dashboard. FastAPI serves the React build and stores local data in SQLite. The spare PC can host the dashboard while the main PC reports Codex and Antigravity session activity. Session activity and email API connectivity are independent.

## Local workflow

- Install `backend/requirements.txt` in a Python virtual environment. Copy `backend/.env.example` to `backend/.env` only on first setup. Preserve existing settings.
- From `backend`, run `uvicorn main:app --host 127.0.0.1 --port 8000`. Check the server title in `/openapi.json` before testing an existing listener. Use a free port if occupied. The Windows restart script stops the process on port 8000.
- From `frontend`, install dependencies with `npm ci` and run `npm run build`. Edit `src` and regenerate the tracked `dist` assets. The Vite dev proxy targets port 8000.
- From `backend`, run `python -m unittest discover -s tests`. Run `python check_ai.py` for live checks with synthetic data. It checks each provider separately using the environment of the machine where it runs.

## Email

- `backend/services/email_service.py` reads the latest 15 INBOX messages per enabled account on Sync. It checks all inbox UIDs to reconcile removals. Preserve cached rows on IMAP errors. Keep migrations in `backend/db.py` compatible with existing databases.
- The Email card opens on Inbox. Both tabs and counts include read and unread mail still in enabled accounts’ inboxes. The list displays up to 40 entries with the receiving address, sender and a clean excerpt. Membership refreshes every minute. Sync fetches message bodies and repairs old previews.
- `backend/services/llm.py` tries Gemini, then OpenAI, then local rules. Configured providers receive the sender, subject, up to 500 characters of the snippet and eligible folder names. Treat these as untrusted data. Keep credentials, real mail, database files and logs out of commits and tests.
- Suggest an exact folder from the same account only when there is a clear match. Leave ambiguous messages without a suggestion. A move requires a user action. Use fake IMAP accounts and a temporary database in tests.
- Verify both tabs, provider failures, stale folder names and failed moves. Check `frontend/src/api.js` and `backend/main.py` together when changing request or response fields.
