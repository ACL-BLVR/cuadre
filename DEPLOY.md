# Deploying Cuadre for $0 (Neon + Render + Vercel)

This guide puts the entire **Cuadre** stack online for **$0/month** with persistent PostgreSQL (unlike Render free SQLite, your data never resets on redeploy), automatic migrations, a seeded demo workspace, and same-origin HTTP-only cookies.

> **Why `INLINE_WORKER_FALLBACK=true`?**
> Render's free tier includes web services but not background worker processes. Locally (Docker Compose) and on paid hosts, Cuadre runs **Redis + ARQ**. On Render's free tier, `INLINE_WORKER_FALLBACK=true` dispatches the exact same import/reconciliation coroutines via FastAPI `BackgroundTasks` so nothing stays stuck in `PENDING`. `/ready` honestly reports `"redis": "inline-mode"`.

---

## Step 1 — PostgreSQL 16 on Neon (Free, ~2 min)
1. Sign in at [neon.tech](https://neon.tech) and create a project named `cuadre`.
2. Copy the **Connection String** (looks like `postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`).
   - Do **not** edit the scheme manually — `app/core/config.py` automatically normalizes `postgresql://` → `postgresql+asyncpg://` (mapping `sslmode` → `ssl` and stripping `channel_binding`) and `postgresql+psycopg://` for Alembic.

---

## Step 2 — Backend API on Render (Free, ~3 min)
1. Sign in at [render.com](https://render.com) → **New → Blueprint** → connect `ACL-BLVR/cuadre`.
2. Render detects `render.yaml` and creates `cuadre-api`.
3. Fill the prompted secret/env vars:
   - `DATABASE_URL`: paste your Neon connection string.
   - `ALLOWED_ORIGINS`: paste your future Vercel URL (e.g. `https://cuadre.vercel.app`) — you can update it right after Step 3.
   - `GEMINI_API_KEY`: leave blank unless you want to enable optional PDF extraction.
4. Click **Apply**. On boot, `start.sh` runs `alembic upgrade head`, seeds `northstar-demo`, and starts Uvicorn on `$PORT`.
5. Confirm `https://<your-render-service>.onrender.com/ready` returns:
   ```json
   {"status": "ok", "checks": {"postgres": "ok", "redis": "inline-mode"}}
   ```

---

## Step 3 — Frontend on Vercel (Free, ~2 min)
1. Check `frontend/vercel.json` and replace `https://cuadre-api.onrender.com` with your actual Render URL if Render assigned a suffix (e.g. `cuadre-api-xxxx.onrender.com`), then commit & push.
2. Sign in at [vercel.com](https://vercel.com) → **Add New Project** → import `ACL-BLVR/cuadre`:
   - **Root Directory:** `frontend`
   - **Framework Preset:** `Vite`
   - **Env Var:** `VITE_API_BASE_URL=/api/v1` (keeps cookies same-origin through Vercel's rewrite!)
3. Click **Deploy**.
4. Copy your live Vercel URL (e.g. `https://cuadre.vercel.app`) and paste it into:
   - Render `cuadre-api` → Environment → `ALLOWED_ORIGINS` (save & redeploy if prompted).
   - Your portfolio `C:\Users\aarci\Downloads\portfolio\index.html` replacing `YOUR_LIVE_DEMO_URL`.

---

## Step 4 — Publish Your Redesigned Portfolio (Free, ~1 min)
Drop `C:\Users\aarci\Downloads\portfolio\` (`index.html` + `cuadre-overview.png`) onto **Vercel**, **Cloudflare Pages**, or a GitHub repo with **GitHub Pages** enabled!

---

## Scaling Later (Paid / Railway / Fly.io)
To run dedicated horizontal **ARQ + Redis** workers in production:
1. Add a managed Redis instance (e.g., Upstash `rediss://...`).
2. Set `INLINE_WORKER_FALLBACK=false` and `REDIS_URL=rediss://...` on the API service.
3. Deploy a second service from `backend/Dockerfile` with command `arq app.workers.worker.WorkerSettings`.
