# Loonatic Roadmap: A Lighter, Agentic Alternative to Actual Budget

Written: 2026-11-16. Revised: 2026-12-12 to align with the general-purpose [Primitives Architecture](primitives-architecture.md) distilled from real-world daily recon, month-close, and multi-agent operation.

## Goal

Loonatic (formerly AutoFin / ClawFin) is meant to become a full alternative to Actual Budget for a savings-first, agent-assisted personal finance workflow. It should be lighter to run, easier to keep clean, honest about feed blind spots, and agentic by default—built from composable primitives rather than hardcoded integrations.

Until it gets there, Loonatic runs **in parallel** with Actual Budget. Both pull from SimpleFIN (and manual CSVs where institutions lack live feeds). Loonatic never writes to Actual. Work is prioritized by where Loonatic can beat Actual first, not by matching Actual feature-for-feature.

## Design Principles

- **Primitives over app-specific glue.** Model sync modes, transaction kinds, cost-sharing adjustments, recoverables, obligations, guardrails, and period closes cleanly in SQLite so any bank importer, split-expense tool, scheduler, or AI harness can plug in via REST/MCP.
- **Savings-first with lightweight guardrails.** The primary control is `Net Saved = Earned Income − Reconciled Personal Spending` (reconciled weekly and closed monthly), paired with 2–5 optional soft guardrail buckets—not rigid zero-based envelope budgeting.
- **Honest feed coverage.** Missing feeds and manual import cutoffs are explicit metadata; a month with blind spots is marked **Provisional**, never silently reported as `$0` spending.
- **The agent proposes, the human approves.** The AI reads everything and stages changes into a reviewable proposal queue with previews. The agent never executes trades or moves money.
- **A correct ledger beats more features.** Transfers, card payments, intra-institution rebalancing, promotional cashback outlays, and partner accounts must never corrupt personal spending or savings totals.
- **Everything the UI can do, the API and MCP can do.**
- **One `docker compose up`.** One SQLite file, no external brokers or opaque CRDT stores.

## Reference Workflow

This is the end-to-end workflow Loonatic must support natively (see [primitives-architecture.md](primitives-architecture.md) for the exact primitive specs):

1. **Feed Sync & Coverage Audit.** Batch-sync allowlisted `aggregator_auto` accounts in one call, skip `manual_import` / `balance_snapshot` / `paused` accounts, flag stale or `ACCOUNT_MISSING` bindings, and detect orphaned card payments pointing at dead feeds.
2. **Safe Manual Ingestion & Reconciliation.** Import bank/card CSVs, holdings snapshots, and balance confirmations with ±3-day fuzzy dedup, opening-balance guards, mirror-pair rejection, and a bank-vs-ledger reconciliation wizard.
3. **Weekly Recon & Proposal Review.** Inspect newly arrived rows since the last cursor, review staged agent proposals (categorizations, transaction kinds, transfer pairs, shared offsets, recoverables), check soft guardrail pacing, and answer throttled open questions.
4. **Shared Expenses & Joint Pot.** Apply three-direction cost-sharing adjustments (user-paid offsets, counterparty-paid shares, off-feed shared items) from manual input or an external splitter adapter, and maintain 4-layer ownership accounting on joint pots.
5. **Monthly Close & Quarterly Audit.** Generate a versioned **2-Table Close** (`provisional` or `closed`) with 1× normalized fixed run-rate, net-of-refunds, and cash-timing views; exclusive bucket table guarded by a zero-drift sum check; Net Saved scorecard; Net External Invested (registered vs non-registered, excluding internal rebalancing/round-trips); Money-Rule assertions; open recoverables; and next-30-day renewals. Support non-destructive restatement after backfills.
6. **Portfolio Snapshots.** Track investment accounts via periodic holdings snapshots and balance confirmations (never summing cash-leg trades).

## Already in Loonatic

| Capability | Where |
|---|---|
| Transfer pair detection (equal and opposite amounts, ≤2 days apart, different accounts), excluded from dashboard totals | `backend/ingestion/transfer_detector.py`, `backend/routers/dashboard.py` |
| On-budget/off-budget accounts; investment accounts kept out of cash-flow totals | `Account.on_budget`, `_budget_transaction_query` |
| Manual transaction create, edit and delete; bulk actions; exact-amount splits | `backend/routers/transactions.py` |
| Rule management with impact preview, and merchant merge | `backend/routers/settings.py` (`/rules/preview`, `/rules/{id}/impact`) |
| CSV import preview before commit | `backend/routers/import_data.py` (`/csv/preview`) |
| SimpleFIN sync metadata, pending transactions, stale-sync status | `/simplefin/status` |
| Date-range dashboard, recurring detection, planning, holdings snapshot browsing | dashboard, transactions and holdings routers |
| CSV export, DB backup download, Alembic migrations, CI | settings router, `backend/db/migrations/`, `.github/workflows/ci.yml` |
| Historical holdings preservation (`latest_holdings()`), transfer-aware agent totals, word-boundary categorizer | `backend/routers/import_data.py`, `backend/routers/holdings.py`, `backend/ai/tools.py`, `backend/ingestion/categorizer.py` |

## What's Left, in Order

### Phase 1 — Account Modes, Feed Truth & Safe Ingestion
*Primitives 1 & 2: `Account` + `FeedCoverage` + `Ingestion` + `Reconciliation`*

- Add `sync_mode`, `ownership_scope`, `ledger_role`, and decoupled `account_bindings` (with one-step remapping when an aggregator reissues `ACT-*` IDs).
- Add a **Feed Coverage & Blind Spots** view/API returning per-account `covered_through` dates, period completeness (`complete | provisional`), and an **orphaned card-payment detector** for dead card feeds.
- Upgrade CSV/statement ingestion: Wealthsimple credit-card, chequing, newer activities (`effective_date`/`net_cash_amount`/`account_id`), composite holdings account IDs, and balance-confirmation PDFs.
- Add **±3-day fuzzy deduplication** in CSV preview, opening-balance date guards, non-empty payee / same-account mirror-pair rejection, and a **Bank-vs-Ledger Reconciliation** workflow (month-by-month delta table + single reconciliation adjustment vs backup-first clean rebuild).

### Phase 2 — Transaction Semantics, Transfer Graph & Review Queue
*Primitive 3 + `ProposalQueue`*

- Add first-class `kind` (`earned_income | other_income | expense | transfer | investment_contribution | reimbursement | refund | promotional_outlay | unclassified_outflow`) and optional `service_month` (`YYYY-MM`).
- Implement transfer-graph savings math: separate `Net Saved = Earned Income − Reconciled Personal Spending` from `Net External Invested` (chequing → external investment/reserve minus same-period round-trips, excluding intra-institution rebalancing, split Registered vs Non-Registered).
- Build a unified **Review Queue** (uncategorized rows, low-confidence AI suggestions, unpaired transfers, unclassified outflows, reimbursement/refund candidates, and staged proposals) with batch approval and totals preview.
- Add a **one-way Actual Budget importer** to seed existing merchant→category rules cleanly for parallel runs, plus deterministic monthly parity fixtures in `backend/tests/`.

### Phase 3 — Versioned Month Close, Guardrails & Money Rules
*Primitives 6 & 7: `Guardrail` + `MoneyRule` + `PeriodClose`*

- Add configurable **Savings Targets** (monthly floor, stretch, per-paycheque target, green/yellow/red thresholds) and **2–5 Soft Guardrail Buckets** with calendar-accurate `$/day remaining` pace and habit-merchant counters.
- Add declarative **Money-Rule Assertions** (registered contribution floor, reserve forbidden-outflow check, dormant/drawer-card check, shared-fund contribution check).
- Build the **Versioned Period Close** engine (`draft | provisional | closed`): 2-table output (headline with 1× normalized loan run-rate / net-of-refunds / cash-timing + exclusive bucket breakdown with zero-drift sum assertion), non-destructive historical restatements, and JSON/Markdown exports.

### Phase 4 — Agent-Safe MCP & Stateful Briefings
*Primitive 8: `MCP` + `BriefingState`*

- Expose a first-class **MCP endpoint** backed by the same REST primitives:
  - Single batch `sync_accounts(account_ids=...)` returning HTTP 200 with structured per-account `{synced, failed, skipped}` (never throwing on one broken feed and tripping client circuit breakers).
  - Consistent decimal-currency JSON, cursor pagination with no silent row caps, memo/notes text search, `uncategorized_only` filter, full account lifecycle CRUD, and `/health` + `db_fingerprint`.
  - Proposal-staging tools (`propose_changes`, `get_review_queue`, `get_period_close`, `get_feed_coverage`, `reconcile_account`) so external agents never mutate raw ledger rows directly.
- Upgrade `/api/briefings/transactions` with **stateful delta cursors** (only newly posted/changed items), **consecutive zero-row stale detection**, **weekly open-question throttling**, and **API-enforced audience scopes** (`owner_full | household_shared_only | redacted_context`).

### Phase 5 — Cost Sharing, Shared Pot, Recoverables & Obligations
*Primitives 4 & 5: `CostSharing` + `SharedFund` + `Recoverable` + `Obligation`*

- Build the vendor-agnostic **Cost-Sharing Adjustment Layer** (user-paid offsets, counterparty-paid items, off-feed shared items, counterparty net balance, settle-up alerts) with an adapter interface so external splitters (e.g., Tricount, CSV) plug in without coupling core.
- Add **4-layer Shared Pot accounting** (`contribution`, `settlement_passthrough`, `withdrawal`, `interest`) with privacy-redacted shareable settle-up statements.
- Add **Recoverables** (refunds, promotional cashback plays, fee/interest disputes, benefit claims, return windows) with credit auto-matching and follow-up dates.
- Upgrade `Recurring` into **Obligations & Subscriptions** (annual 300–400d cadence, `keep | review | cancel | cancelled` verdicts, attached card, duplicate-vendor overlap alerts, 30-day renewal calendar, post-cancellation watchdog, and leakage/fee scanner).

## When Loonatic Replaces Actual

Loonatic is ready to replace Actual Budget (and external close/tracker scripts) when all of these hold:

- Its monthly 2-table close matches the parallel Actual close within a small tolerance for 2–3 consecutive months, with zero-drift bucket checks and explicit blind spots.
- Weekly cleanup and manual CSV imports take less effort than in Actual, with zero silent write failures, zero MCP crashes, and clean recovery from broken aggregator feeds.
- The scorecard, period close, recoverables, renewals, and delta briefings come straight from Loonatic via UI, API, and MCP.

## Not Building

- Hardcoded third-party app dependencies in core (external splitters, chat platforms, or note apps integrate via adapters, webhooks, or MCP).
- Rigid zero-based / every-dollar category envelope budgeting.
- Multi-tenant hosted SaaS or cloud sync.
- Tax filing / T-slip generation, ACB/capital-gains filing, crypto trading, or in-app brokerage execution.

## Related Docs

- [docs/primitives-architecture.md](primitives-architecture.md): detailed specification of the 8 core primitives.
- [docs/review.md](review.md): historical architecture review of the April `main`.
- [docs/briefing-integration-skill.md](briefing-integration-skill.md): automation and briefing API guide.
