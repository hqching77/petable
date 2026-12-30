# petable

A tablet-first personal dashboard (PWA + FastAPI backend) displaying:
1. **Important Email** (IMAP + LLM ad filtering)
2. **网络学堂 Notifications & Homework** (via `xt-cli`, with custom add & dismiss)
3. **Today's Courses** (via `xt-cli calendar list`)
4. **Todo List & Calendar**
5. **AI Status** (Antigravity CLI + Codex in VSCode)
6. **Voice Add** (Web Speech API + LLM parsing into Todo / Calendar / Homework)

## Quick Start

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit .env to add GEMINI_API_KEY or OPENAI_API_KEY (optional; rule-based fallback works without keys)
uvicorn main:app --host 0.0.0.0 --port 8000
```

### 2. Frontend (PWA)
```powershell
cd frontend
npm install
npm run build
```
Once `frontend/dist` is built, FastAPI automatically serves the full tablet web app at `http://<PC-LAN-IP>:8000`.
For development with hot-reload, run `npm run dev` and open `http://<PC-LAN-IP>:5173`.

### 3. Hosting on a Spare Computer (Optional)
If you run `petable` on your spare computer, run this lightweight reporter on your **main PC** so the dashboard shows live Antigravity CLI & VSCode Codex status:
```powershell
python scripts/report_ai_status.py --server http://<SPARE-PC-IP>:8000 --interval 15
```

> **Tip for Voice on Tablet**: Mobile/tablet browsers require HTTPS for microphone access over LAN. Use Tailscale HTTPS, Cloudflare Tunnel, or a local `mkcert` certificate if you want mic access on your tablet (manual text input in the Voice modal works over HTTP too).
