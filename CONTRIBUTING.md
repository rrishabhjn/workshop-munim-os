# Contributing to Workshop Munim OS

Read [docs/ENGINEERING_DESIGN.md](docs/ENGINEERING_DESIGN.md), [GEMINI.md](GEMINI.md), and [AGENTS.md](AGENTS.md) before designing a feature or opening a pull request.

---

## 1. Local Development Setup

```bash
# 1. Environment variables (fill in Supabase, Gemini, Telegram, optional Zoho)
cp .env.example .env

# 2. Backend (Python 3.12+)
python -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
cd backend && .venv/bin/pytest -q
uvicorn app.main:app --app-dir backend --reload --port 8000

# 3. Frontend (Node 22+, in a separate terminal)
cd frontend
npm install
npm run dev          # http://localhost:5173 (proxies /api to :8000 or uses local backend)
npm run lint         # ESLint 9 checks (no-undef, react/jsx-no-undef, rules-of-hooks)
npm test             # Vitest + React Testing Library portal smoke suite
npm run build        # production verification build
```

---

## 2. Where New Code Goes (Feature Placement Map)

| Change Type | Primary Files / Folder | Required Steps & Contracts |
| :--- | :--- | :--- |
| **Database schema** | `supabase/migrations/015_*.sql` (sequential) | Enable RLS on new `public` tables, set `WITH (security_invoker = true)` on views, use `TEXT` + lookup tables (never `ENUM`), `NUMERIC(12,2)` for INR. Apply DDL via Supabase IPv4 pooler (`aws-1-ap-south-1.pooler.supabase.com:5432`). |
| **Business logic & Zoho sync** | `backend/app/services/step_executors/<domain>.py` & `backend/app/services/zoho/` | Keep logic out of routers. Re-export public/`mock.patch` symbols in `__init__.py` facades; resolve sibling modules via `_pkg()` where used. Stamp `goal_step_id` in Zoho `reference_number`. |
| **HTTP endpoints** | `backend/app/routers/domains/<domain>.py` | Gate with `_require_*_access` from `common.py`; validate payloads with Pydantic and server-side FK checks; re-export in `domains/__init__.py` and register routes in `backend/tests/test_refactor_contracts.py`. |
| **AI agent tools & prompts** | `backend/app/services/agent_tools.py` & `backend/app/services/agent_core/` | Pass explicit `ThinkingConfig`; keep `test_gemini_response_schemas_accepted_by_google_genai` green; obey Risk-Tiered Autonomy (`[Undo]` for Production, confirmation for money/entities). |
| **Frontend UI** | `frontend/src/components/<domain>/` & `frontend/src/lib/` | Keep portal orchestrators (`InventoryPortal`, `AttendancePortal`, `OrderDetailDrawer`, `MunimPortal`, `AgentCommandBar`) thin and extract views/modals into domain subfolders (`inventory/`, `attendance/`, `production/`, `munim/`, `agent/`). Keep every `.jsx` file `< 850` lines with default function exports (`export default function ...`). Use `apiFetch`, `ToastHost` (`toast` + `parseErrorMessage`, never `alert()`), and `44px+` mobile targets with `en-IN` INR formatting. |
| **Tests** | `backend/tests/test_<area>.py` & `frontend/src/test/` | Keep Python test files `< 900` lines and check `test_refactor_contracts.py` + `test_security_and_schemas.py`; keep frontend Vitest smoke tests green (`npm test`). |

---

## 3. Coding & Architecture Standards

### Backend
- **Respect subpackage limits:** Keep Python modules in `backend/tests/`, `backend/app/routers/`, `agent_core/`, `step_executors/`, and `zoho/` strictly **`< 900` lines** (`< 950` lines repo-wide).
- **Avoid blocking Uvicorn's event loop on new endpoints:** For synchronous Supabase (`supabase-py`) routes, define plain `def` endpoints (FastAPI runs them in a worker threadpool) or offload sync I/O with `asyncio.to_thread(...)`. Do not nest `run_parallel()` calls inside another `run_parallel()` task.
- **No full-table scans on growing tables:** PostgREST silently caps results at 1,000 rows. Push `.gte` / `.lt` / `.limit` filters directly into SQL queries (e.g., `attendance_parser.month_date_bounds`). Preload existing rows in one query before batch upserts.
- **Cache invalidation & Zoho API hygiene:** Call `invalidate_actor_flags_cache()` and `clear_auth_cache()` whenever roster access flags, emails, or `is_active` change. Keep all Zoho HTTP calls flowing through `_zoho_request()` (for `zoho_api_call` telemetry and automatic ledger cache invalidation), match contacts in Supabase first (only querying Zoho `/contacts` on `0` local matches; never create Zoho contacts casually), and call `zoho.invalidate_zoho_ledger_cache()`—never `best_effort_sync_after_mutation(sb)`—after non-cash journal mutations. Register every new module-level cache in `_clear_test_caches()` inside `backend/tests/conftest.py` (whose autouse `_isolate_offline_settings` fixture blanks live `.env` credentials so pytest never leaks live traffic).

### Frontend
- **Modularity & file limits:** Keep every `.jsx` file strictly **`< 850` lines** (enforced by `test_refactor_contracts.py`). Place portal tabs, modals, and helpers in domain subfolders (`components/inventory/`, `attendance/`, `production/`, `munim/`, `agent/`) and declare every component as `export default function ComponentName(...)`.
- **Hooks & responsiveness:** Declare all React hooks (`useState`, `useEffect`, `useRef`, `useMemo`, `useCallback`) before any conditional `return`. Disable async action buttons with a loading spinner/`Saving...` label while requests are in flight.
- **Targeted refreshes & safe optimistic UI:** Use `refreshActiveDomain(...)` plus `staleDomainsRef` (pass `{ refreshInventory: true }` when pulling stock from embedded Production drawers). Snapshot optimistic rollback state synchronously via refs (never inside React 18 batched state updaters) and guard against stale overview GET races with sequence numbers.
- **Preserve unsaved drafts:** Background refreshes on active entry screens (like Attendance `Mark Today`) must keep user-`touched` rows intact.

### Portal Isolation & Financials
- Never expose `SUPABASE_SECRET_KEY`, `monthly_salary_inr`, rates, INR totals, or `attributed_allocation_id` UUIDs on `/attendance` routes.
- Customer invoices created automatically in Zoho Books must stay **`draft`**; supplier bills (*udhaar*) post as `open` AP and clear FIFO on payment.

---

## 4. Verification & Production Deployment

```bash
# Run full backend + architectural contract test suite
cd backend && .venv/bin/pytest -q

# Verify frontend lint, smoke tests, and production bundle
cd frontend && npm run lint && npm test && npm run build

# Deploy to Cloud Run (runs pytest -> Cloud Build -> Cloud Run, keeping min-instances = 0)
./scripts/deploy_prod.sh
```

After deploying, smoke-test live routes via `https://tfc-admin.web.app` (and confirm the `X-Request-ID` response header + Cloud Run `autoscaling.knative.dev/minScale` remains unset/`0`):
- `/health` -> `200` (`{"status":"ok","env":"production"}`)
- `/production` -> `200`
- `/inventory` -> `200`
- `/munim` -> `200`
- `/attendance` -> `200`
- `/api/me` (unauthenticated) -> `401`

**Hygiene:** Keep `AGENTS.md` and `GEMINI.md` strictly `< 24,000` bytes each, never commit `.env` or secrets, and always commit and push to GitHub whenever deploying to Cloud Run (otherwise wait until explicitly requested).
