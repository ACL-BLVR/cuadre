# Cuadre

Multi-source **payment, bank statement, and invoice reconciliation platform** built with FastAPI, PostgreSQL 16, Redis/ARQ, OpenPyXL, and React + TypeScript.

![CI](https://github.com/ACL-BLVR/cuadre/actions/workflows/ci.yml/badge.svg)

![Cuadre Overview Dashboard](docs/overview.png)

---

## Problem
Remote SMBs and agencies reconcile revenue across disconnected systems: customer invoices in spreadsheets, card payouts net of processor fees (e.g., Stripe `2.9% + $0.30`), cross-currency wires (EUR/GBP -> USD), split installments, and batch deposits. Doing this by hand in Excel breaks down quickly when files contain European/US number formats, offset header rows, duplicate re-uploads, or missing references.

Cuadre replaces ad-hoc manual matching with an **auditable, deterministic reconciliation ledger** backed by PostgreSQL, background workers, and a live-formula Excel Close Pack.

---

## Architecture

```text
React + TypeScript (Vite / Tailwind / Recharts)
        │  HTTP-only JWT cookie (same-origin proxy)
        ▼
FastAPI API (RBAC, org_id-scoped queries, OpenAPI /docs)
   ├── PostgreSQL 16  ── NUMERIC(18,4) amounts, Alembic migrations, immutable audit log
   ├── Redis 7 + ARQ  ── async CSV/XLSX imports & multi-pass reconciliation runs
   ├── Frankfurter FX ── cached historical FX rates w/ weekend lookback
   ├── OpenPyXL       ── 5-tab .xlsx Close Pack with live SUMIFS/COUNTIFS + BarChart
   └── Gemini API     ── optional, feature-flagged PDF invoice extraction (human review required)
```

---

## Engineering Decisions & Trade-offs

| Decision | Why |
| --- | --- |
| `NUMERIC(18,4)` + Python `Decimal` + JSON string amounts | Eliminates binary floating-point rounding drift in Postgres, Python, and JavaScript (`0.1 + 0.2 != 0.3`). |
| SHA-256 `row_fingerprint` with `occurrence_index` | Re-uploading the exact same statement skips duplicates via `UNIQUE (org_id, row_fingerprint)`, while preserving two legitimate identical transactions occurring on the same day *inside the same file*. |
| Pure Python `domain/` layer (zero DB imports) | Reconciliation passes and messy-input normalizers run in isolation — instant unit testing and 26k+ rows/sec benchmarking without spinning up Postgres. |
| Indexed buckets & binary search (`bisect`) | Avoids `O(N × M)` cross-joins in Python across large statements. Batch subset-sum matching is strictly bounded (`max_batch_items=4`, `max_group_candidates=14`). |
| Frankfurter FX cache + 4-day lookback | Settlement dates often fall on weekends or holidays; looking back up to 4 calendar days avoids dropped FX matches while persisting the exact `fx_rate_used` on the match record. |
| ARQ async workers over synchronous HTTP | Large spreadsheet uploads and reconciliation runs return `202 Accepted` immediately; the UI polls live batch/run status without blocking FastAPI workers. |
| Optional AI PDF extraction | Core reconciliation is 100% deterministic and works with `GEMINI_API_KEY` unset. When enabled, extracted invoices land in a review screen before touching the ledger. |

---

## Measured Benchmark (Pure Python Domain Engine)

Run inside Docker (Python 3.12 + C++ `rapidfuzz`) via `python -m scripts.benchmark_50k --pairs 25000`:

```text
Rows processed : 49,228 (25,000 left + 24,228 right)
Matches found  : 23,462
By pass        : {'EXACT': 15575, 'NET_OF_FEE': 4505, 'FX_CONVERTED': 1976, 'FUZZY': 1406}
Unmatched left : 1,538
Unmatched right: 766
Duration       : 1,231.68 ms (39,968 rows/sec)
```

---

## Local Setup (Docker Compose)

> Requires Docker Desktop running.

```powershell
Copy-Item .env.example .env
.\scripts\dev.ps1 up
.\scripts\dev.ps1 init-migration   # first time only (creates Alembic initial migration)
.\scripts\dev.ps1 migrate
.\scripts\dev.ps1 seed
```

Open:
- **App:** `http://localhost:5173` *(click **Explore Demo Workspace**)*
- **API Docs (Swagger):** `http://localhost:8000/docs`
- **Health / Readiness:** `http://localhost:8000/health` and `http://localhost:8000/ready`

### Running Tests & Lint
```powershell
.\scripts\dev.ps1 test
.\scripts\dev.ps1 lint
```

### Deploying for $0 (Neon + Render + Vercel)
See **[DEPLOY.md](DEPLOY.md)** for the full step-by-step cloud blueprint (`render.yaml`, `frontend/vercel.json`, automatic Neon Postgres URL normalization, and `INLINE_WORKER_FALLBACK=true` for free single-container hosting).

---

## What's Inside the Close Pack (`.xlsx`)
1. **Executive Summary** — KPIs and pass breakdown powered by **live `COUNTA`, `COUNTIF`, `SUMIFS`, and `IFERROR` formulas** referencing `Raw Ledger` and `Matched Ledger`, plus a native embedded Excel BarChart.
2. **Matched Ledger** — Pass type, confidence score (conditional formatting), variance, FX rate used, and plain-English explanation.
3. **Open Exceptions** — Unmatched invoices and orphan deposits with live Excel aging formula (`=DATE(...)-txn_date`) and 7/14-day highlights.
4. **Raw Ledger** — Complete normalized entries.
5. **Audit Log** — Immutable UTC trail of system and analyst actions.
