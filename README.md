# Loonatic

Loonatic is a privacy-first, self-hosted, AI-native personal finance dashboard tailored for Canadians. Mint Press brutalist UI—banknote cotton paper & night-lake obsidian, boreal teal & loonie brass accents, Bloomberg-terminal density, and a full command palette—built for speed, automated data ingestion, and conversational querying of your own ledger.

<p align="center">
  <img src="assets/loonatic-logo.png" width="420" alt="Loonatic logo" />
</p>

## ✨ Features

- **Canadian-first ingestion**
  - CSV parsers for the Big 5 (TD, RBC, Scotiabank, BMO, CIBC).
  - Wealthsimple CSV (Holdings & Activity) with dual-currency book/market tracking.
  - **SimpleFin** sync for continuous bank feeds. Captures `pending`, `memo`, `available_balance`, and `balance_date`.
- **Accounts, Holdings, Transactions**
  - `Accounts` view groups by institution with cash / credit / registered totals.
  - `Holdings` lets you browse any historical **snapshot** you've imported (step prev/next or pick a date).
  - `Transactions` has inline category reassign (saves a rule for next time), account filter chips, sortable columns, and pending markers.
- **Recurring detection**
  - Auto-detects monthly/weekly charges (subscriptions, EMIs, rent, insurance, bills).
  - Classified by your own **Categories** — edit a row inline, it sticks.
- **Planning**
  - Net worth over time (Snapshot-backed or synthesized from posted transactions).
  - 3-month cash-flow forecast from detected recurring charges.
  - Cash-flow waterfall on the dashboard (income → categories → net).
- **AI agent**
  - Provider toggle (Ollama / OpenAI / Anthropic) — switch live, no restart.
  - Ollama model dropdown auto-fills from `/api/tags`.
  - Experimental AI categorization flag for auto-classifying new merchants.
  - Tool-using agent with streaming chat.
- **Command palette** — ⌘K opens it; arrow keys + Enter to navigate or run actions (Recategorize, Sync, Toggle theme). ⇧⌘K opens chat.
- **Theme toggle** — dark terminal or light paper; persisted; follows `prefers-color-scheme` on first load.
- **Privacy by design**
  - File-backed SQLite. One password (`LOONATIC_PASSWORD`) gates the UI.
  - Download a full DB backup from Settings → Data.
  - No bloated frameworks; direct `httpx` calls to AI providers.

## 🏗️ Architecture

- **Backend**: Python 3.12, FastAPI, SQLAlchemy, SQLite.
- **Frontend**: React 19, Vite, Zustand, Recharts. Inter + JetBrains Mono.
- **Design**: Mint Press brutalism—Night Lake (`#0B0F0E`) & Cotton Paper (`#F5F2E9`), Boreal Teal + Loonie Brass accents, 1px double-ledger rules, chamfered loonie corners, zero blur shadows. See [docs/style-guide.md](docs/style-guide.md).

## 🚀 Getting Started

### Quickstart

```bash
cp .env.example .env
```

Set the basics in `.env`:

```bash
LOONATIC_PASSWORD=dev
LOONATIC_SECRET_KEY=<openssl-rand-hex-32>
LOONATIC_AUTOMATION_TOKEN=<openssl-rand-hex-32>
LOONATIC_AI_PROVIDER=ollama
LOONATIC_AI_MODEL=llama3.1
LOONATIC_AI_BASE_URL=http://ollama:11434
LOONATIC_SIMPLEFIN_STALE_DAYS=3
```

Run the app with Docker Compose:

```bash
# Backend + frontend
docker compose up -d

# Backend + frontend + local Ollama
docker compose --profile ai-local up -d
```

Open `http://localhost:3000` and log in with `LOONATIC_PASSWORD`.

Loonatic logs a startup warning when `LOONATIC_SECRET_KEY` is unset or still the development default. Replace it with a unique random value before storing real financial data; the key protects JWTs and encrypted local credentials.

If you run Ollama outside Docker instead, set:

```bash
LOONATIC_AI_BASE_URL=http://host.docker.internal:11434
```

To test AI briefings in the UI:

1. Import transactions via CSV or sync SimpleFIN.
2. Open chat with `⇧⌘K`.
3. Use `Daily Brief` or `Weekly Brief` for a normal briefing, or `Private Daily` for a daily briefing with merchant names redacted before the request is sent to the AI provider.

To smoke-test the automation endpoint:

```bash
curl -X POST http://localhost:8000/api/briefings/transactions \
  -H "Content-Type: application/json" \
  -H "X-Loonatic-Automation-Token: $LOONATIC_AUTOMATION_TOKEN" \
  -d '{"period":"daily","mode":"context","include_transactions":true}'
```

For local source development instead of Docker, use the commands in [Local Development](#%EF%B8%8F-local-development).

Run verification before opening a PR:

```bash
PYTHONPATH=. pytest backend/tests -q
cd frontend
npm ci
npm run build
npm test -- --run
npm audit --audit-level=high
pip-audit -r backend/requirements.txt
```

### 1. Configure

```bash
cp .env.example .env
```

Set at minimum:
- `LOONATIC_PASSWORD` — UI password.
- `LOONATIC_SECRET_KEY` — random string (`openssl rand -hex 32`).
- `LOONATIC_AI_PROVIDER` — `ollama`, `openai`, or `anthropic` (switchable from the UI too).

### 2. Run via Docker Compose

```bash
# Standard stack (backend + nginx frontend)
docker compose up -d

# Include a local Ollama sidecar
docker compose --profile ai-local up -d
```

Open `http://localhost:3000`, log in, and import a CSV or connect SimpleFin.

### 3. Keyboard shortcuts

- `⌘K` — Command palette (nav, actions, search).
- `⇧⌘K` — Ask Loonatic (chat).

## 🛠️ Local Development

Use Python 3.12 and Node.js 24 for parity with CI.

**Backend:**
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
LOONATIC_PASSWORD="dev" uvicorn backend.main:app --reload
```

**Frontend:**
```bash
cd frontend
npm ci
npm run dev
```

**Tests:**
```bash
PYTHONPATH=. pytest backend/tests -q
cd frontend
npm test -- --run
```

## 📦 Data & Backups

- SQLite DB at `~/.loonatic/loonatic.db` (host) or `/data/loonatic.db` (Docker).
- Alembic upgrades the schema to the latest revision when the backend starts.
- Download a timestamped backup any time from **Settings → Data → Download Backup**.
- Do not copy the live main DB file while the backend is running: in WAL mode, recent commits may exist only in `loonatic.db-wal`, so a plain file copy can miss them or be inconsistent. Download a consistent snapshot instead — **Settings → Data → Download Backup** (`GET /api/settings/export`) builds the backup with SQLite's `Connection.backup()` API and validates the snapshot before serving it; cron should save that download off-host. If you must use a file copy, stop the backend first, copy the DB, then restart it:
  ```bash
  docker compose stop backend
  docker compose cp backend:/data/loonatic.db ./backups/loonatic-$(date +%F).db
  docker compose start backend
  ```

Before upgrading Loonatic, download a backup from Settings, stop the backend, and retain the backup until the upgraded app has been verified. For a local install that is already stopped:

```bash
cp ~/.loonatic/loonatic.db ~/.loonatic/loonatic-before-upgrade.db
```

Migrations are forward-only. Loonatic does not automatically downgrade SQLite schemas because removing columns can destroy financial data; restore the pre-upgrade database backup if a rollback is required. To inspect or apply migrations manually from an activated virtual environment:

```bash
alembic current
alembic upgrade head
```

CSV imports now show a bounded, write-free preview before commit. Review the parsed rows and warnings, then choose **Import rows**. Completed imports report inserted, duplicate-skipped, transfer-marked, and stale SimpleFin counts.

Manual ledger entries support exact-amount splits, reversible category changes, rule-impact previews, merchant normalization/merging, and category suggestions. Split parents are hidden from budget totals so child allocations cannot double-count the source transaction.

Briefing cadence, weekday, local time, and IANA timezone can be configured under **Settings → Briefings**. Scheduling remains external: cron/n8n should read `GET /api/settings/briefing-schedule` with the UI token, then call the automation endpoint with `X-Loonatic-Automation-Token`.

## 🗺️ Roadmap

- **v0.1** (current): Foundation, ingestion, dashboard, recurring detection, planning, AI agent, command palette, theme toggle, snapshot browsing, Alembic migrations, Docker.
- **Next**: Evolve into a lighter, agentic alternative to Actual Budget built on 8 composable primitives (feed coverage, safe ingestion & reconciliation, transaction kinds & transfer graph, cost-sharing & joint-pot accounting, recoverables & obligations, soft guardrails & money rules, versioned period closes, and an agent-safe MCP control plane). See [docs/primitives-architecture.md](docs/primitives-architecture.md) and [docs/roadmap-actual-alternative.md](docs/roadmap-actual-alternative.md).

## 🔒 Hardening Before You Ship

- Put it behind a reverse proxy with TLS (Caddy/Traefik/nginx). Don't expose `:3000`/`:8000` directly.
- Rotate `LOONATIC_SECRET_KEY` to a real random value.
- Off-host DB backups on a schedule.
- If using Ollama, keep it on the same private network as the backend.
