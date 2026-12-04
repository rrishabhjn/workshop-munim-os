# Workshop Munim OS — Whole-Repo Engineering Design & Architecture

> **Living Architecture Reference:** Read alongside [GEMINI.md](../GEMINI.md), [AGENTS.md](../AGENTS.md), and [CONTRIBUTING.md](../CONTRIBUTING.md) before proposing features, refactors, or infrastructure changes. This document captures both the principles enforced across the entire codebase today and our known engineering gaps to close over time.

---

## 1. Core Architectural Principles (The 7 Repo-Wide Pillars)

### Pillar 1 — Modular Monolith over One Canonical Data Spine
- **Single Runtime Container:** One multi-stage Docker build ([Dockerfile](../Dockerfile)) compiles the React/Vite PWA (`node:22-alpine` with deterministic `npm ci`) and bundles it into a Python 3.12 non-root (`appuser`) FastAPI server (`uvicorn` with `--timeout-graceful-shutdown 15`, serving `/api/*`, `/telegram/*`, `/cron/*`, and SPA routes).
- **Zero Idle Compute Cost:** Runs statelessly on Cloud Run (`asia-south1`, `min-instances = 0`) behind Firebase Hosting (`tfc-admin.web.app` rewrite in [firebase.json](../firebase.json)), with zero always-on VMs, Redis instances, or separate microservice fleets.
- **One Master Data Spine:** All operations share one PostgreSQL schema in Supabase (`customers`, `vendors`, `people`, `payment_accounts`, `projects`), partitioned cleanly at the application layer into **4 web portals** and **4 Telegram channels** (`Production`, `Munim Finance`, `Worker Attendance`, and stock-only `Opening Inventory`).

### Pillar 2 — Domain-Scoped Subpackage Facades (`_pkg()` Patch Seams)
- Large backend domains ([routers/domains/](../backend/app/routers/domains/__init__.py), [services/agent_core/](../backend/app/services/agent_core/__init__.py), [services/step_executors/](../backend/app/services/step_executors/__init__.py), [services/zoho/](../backend/app/services/zoho/__init__.py)) are split into focused domain submodules paired with an `__init__.py` facade that preserves public imports.
- Inside `routers/domains/`, `services/agent_core/`, and `services/zoho/`, submodules resolve cross-cutting dependencies dynamically via `_pkg() -> sys.modules[__package__]` so `unittest.mock.patch` targets stay stable across refactors without circular imports.
- Python module size is bounded by automated test contracts (`< 900` lines in `tests/`, `routers/`, `agent_core/`, `step_executors/`, `zoho/`; `< 950` lines repo-wide).

### Pillar 3 — Deterministic Core Around Probabilistic AI (`AgentCore`)
- **Two-Stage LLM Cost & Quality Control:** A lightweight Decisions-API classifier (`gemini-decision-1` in [decisions_triage.py](../backend/app/services/decisions_triage.py)) filters group chatter and grades OCR complexity; the main agent (`gemini-4-hydrogen`) runs with **explicit** `ThinkingConfig` (`low` routine turns, `medium` bills/self-healing, `high` handwritten slips) and Zod-strict Pydantic schemas validated in tests.
- **LLMs Propose; Deterministic Code Executes:** AI models never mutate Zoho Books or PostgreSQL financial tables directly. Multi-day/cross-channel state lives durably in Postgres (`agent_goals`: collected slots, missing slots, checkpointed steps; `stage_events` snapshots).
- **Risk-Tiered Autonomy:** Unambiguous Production moves auto-commit with 1-tap `[↩️ Undo]` (`stage_events` rollback); money entries, Zoho syncs, new entities, and ambiguous matches pause for confirmation or disambiguation. Validation/400 errors trigger guided 1-tap repair options or `[📥 Let Clerk Fix Later]`.

### Pillar 4 — Idempotent External Integrations & Reversible Financial Ledgers
- **Telegram Ingestion ([telegram.py](../backend/app/routers/telegram.py)):** Verifies `X-Telegram-Bot-Api-Secret-Token`, deduplicates `update_id` in `telegram_webhook_dedup`, buffers multi-message bursts in `telegram_inbox_buffer` with 2.5s Cloud Tasks debouncing, sniffs media types via magic bytes, and uses compare-and-swap on goal callbacks.
- **Zoho Books India Accounting ([services/zoho/](../backend/app/services/zoho/__init__.py)):** Targets `.in` regional endpoints (`zohoapis.in`, `accounts.zoho.in`) with a single-flight `asyncio.Lock` token cache + automatic `401` refresh ([zoho/client.py](../backend/app/services/zoho/client.py)). Stamps deterministic `goal_step_id` into `reference_number` and checks before retrying so timeouts never double-post. Uses Zoho `Project` Reporting Tags + `cf_project_code` instead of Zoho Professional Plans; unpaid supplier bills (*udhaar*) post `open` Accounts Payable and settle FIFO; automated customer invoices stay strictly `draft`. Every Zoho HTTP call flows through `_zoho_request()` for structured `zoho_api_call` Cloud Run telemetry and automatic `_LEDGER_ENDPOINT_CACHE` invalidation on writes; `match_existing_payee`, `match_existing_customer`, and `agent_tools.py` run Supabase-first contact matching (hitting Zoho `/contacts` only on `0` local matches), and non-cash journal mutations call `invalidate_zoho_ledger_cache()` directly rather than triggering `best_effort_sync_after_mutation`.
- **Reversible State Transitions:** Stock movements, Zoho syncs, site-labor COGS allocations (`labor_allocations`), and production stage transitions prefer explicit undo/void state (`is_undone`, `stage_events`, counter-postings) over destructive hard deletes.

### Pillar 5 — Defense-in-Depth Security & Strict Portal Isolation
- **Database Perimeter:** Every `public` table uses PostgreSQL Row Level Security (RLS); SQL views specify `WITH (security_invoker = true)`; no `SECURITY DEFINER` in `public`; policies check `TO authenticated` paired with `app_users` (never `auth.role()` or `user_metadata`).
- **Application RBAC, Upload Bounds & HTTP Perimeter:** [config.py](../backend/app/config.py) validates typed `BaseSettings` env config; Swagger `/docs` is disabled when `app_env == "production"` ([main.py](../backend/app/main.py)) with explicit CORS methods/headers (`expose_headers=["X-Request-ID"]`); media in private GCS buckets is served only via short-lived V4 signed URLs gated by portal access; upload endpoints stream-limit payloads (`5 MB` image/audio, `10 MB` PDF, max `4` photos per Attendance register scan, returning HTTP `413`/`400`); `/attendance` payloads strip all financial fields (`_sanitize_*`) and validate foreign keys atomically server-side before writes.

### Pillar 6 — Runtime Performance, Concurrency & Responsive UX
- **Backend Pooled Reads & Bounded Queries:**
  - [db.py](../backend/app/db.py) swaps PostgREST's httpx transport to pooled **HTTP/1.1** (`http2=False`, `max_connections=20`, `max_keepalive_connections=10`) to prevent sync HTTP/2 stream races under concurrency.
  - [parallel_reads.py](../backend/app/services/parallel_reads.py) fans out independent PostgREST reads over a 12-worker `wm-db` `ThreadPoolExecutor` with an inline re-entrancy guard and per-task `ContextVar` propagation (`contextvars.copy_context().run`), while still avoiding nested `run_parallel()` calls (load cached lookups beforehand).
  - Pure-sync FastAPI routes and `get_current_user` use plain `def` (never blocking Uvicorn's event loop under `async def`), while mixed `async def` routes offload heavy sync PostgREST / GCS / Sheets blocks via `asyncio.to_thread()`.
  - [logging_config.py](../backend/app/logging_config.py) and `request_observability_middleware` ([main.py](../backend/app/main.py)) emit Cloud Run-native JSON logs (`severity`, `request_id`, `logging.googleapis.com/trace`, `actor`, HTTP metrics), echo `X-Request-ID`, and catch unhandled `500`s with a correlation `ref`.
  - PostgREST silently caps queries at **1,000 rows** — growing tables (`worker_attendance`, `labor_allocations`) must push SQL range filters (`.gte`/`.lt`) via helpers such as `attendance_parser.month_date_bounds(month)`, and batch routes must preload existing rows in a single SELECT before looping writes.
- **Layered Auth, Domain & Zoho Quota Caching:**
  - Browser (`supabase-js` in [api.js](../frontend/src/lib/api.js)) stores 1h JWTs with silent auto-refresh in `localStorage`.
  - Backend ([auth.py](../backend/app/auth.py)) caches verified Bearer tokens (`_BEARER_CACHE_TTL_SEC = 3600.0`, bounded by `jwt_exp - now - 5.0`), never caching expired/401/403 tokens, and calls `clear_auth_cache()` on roster permission/active changes ([munim.py](../backend/app/routers/domains/munim.py)).
  - Short-TTL domain caches in [common.py](../backend/app/routers/domains/common.py) (`_ACTOR_FLAGS_CACHE` 30s, `get_cached_production_lookups` 300s) invalidate on roster writes and bypass cleanly when running against `FakeSupabase`.
  - Zoho Books quota & read caches ([zoho/client.py](../backend/app/services/zoho/client.py), [zoho/contacts.py](../backend/app/services/zoho/contacts.py), [zoho/bridge.py](../backend/app/services/zoho/bridge.py), [zoho/sync.py](../backend/app/services/zoho/sync.py)): `_COA_CACHE` (`3600s` / 1h), `_REPORTING_TAG_CACHE` (`1800s` / 30m, cleared on new option creation), `_CONTACT_SEARCH_CACHE` (`600s` / 10m for non-empty hits only), `_LEDGER_ENDPOINT_CACHE` (`120s` / 2m, bypassed via `force=1` on `/api/munim/ledger` and `/api/munim/sync-zoho`, with Passbook queries narrowed by `entry_type`), `ensure_fresh_owner_pulse` (`300s` / 5m, stamping `balance_synced_at` even on `0` balance diffs), and `sync_project_financial_caches` (`180s` / 3m cooldown via `_LAST_PNL_SYNC_MONO`).
- **Responsive Mobile-First React UI:**
  - Global root `ErrorBoundary` ([main.jsx](../frontend/src/main.jsx)), `TopProgressBar` (`z-[90]`), and `ToastHost` (`z-[80]`, `parseErrorMessage`, **zero browser `alert()` calls**).
  - Every async mutation disables its trigger with a spinner/busy label, refreshes only the active domain (`refreshActiveDomain`) with lazy cross-domain dirty tracking (`staleDomainsRef`), opts into concurrent refresh when embedded UI spans domains (`OrderDetailDrawer` stock pull -> `{ refreshInventory: true }`), uses synchronous `prodDataRef` + per-order rollback + `prodRefreshSeqRef` sequence guards against stale refreshes, preserves `touched` unsaved form state on background reloads (`AttendancePortal.jsx`), obeys React Rules of Hooks (hooks before early `return`s), and maintains `44px+` touch targets with `en-IN` currency formatting.

### Pillar 7 — Contract-Driven Testing on In-Memory Doubles
- Every feature is verified against deterministic in-memory Supabase/HTTP doubles ([conftest.py](../backend/tests/conftest.py)) so the full 141-test `pytest` suite across 19 modules runs offline in ~7s. An autouse `_isolate_offline_settings` fixture blanks live `.env` Zoho/Telegram/Supabase credentials and resets all module caches between tests so local runs never leak live API traffic.
- [deploy_prod.sh](../scripts/deploy_prod.sh) runs `pytest` before building or deploying to Cloud Run.

---

## 2. 4-Portal & Channel Boundary Matrix

| Portal / Surface | Primary Users | Backend Gate ([common.py](../backend/app/routers/domains/common.py)) | Strict Boundary |
| :--- | :--- | :--- | :--- |
| **`/production`** | Office / Shop Supervisors | `_require_prod_access` (`can_login_prod` or `can_login_munim`) | Order pipeline, items, materials, stock pull; hides `domain_scope == "munim"` clarifications and blocks Munim financial roster edits. |
| **`/inventory`** | Stock Coordinator & Owner | `_require_prod_access` + `_require_munim_access` on rates | Stock quantities/movements for Production team; purchase rates, opening values & rate entry gated to `can_login_munim`. |
| **`/munim`** | Owner & Accounts | `_require_munim_access` (`can_login_munim`) | Owner Pulse Zoho mirror, Ledger, Site Labor COGS (`labor_allocations`), Monthly Payroll/FnF, Month Locks, Master Directory, salaries & portal access flags. |
| **`/attendance`** | Attendance Clerk & Owner | `_require_attendance_access` (`can_login_attendance` or `can_login_munim`) | **Zero financials:** strips salaries, INR, rates, allocation UUIDs & phones; restricts `/api/media/signed-url` to `attendance_registers/*`; checks `people.track_attendance`. |
| **Telegram (4 Channels)** | Internal allowlist only | HMAC secret + `telegram_user_id` allowlist | Production, Munim Finance, Attendance Group, and Opening Inventory (`TELEGRAM_INVENTORY_CHAT_ID`, stock-only) (`AgentCore` + Attendance photo draft + Opening Inventory pipelines). Never messages external customers/vendors. |

---

## 3. Database, Schema & Domain Rules

- **Schema & Migrations (`supabase/migrations/`, currently `001`–`014`):**
  - Sequential `.sql` files only (`015_*.sql` next); never modify production tables solely via the Supabase UI.
  - Use `TEXT` + lookup tables rather than Postgres `ENUM`s; `NUMERIC(12,2)` for money (never floats); `metadata JSONB NOT NULL DEFAULT '{}'` on core entities.
  - Apply DDL over the Supabase **IPv4 pooler** (`aws-1-ap-south-1.pooler.supabase.com:5432`) since direct `db.*.supabase.co:5432` is IPv6-only on standard hosts.
- **Attendance & COGS Rules (`attendance_parser.py`, `attendance.py`, `site_labor.py`):**
  - Tabs: `Mark Today` (default) -> `Grid & Summary` -> `Upload Register`.
  - Strict 24h `HH:MM` format (no seconds), 9:00–18:00 shift (`480` min net, auto `60m` lunch when clock span `> 300m`, else `0m`; editable in Grid modal).
  - Supports `factory`, active customer `site_project_id`, custom location text, or `location_splits`.
  - Write validation rejects invalid/untracked `person_id` or invalid/inactive `site_project_id` on new rows with HTTP `400`, while permitting historical edits on existing rows for later-deactivated workers or later-completed (non-deleted) customer projects.
  - Month locks (`attendance_month_locks`) and COGS-attributed rows (`attributed_allocation_id`) enforce `409` immutability until unlocked/voided in Munim.

---

## 4. Known Architectural Gaps & Target Direction

Comparing our codebase against production industry standards for **FastAPI + React + Supabase + ERP/AI systems on Cloud Run**, these are the real engineering gaps to close deliberately over future milestones (avoid compounding them when adding new features):

| Gap | Current State in Repo | Target Engineering Direction |
| :--- | :--- | :--- |
| **1. Mixed Async/Sync Routes (Partially Closed)** | `get_current_user`, all 30 pure-sync routes (now `def`), cron jobs, Munim overview/ledger, and upload handlers no longer block the event loop; remaining ~20 lower-volume mixed `async def` mutation routes still execute brief pre-check Supabase calls inline before `await`. | Convert or `asyncio.to_thread()` remaining inline pre-check Supabase queries in mixed `async def` mutation routes when modifying them; AST contract test already forbids pure-sync `async def` routes. |
| **2. Plain JSX Without TypeScript or Deep Query Caching (Partially Closed)** | All 5 former monolith portals ([InventoryPortal.jsx](../frontend/src/components/InventoryPortal.jsx), [AttendancePortal.jsx](../frontend/src/components/AttendancePortal.jsx), [OrderDetailDrawer.jsx](../frontend/src/components/OrderDetailDrawer.jsx), [MunimPortal.jsx](../frontend/src/components/MunimPortal.jsx), [AgentCommandBar.jsx](../frontend/src/components/AgentCommandBar.jsx)) have been decomposed into focused domain subfolders (`components/inventory/`, `components/attendance/`, `components/production/`, `components/munim/`, `components/agent/`) under an automated `< 850`-line `.jsx` contract, paired with ESLint 9 (`npm run lint`) and Vitest + React Testing Library smoke tests (`npm test`). Plain JSX without TypeScript or TanStack Query remains. | Expand Vitest behavior coverage as new portal interactions are added, and evaluate incremental TypeScript / JSDoc typing or TanStack Query if client caching complexity grows. |
| **3. No CI Pipeline & Partial Python Static Analysis** | Frontend ESLint (`npm run lint`) and Vitest (`npm test`) now run locally, alongside `pytest` inside [deploy_prod.sh](../scripts/deploy_prod.sh); however, there is still no `.github/workflows` PR pipeline running `ruff`, `mypy`, `pytest`, and frontend checks automatically on commits/PRs. | Add a GitHub Actions PR workflow running `pytest -q`, `ruff check`, and frontend `npm run lint && npm test && npm run build`. |
| **4. Multi-Table Write Atomicity over PostgREST** | Multi-step mutations (e.g., inventory load/attribution updating stock quantities + movement rows) execute sequential HTTP PostgREST calls with application-level compensation rather than one SQL transaction. | Wrap new multi-table stock/financial mutations in atomic PostgreSQL RPC functions (`BEGIN ... COMMIT` via Supabase RPC) when adding high-concurrency workflows. |
| **5. Backend Files Near 900L/950L Ceilings & Scale-to-Zero Caches** | Flat modules [goal_intelligence.py](../backend/app/services/goal_intelligence.py) (`942L`), [goal_primitives.py](../backend/app/services/goal_primitives.py) (`938L`), and [action_tools.py](../backend/app/services/action_tools.py) (`920L`) sit near the `950L` cap; subpackage files [turn.py](../backend/app/services/agent_core/turn.py) (`895L`), [test_attendance_and_site_labor.py](../backend/tests/test_attendance_and_site_labor.py) (`893L`), [inventory.py](../backend/app/services/step_executors/inventory.py) (`892L`), [execution.py](../backend/app/services/agent_core/execution.py) (`892L`), and [test_bookkeeping_and_chat_hardening.py](../backend/tests/test_bookkeeping_and_chat_hardening.py) (`892L`) sit just under the `900L` strict cap. Additionally, Cloud Run `min-instances = 0` resets in-process Zoho TTL caches on cold starts. | Split large files before adding major features, and monitor Zoho cold-start API frequency via structured `zoho_api_call` logs before introducing external caching. |

---

## 5. Automated Enforcement Map

Every invariant currently backed by automated verification runs in `backend/tests/` and `frontend/src/test/`:

| Enforced Contract | Test Module |
| :--- | :--- |
| Active API route inventory, no pure-sync `async def` routes, deleted Wave-0/monolith exclusions, facade re-exports, `< 900L`/`< 950L` Python caps, `< 850L` React `.jsx` caps, doc presence & `24 KB` rule budgets, zero browser `alert()` calls | [test_refactor_contracts.py](../backend/tests/test_refactor_contracts.py) |
| Frontend ESLint 9 checks (`no-undef`, `react/jsx-no-undef`, `react-hooks/rules-of-hooks`) & Vitest + React Testing Library smoke renders across all 5 portals (`InventoryPortal`, `AttendancePortal`, `OrderDetailDrawer`, `MunimPortal`, `AgentCommandBar`) | [eslint.config.js](../frontend/eslint.config.js) & [portals.smoke.test.jsx](../frontend/src/test/portals.smoke.test.jsx) |
| Cloud Run JSON logging, `ContextVar` across `run_parallel`, `X-Request-ID` & `500` correlation handler, 5 MB/10 MB/4-file upload limits, `Dockerfile` non-root/`npm ci`/graceful shutdown, explicit CORS headers | [test_hardening_and_observability.py](../backend/tests/test_hardening_and_observability.py) |
| React Rules of Hooks ordering (no hooks after early `return`), HTTP/1.1 pooled PostgREST client, Gemini tool/OCR schemas, secret redaction on `/api/public-config`, Telegram/Zoho retries | [test_security_and_schemas.py](../backend/tests/test_security_and_schemas.py) |
| Migration `006` RLS, `security_invoker` views, no `SECURITY DEFINER` / `ENUM` / `auth.role()`, goal/Zoho primitives | [test_phase1_schema_and_primitives.py](../backend/tests/test_phase1_schema_and_primitives.py) |
| 1h Bearer token cache + roster revocation clear, nested `run_parallel` safety, `.gte`/`.lt` SQL month bounds, single-SELECT mark-today preload, Attendance FK validation, Zoho TTL caches (`3600s`/`1800s`/`600s`/`300s`/`180s`/`120s`), Supabase-first contact matching, Passbook `entry_type` narrowing, `force=1` bypass, and non-cash journal sync skip | [test_speed_and_caching.py](../backend/tests/test_speed_and_caching.py) |
| 4-portal RBAC isolation, Attendance zero-financials, Hindi names, site/split COGS attribution, month locks, `track_attendance`, strict `HH:MM` | [test_attendance_and_site_labor.py](../backend/tests/test_attendance_and_site_labor.py) |
| AgentCore turns, Hinglish disambiguation, risk-tiered Confirm/Undo, Telegram debounce, Zoho bills/journals, Inventory LIFO/WAC/FIFO | Dedicated domain suites across `backend/tests/test_*.py` |
