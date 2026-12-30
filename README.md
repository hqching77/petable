# petable

A tablet-first, single-page personal dashboard (PWA + FastAPI backend) displaying:
1. **AI Sessions** — dedicated multi-session monitor for **Antigravity CLI** & **Codex (VSCode/CLI)** on your Main PC, showing whether each session is **Replying**, **Needs Input**, or **Done**
2. **网络学堂 Notifications & Homework** (via `xt-cli`, with custom add & dismiss)
3. **Important Email** (IMAP + LLM ad filtering)
4. **Todo List** (ascending order, touch drag-and-drop reorder, dynamic numbering)
5. **Today's Courses** (via `xt-cli calendar list`)
6. **Calendar & Voice Add** (Web Speech API + LLM parsing into Todo / Calendar / Homework)

## Quick Start

### 1. Backend
```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit .env to add GEMINI_API_KEY or OPENAI_API_KEY (optional; rule-based fallback works without keys)
# Set AI_STATUS_MODE=remote on a spare PC so it only displays sessions from your Main PC
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 2. Frontend (PWA)
```powershell
cd frontend
npm install
npm run build
```
Once `frontend/dist` is built, FastAPI automatically serves the full tablet web app at `http://<PC-LAN-IP>:8000`.

### 3. Main PC AI Sessions Reporter (when hosted on a Spare PC)
Run this standalone stdlib-only script on your **Main PC** (PowerShell) to stream live multi-session Antigravity CLI & Codex status (including replying vs. done):
```powershell
curl.exe -s http://<SPARE-PC-IP>:8000/api/ai-status/reporter.py -o report_ai_status.py
python report_ai_status.py --server http://<SPARE-PC-IP>:8000 --interval 10
```

### 4. Auto-Fetch Updates from GitHub (Spare PC)
Once connected to a GitHub remote (`origin`), register the automatic updater on the spare PC so any `git push` from your Main PC automatically pulls, rebuilds, and restarts `petable` every 5 minutes:
```powershell
.\scripts\register_auto_update.ps1 -IntervalMinutes 5
```
To fetch **immediately right after `git push`** from your Main PC (without touching the spare PC):
```powershell
git push origin main; curl.exe -s --noproxy "*" -X POST http://<SPARE-PC-IP>:8000/api/system/update
```
You can also tap **Pull & Update Now** inside the Settings modal. Logs are saved to `scripts/auto_update.log`.

> **Tip for Voice on Tablet**: Mobile/tablet browsers require HTTPS for microphone access over LAN. Use Tailscale HTTPS, Cloudflare Tunnel, or a local `mkcert` certificate if you want mic access on your tablet (manual text input in the Voice modal works over HTTP too).
