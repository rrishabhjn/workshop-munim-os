# Workshop Munim OS

**An AI back-office for a real Indian furniture workshop: staff send Hinglish voice notes on Telegram, and the books, production board, stock ledger, and worker attendance update themselves.**

> Built solo, and maintained remotely from the US, for a ~25-person custom furniture & turnkey interiors workshop in Rajasthan, India.

---

## The Problem

The workshop builds everything from ₹15,000 single pieces to ₹23,00,000 full-home interiors across 3+ cities. Before this system, all of it ran on **WhatsApp chats, paper *kacchi parchis* (handwritten slips), and a 27-tab spreadsheet**:

- 💸 **Money leaked from view.** Cash entries with no account, the same customer under three spellings, and `=SUM()` ranges that silently stopped one row short.
- 🤷 **Nobody knew who had the ball.** Is the kitchen still in the shop, waiting on hinges, or at the site? Answering meant phone calls.
- 📒 **Bookkeeping was a second job.** Every bill, advance, and supervisor cash float had to be retyped by a clerk.

## The Solution

One canonical database and one AI agent that the office team just *talks to*, in the same Hinglish they already use on WhatsApp.

- 🎙️ **Voice → structured books.** *"Sharma ji ka 50 hazaar advance aaya, bank mein"* becomes a confirmed customer receipt in Zoho Books, tagged to the right order, in one tap.
- 🧭 **Live "Who's Doing What" board.** Every order and every item has a single owner and a `Days in Stage` aging badge. Shop-floor karigars never log in; they get price-free job-card images on WhatsApp.
- 🛡️ **AI that knows when to ask.** Reversible production moves auto-commit with an `↩️ Undo` button. Anything touching money, new customers, or ambiguous matches always stops for a `✅ Confirm`.
- 📦 **Stock that costs itself.** Supplier bills (even photos of handwritten ones) load inventory at moving weighted-average cost, and credit (*udhaar*) clears FIFO when the supplier is paid.

### See it in action

<!-- Concept mockups: illustrative renders, not production screenshots. Replace with real (blurred) screenshots when available. -->
| Telegram agent | Who's Doing What | Karigar Job Card |
| :---: | :---: | :---: |
| ![Concept mockup: Telegram agent with Confirm and Undo](docs/assets/mockup-telegram-agent.jpg) | ![Concept mockup: Who's Doing What board](docs/assets/mockup-whos-doing-what.jpg) | ![Concept mockup: price-free Karigar job card](docs/assets/mockup-job-card.jpg) |

<sub>*Concept mockups for illustration; names and amounts are fictional.*</sub>

A typical exchange in the **Munim Finance** Telegram group (fictional data):

```text
👤 Owner:   🎤 [voice note, 0:07]

🤖 Munim:   🎙️ Heard: "Sharma ji ka 50 hazaar advance aaya bank mein,
                       aur kitchen pack ho gaya"

🤖 Munim:   ✅ Done: Sharma Residence · Kitchen → Packed / Ready
            [↩️ Undo]

🤖 Munim:   💰 Customer Receipt: please confirm
            Order:    PRJ-0142 · Sharma Residence (Jaipur)
            Amount:   ₹50,000
            Account:  Axis Bank
            Payment:  Advance Pending → Advance In
            [✅ Confirm]  [✏️ Edit]  [❌ Cancel]

👤 Owner:   (taps ✅ Confirm)

🤖 Munim:   📒 Posted to Zoho Books · ref MUNIM-7f3a…  Balance due: ₹1,15,000
```

One voice note produced two actions. The **reversible** stage move committed instantly with an Undo. The **money** write waited for an explicit confirmation.

---

## Engineering Highlights

The hard parts were never CRUD. They were making an LLM agent safe to point at a real company's books.

| Problem | Approach |
| :--- | :--- |
| **LLM + money = risk** | **Risk-tiered autonomy.** Reversible production moves auto-commit with `stage_events` snapshots for 1-tap Undo. Money writes, new entities, and ambiguous matches always pause for confirmation or disambiguation. Customer invoices are only ever created as `draft`. |
| **Retries must never double-post** | Every Zoho write stamps a deterministic `goal_step_id` into `reference_number` and queries for it before any retry. `429/5xx` errors retry via Cloud Tasks backoff; only `400` validation errors wake the LLM to propose a 1-tap fix or `📥 Let Clerk Fix Later`. |
| **Telegram bursts & 4G double-taps** | Secret-token verification, `update_id` dedup, a 2.5s Cloud Tasks debounce per `(chat, user)` with a Postgres advisory lock, and atomic compare-and-swap on every `Confirm` / `Undo` callback. |
| **Multi-day, cross-channel conversations** | Canonical goal state lives in Postgres (`agent_goals`: collected slots, missing slots, checkpointed steps), not in the model context. Goals never silently expire, and unfinished ones park in a `Needs Info` drawer. |
| **LLM cost on a small-business budget** | Two-stage routing. A cheap Decisions-API model filters group chatter and classifies photos/OCR difficulty; the main agent runs with an **explicit** thinking level (`low` for routine turns, `medium` for printed bills, `high` only for handwritten slips). |
| **Data security & portal isolation** | Row Level Security on every table, `security_invoker` views, no `SECURITY DEFINER` in `public`, allowlist-backed `TO authenticated` policies, 4-portal RBAC isolation (stripping all financials from `/attendance`), HMAC-verified Telegram `initData`, and private GCS media served only via short-lived signed URLs. |
| **Inventory without an ERP** | Hybrid design: physical stock and weighted-average cost live in Supabase, money and COGS journals post to Zoho Books Standard, and project P&L comes from Zoho Reporting Tags instead of a pricier plan tier. |
| **Zoho Books API quota budget** | Supabase-first contact matching (zero Zoho `/contacts` calls on local hits), layered in-process TTL caches (Chart of Accounts, Reporting Tags, ledger endpoints, Owner Pulse 5m stale guard + 3m P&L cooldown), narrowed ledger reads, and non-cash journal sync skips with structured `zoho_api_call` telemetry. |

**Testing:** 141 pytest cases across 19 suites cover schema/RLS invariants, AgentCore turns, the Zoho bridge & quota caches, the inventory ledger, attendance & site labor COGS, runtime hardening contracts, and Telegram concurrency, paired with frontend ESLint 9 checks and Vitest portal smoke tests. A golden-turn eval script (`scripts/eval_golden_turns.py`) regression-checks real Hinglish inputs.

---

## System Architecture

```mermaid
flowchart TD
    subgraph Channels["Operator Channels (4 Telegram Groups + In-App Command Bar)"]
        TG_PROD["Telegram: Production<br/>(voice, photos, stage moves)"]
        TG_MUNIM["Telegram: Munim Finance<br/>(bills, receipts, expenses, floats)"]
        TG_ATT["Telegram: Worker Attendance<br/>(check-in / out photos)"]
        TG_INV["Telegram: Opening Inventory<br/>(stock-only gate-ins)"]
        WEB["Web / Telegram Mini App<br/>/production · /inventory · /munim · /attendance<br/>+ Voice/Text Command Bar"]
    end

    subgraph CloudRun["Google Cloud Run (asia-south1) · FastAPI + React PWA"]
        GATE["Webhook Auth + update_id Dedup<br/>2.5s Cloud Tasks Debounce"]
        TRIAGE["Front-Door Triage<br/>(Decisions API)"]
        AGENT["Omnichannel AgentCore<br/>(Interactions API + explicit thinking)"]
        REST["Domain REST APIs<br/>(Google Sign-In JWT / Telegram HMAC + 4-Portal RBAC)"]
    end

    subgraph Data["Storage & Accounting"]
        SB[("Supabase PostgreSQL (ap-south-1)<br/>Master spine · orders · stock · attendance · agent_goals<br/>RLS + security_invoker views")]
        ZOHO["Zoho Books India<br/>Internal management ledger (GST-off)<br/>Reporting Tags per order"]
        GCS[("Private GCS (asia-south1)<br/>WebP photos & bills · V4 signed URLs")]
    end

    SCHED["Cloud Scheduler<br/>08:30 brief · 02:00 sync + backup"]

    TG_PROD --> GATE
    TG_MUNIM --> GATE
    TG_ATT --> GATE
    TG_INV --> GATE
    GATE --> TRIAGE --> AGENT
    WEB --> REST
    WEB --> AGENT
    REST --> SB
    AGENT --> SB
    AGENT -->|"1-tap Confirm · idempotent"| ZOHO
    AGENT --> GCS
    ZOHO -->|"balances & receipts sync"| SB
    SCHED --> CloudRun
```

---

## Domains

All four portals share one Postgres master spine (`customers`, `vendors`, `people`, `payment_accounts`, `projects`). Leads stay in Supabase; a Zoho `Project` Reporting Tag option (and existing/resolved Zoho contact) is linked automatically only when a deal converts.

### 🏭 Production (`/production`)
- **Project pipeline:** `Lead → Design → Estimating → Quoted / Awaiting Advance → Site Sizing / BOQ → Execution → Completed` (+ `On Hold` / `Lost`).
- **Parallel tracks:** Material (`Check Stock → Ordered → All In Shop`) and Payment (auto-synced from Zoho receipts).
- **Item cards:** `In Shop → Packed / Ready → At Site → QC Done`, remembering both the shop and the site mistri.
- **Screens:** *Who's Doing What* (my queue, office queues, mistri floor & site load) and *All Orders* (expandable board, roster drawer, WhatsApp Job Card PNG export).

### 📦 Inventory (`/inventory`)
- Workshop stock, a *To Buy & Gate-In* list, and an immutable stock ledger (`can_login_prod` or `can_login_munim`, with purchase rates & opening values gated strictly to `can_login_munim`).
- Supplier bill photo / web modal / Opening Inventory group (`TELEGRAM_INVENTORY_CHAT_ID`) → line items → stock load at moving weighted-average cost, with paid-now, credit (*udhaar*), manual opening load, or rate-pending settlement.
- 3-layer semantic matching of incoming receipts to open purchase lines; asset/COGS journals and per-order material cost in Zoho.

### 📒 Munim & HR (`/munim`)
- **Bookkeeping:** expenses, fund transfers between active accounts, customer receipts, vendor advances, and *udhaar* supplier bills, each pushed to Zoho after a 1-tap confirmation; Passbook (`Ledger`) and `Sync Zoho` with TTL caching (`force=1` refresh).
- **Owner Pulse:** a read-only mobile mirror of cash, banks, wallets, debtors, vendor dues, and project P&L (`Axis Bank`, `RGB`, `CCRGB`, `Cash Galla`, `Rohit Wallet`, `Kamlesh Wallet`).
- **Site Labor COGS & Monthly Payroll/FnF:** links worker attendance days (`labor_allocations`) to customer projects, enforces `attendance_month_locks`, and drives month-tagged advances, proxy bank aliases, and discretionary Monthly FnF settlements.
- **Master directory:** customers, vendors, people (`track_attendance`), payment accounts, aliases, and a searchable historical archive.

### 👷 Worker Attendance (`/attendance`)
- **Zero-financials clerk portal (`can_login_attendance` or `can_login_munim`):** strictly isolates the attendance clerk from `/production`, `/inventory`, `/munim`, salaries, rates, INR totals, allocation UUIDs, and customer phones.
- **Workflows:** `Mark Today` (default mobile attendance sheet with unsaved `touched` draft preservation), `Grid & Summary` (strict 24h `HH:MM`, 9:00–18:00 shift, auto 60m lunch >5h, Hindi + English worker names, `Factory` / Customer Site / Custom / multi-site split locations), and `Upload Register` (Gemini multimodal OCR register transcription + Telegram photo check-ins).

> Architecture principles & contracts: [`docs/ENGINEERING_DESIGN.md`](docs/ENGINEERING_DESIGN.md) · Product blueprint: [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) · Inventory spec: [`docs/INVENTORY_MODULE.md`](docs/INVENTORY_MODULE.md)

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend & agent** | Python 3.12, FastAPI, Pydantic v2, `google-genai` (Decisions API triage + Interactions API agent + Batch API for archive OCR) |
| **Frontend** | React 18, Vite 6, Tailwind CSS 3: mobile-first PWA and Telegram Mini App, 44px+ touch targets, Hinglish/English labels, `en-IN` ₹ formatting |
| **Database & auth** | Supabase PostgreSQL (Mumbai), Google Sign-In, Telegram WebApp `initData` HMAC |
| **Accounting** | Zoho Books India API v3 (`zohoapis.in`), Reporting Tags + custom fields |
| **Media** | Private Google Cloud Storage (Mumbai), WebP compression, V4 signed URLs |
| **Infra** | Cloud Run (`min-instances = 0`), Firebase Hosting (`tfc-admin.web.app`), Cloud Tasks, Cloud Scheduler, Secret Manager, Cloud Build |

---

## Repository Map

```text
workshop-munim-os/
├── backend/
│   ├── app/
│   │   ├── main.py, auth.py, config.py, db.py, logging_config.py
│   │   ├── routers/
│   │   │   ├── telegram.py, cron.py            # Webhooks, Cloud Tasks workers, scheduled jobs
│   │   │   └── domains/                        # common, production, inventory, munim, attendance, site_labor, agent
│   │   └── services/
│   │       ├── agent_core/                     # Turn loop, grounding, slot resolvers, execution, formatting, amendments
│   │       ├── step_executors/                 # Production, materials, inventory, inventory_opening, labor, master, munim
│   │       ├── zoho/                           # Client, contacts, bills, bridge, ledger, inventory_ledger, labor_ledger, sync
│   │       ├── decisions_triage.py             # Front-door chatter & media triage
│   │       ├── attendance_ocr.py, attendance_parser.py, labor_ai.py
│   │       ├── goal_primitives.py, parallel_reads.py
│   │       └── storage.py, sheets_backup.py, telegram_api.py, …
│   └── tests/                                  # 19 pytest suites (offline hermetic suite)
├── frontend/src/
│   ├── App.jsx, main.jsx                       # Domain router shell, Root ErrorBoundary, TopProgressBar, ToastHost
│   ├── components/
│   │   ├── InventoryPortal.jsx, AttendancePortal.jsx, OrderDetailDrawer.jsx, MunimPortal.jsx, AgentCommandBar.jsx
│   │   ├── SiteLaborTab.jsx, WhosDoingWhat.jsx, AllOrdersBoard.jsx, …
│   │   └── inventory/, attendance/, production/, munim/, agent/   # Extracted domain subviews & modals (<850L/file)
│   ├── lib/                                    # API client, Toast emitter, Job Card PNG renderer
│   └── test/                                   # Vitest + React Testing Library portal smoke suite
├── supabase/migrations/                        # 001 … 014 sequential SQL migrations
├── scripts/                                    # Seed, cutover, archive OCR, golden-turn evals, deploy_prod.sh
├── docs/                                       # Engineering design, blueprint, provisioning, inventory spec, cutover guide
├── AGENTS.md · GEMINI.md · CONTRIBUTING.md     # Agent & engineering guidelines
├── Dockerfile                                  # Node 22 build → Python 3.12 runtime, single container
└── .env.example                                # Config template (no secrets)
```

---

## Running Locally

```bash
cp .env.example .env            # fill in Supabase, Gemini, Telegram, (optional) Zoho

# Backend
python -m venv backend/.venv
source backend/.venv/bin/activate      # Windows: .\backend\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
pytest -c backend/pytest.ini backend/tests -q
uvicorn app.main:app --app-dir backend --reload --port 8000

# Frontend (separate terminal)
cd frontend && npm install
npm run lint && npm test && npm run dev
```

## Deploying

A single stateless container on Cloud Run (`asia-south1`, `min-instances = 0`) serves `/production`, `/inventory`, `/munim`, `/attendance`, and `/api/*` behind Firebase Hosting (`tfc-admin.web.app`):

```bash
./scripts/deploy_prod.sh              # runs pytest, builds via Cloud Build, deploys Cloud Run (--skip-tests, --with-firebase)
```

See [`docs/PROVISIONING.md`](docs/PROVISIONING.md) for Secret Manager bindings, Telegram webhook registration, Cloud Tasks queues, and Scheduler jobs, and [`docs/CLEAN_SLATE_CUTOVER.md`](docs/CLEAN_SLATE_CUTOVER.md) for go-live data loading.

---

## Documentation

| Doc | What's inside |
| :--- | :--- |
| [`docs/ENGINEERING_DESIGN.md`](docs/ENGINEERING_DESIGN.md) | Whole-repo architecture principles, boundaries, known gaps & enforcement map |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Local dev setup, feature placement map, coding rules & deployment steps |
| [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) | End-to-end product & technical design |
| [`docs/INVENTORY_MODULE.md`](docs/INVENTORY_MODULE.md) | Inventory & procurement spec |
| [`docs/PROVISIONING.md`](docs/PROVISIONING.md) | GCP, Supabase, Zoho & Telegram setup |
| [`docs/CLEAN_SLATE_CUTOVER.md`](docs/CLEAN_SLATE_CUTOVER.md) | Reset & go-live cutover |
| [`PRIVACY.md`](PRIVACY.md) | What personal data is processed, where, and for how long |
| [`GEMINI.md`](GEMINI.md) · [`AGENTS.md`](AGENTS.md) | Rules for AI coding agents working in this repo |

---

## License & Privacy

© 2026 Rishabh Jain. **All rights reserved.** The source is published for viewing and evaluation only; see [`LICENSE`](LICENSE). The operating workshop holds a perpetual, royalty-free license to use and modify it.

The system processes staff and customer personal data on behalf of the workshop. See [`PRIVACY.md`](PRIVACY.md).
