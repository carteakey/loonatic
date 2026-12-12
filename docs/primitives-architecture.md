# Loonatic Primitives Architecture

Written: 2026-12-12.

## Why Primitives Instead of App-Specific Features

Personal finance workflows break when software hardcodes one bank aggregator, one split-expense app, one notification channel, or one person's spreadsheet layout. Institutions get delisted from aggregators, users switch shared-expense apps, households have uneven splits, and AI agents connect over different harnesses.

Loonatic solves this with **eight orthogonal, composable primitives** stored in a single local SQLite database. Any bank feed, CSV/PDF importer, external shared-expense adapter, scheduler, or AI agent interacts with the same underlying model through the REST API and MCP server—without baking vendor lock-in or personal rules into the core application.

---

## Core Design Invariants

1. **Raw ledger immutability.** Bank and statement rows keep their posted dates, amounts, and original memos. Reporting overlays (service periods, shared-cost offsets, normalized run-rates) live alongside the ledger rather than corrupting it.
2. **Honest completeness.** Missing feeds and manual import cutoffs are first-class data. Reports never present unobserved days as zero spending.
3. **Exclusive classification.** Every dollar in a period close maps to exactly one bucket, enforced by a reconciliation invariant (`sum(buckets) == reconciled_gross`).
4. **Proposals before writes.** Automated tools and AI agents read freely and stage mutations into a reviewable proposal queue; humans approve changes with a preview of total impact.
5. **Single-container SQLite appliance.** Every primitive runs inside one local SQLite file with no external queues, CRDT binaries, or cloud dependencies.

---

## The 8 Primitives

### 1. Account Scope, Sync Mode & Feed Coverage (`Account` + `FeedCoverage`)

An account is more than a name and balance; it defines **how data enters**, **whose money it holds**, and **what role it plays in cash-flow math**.

- **Sync mode (`sync_mode`):**
  - `aggregator_auto` — eligible for scheduled batch sync (e.g., SimpleFIN or future bank-feed adapters).
  - `manual_import` — updated via periodic CSV/OFX/statement uploads; never passed to automated feed sync.
  - `balance_snapshot` — investment or asset accounts tracked via periodic balance confirmations or holdings snapshots rather than summing cash-leg trade transactions.
  - `paused_reauth` / `dormant` / `closed` — explicitly excluded from routine sync without deleting historical rows.
- **Ownership scope (`ownership_scope`):**
  - `personal` | `shared_pot` | `external_partner`. Prevents partner or joint-only accounts from contaminating personal income and spending totals while still permitting optional combined household views.
- **Ledger role (`ledger_role`):**
  - `operating` (chequing, everyday cards) | `reserve` (emergency fund / cash buffer) | `investment_registered` (TFSA/RRSP/FHSA) | `investment_non_registered` | `shared_fund`.
- **Decoupled external bindings (`account_bindings`):**
  - Maps upstream aggregator IDs (e.g., SimpleFIN `ACT-*` IDs) to local `account_id`s in a separate binding table. When a provider reissues account IDs (`ACCOUNT_MISSING`), the user can re-bind the upstream ID to the existing local account without losing history or creating duplicates.
- **Derived coverage & blind spots:**
  - Every account reports a live coverage status (`live | lagging | manual_cutoff | auth_required | missing_upstream | dormant`) and `covered_through` date.
  - **Period completeness:** Any date window or monthly close resolves to `complete` vs `provisional` whenever any active `operating` account's `covered_through` date precedes the window end.
  - **Orphaned-payment ("invisible spend") detector:** Flags operating outflows that look like credit-card bill payments toward liability accounts with zero corresponding activity in the window, surfacing estimated unobserved spend rather than silently dropping it.

---

### 2. Safe Ingestion & Ledger Reconciliation (`Ingestion` + `Reconciliation`)

Manual statement imports and balance repairs are normal operations—especially when institutions leave aggregators—so they must be safe, idempotent, and self-verifying.

- **Pluggable importer registry:**
  - Generic normalized ingestion contracts for four document shapes: (1) chequing/bank CSV, (2) credit-card CSV (preserving native sign conventions), (3) investment holdings snapshots (normalizing composite multi-account identifiers), and (4) ground-truth balance statements/PDFs (capturing cash-only accounts omitted by holdings CSVs).
- **Windowed fuzzy deduplication:**
  - In addition to deterministic row hashes, import previews match against existing rows using `(abs_amount, date ± N days, normalized_merchant, account_id)` (default `±3 days`) to absorb settlement-date drift between bank feeds and manual CSVs.
- **Structural write guards:**
  - **Opening-balance boundary:** Warn or refuse importing rows dated earlier than an account's `opening_balance_date` unless the user explicitly triggers a full rebuild.
  - **Payee & self-transfer hygiene:** Reject blank payees on direct creation (deriving a deterministic fallback from transaction type) and reject same-account opposite-sign mirror pairs (`+X` / `-X` targeting the same account).
- **Bank-vs-ledger reconciliation workflow:**
  - Given a stated current balance (and optionally a statement CSV), compute a **month-by-month bank-vs-ledger net delta table**.
  - Offer two explicit, backup-first resolution paths:
    1. **Single Reconciliation Adjustment:** Post one dated, auditable adjustment entry referencing the source document (preserving all history, categories, and transfer links).
    2. **Clean Account Rebuild:** Snapshot backup, clear the account's rows, re-import from a clean opening balance dated prior to the statement window, and assert balance equality to the cent.

---

### 3. Transaction Semantics & Transfer Graph (`TransactionKind` + `ServicePeriod`)

Category answers *what* you bought ("Groceries", "Rent"). **Kind** answers *how the money counts* in cash-flow and savings math, and **Service Period** answers *which month it belongs to*.

- **First-class `kind`:**
  - `earned_income` — payroll or primary earnings (isolated from rebates, interest, and settlements).
  - `other_income` — interest, dividends, tax refunds, miscellaneous inflows.
  - `expense` — real consumption.
  - `transfer` — account-to-account moves and credit-card payments (never income or spending).
  - `investment_contribution` — net external deployment toward savings/investing.
  - `reimbursement` — incoming offset against shared expenses (reduces net spend; never income).
  - `refund` — merchant or benefit return offsetting prior spend.
  - `promotional_outlay` — refundable or cashback-funded purchases excluded from lifestyle spending while keeping cash exposure visible.
  - `unclassified_outflow` — opaque e-transfers or remittances held visibly outside lifestyle spending until classified.
- **Optional `service_month` (`YYYY-MM`):**
  - Attributes early/late rent or annual/move-in bills to the period they cover for reporting without mutating the bank transaction's actual posted `date`.
- **Transfer-graph savings math (anti-double-count):**
  - Separates two distinct numbers:
    1. **Net Saved** = `earned_income − reconciled_personal_spending`.
    2. **Net External Invested** = outflows from `operating` accounts into external investment/reserve destinations **minus** same-period round-trip withdrawals back to `operating`, **excluding** intra-institution rebalancing between reserve and investment accounts, broken down into **Registered** vs **Non-Registered / Cash** to expose cash drag.

---

### 4. Shared-Cost Adjustments & Multi-Party Fund Ledger (`CostSharing` + `SharedFund`)

Shared household costs should work regardless of whether a user tracks splits manually, via CSV, or through any external splitter (Tricount, Splitwise, Spliit, or a spreadsheet) via an adapter.

- **Three-direction Cost-Sharing Adjustment Layer:**
  1. **User-paid bank charge (`shared_offset`):** Attach a non-destructive offset (fixed amount or percentage split, counterparty, external reference ID) to an existing bank transaction so reports subtract the counterparty's share while keeping the raw bank amount intact.
  2. **Counterparty-paid item (`external_shared_item`):** Record a dated shared purchase paid by someone else (category, total, user's share, counterparty, external ref) so the user's true personal spend includes it without fabricating a fake bank row.
  3. **Off-feed user-paid item:** Record shared cash or dead-card outlays in the same stream.
  - Tracks live net receivable/payable per counterparty with a configurable settle-up threshold alert. Incoming/outgoing settlement transfers are linked as balance settlements, never counted as income or a second expense.
- **4-Layer Shared Fund / Pot Primitive (`ownership_scope = shared_pot`):**
  - Classifies every transaction in a joint fund into four explicit layers:
    1. `contribution` (attributed to a specific member),
    2. `settlement_passthrough` (money owed to one member passing through—excluded from pooled ownership splits),
    3. `withdrawal` (true draw vs joint asset temporarily held in another account, e.g., a minimum-balance deposit),
    4. `interest` (shared pot yield).
  - Generates an auditable per-member ownership breakdown and a **privacy-redacted shareable statement** containing zero personal income, balances, or unrelated accounts.

---

### 5. Recoverables & Commitments (`Recoverable` + `Obligation`)

Replaces ad-hoc external trackers (spreadsheets, Notion tables) for money you expect back and recurring commitments you want to govern.

- **Recoverable (`recoverables`):**
  - Optional link to one or more source transactions: `type` (`refund | promotional_cashback | fee_dispute | benefit_claim | return_window | receivable`), `expected_amount`, `expected_by_date`, `status` (`open | actioned | disputed | recovered | written_off`), `recovered_transaction_id`, and notes.
  - Automatically suggests closing an open recoverable when a matching credit posts, and surfaces approaching or overdue follow-up dates in briefings and closes.
- **Obligation & Subscription Registry (`obligations`):**
  - Extends passive recurring detection to cover weekly, bi-weekly, monthly, quarterly, and **annual** (300–400 day) cadences.
  - Tracks attached account/card, category, user verdict (`keep | review | cancel | cancelled`), `next_expected_date`, and optional **normalized monthly run-rate** (smoothing timing noise when two fixed loan or bill debits land in one calendar month).
  - **Automated watchdogs:**
    - *Upcoming renewals* (next 30 days),
    - *Vendor overlap / duplicate subscription detector* (same merchant billed across multiple cards or overlapping category tags),
    - *Post-cancellation charge alert* (fires if a `cancelled` merchant bills again),
    - *Leakage scanner* (purchase interest, non-rebated bank fees, same-day duplicate charges, and fee-vs-reward net checks).

---

### 6. Soft Guardrails & Plumbing Assertions (`Guardrail` + `MoneyRule`)

Loonatic avoids rigid zero-based envelope budgeting while still giving users lightweight behavioural guardrails and automated structural checks.

- **Soft Guardrail Buckets (`guardrails`):**
  - A small user-configured set (typically 2–5) of grouped monthly spend ceilings that map multiple categories or merchant rules into one logical bucket (e.g., grouping groceries, dining, coffee, and convenience-store food under one all-in food cap).
  - Computes calendar-accurate **pace & `$/day remaining`** (days remaining after the reporting date, excluding already-incurred fixed/one-off charges) and optional **habit-merchant counters** (visit count + period total).
- **Declarative Money-Map / Plumbing Assertions (`money_rules`):**
  - Simple configurable rules evaluated continuously and during period close, each returning `pass | warn | fail` with supporting transaction IDs:
    - *Contribution floor:* minimum monthly or per-paycheque inflow into accounts with `ledger_role = investment_registered`.
    - *Forbidden-outflow guard:* alert if an account with `ledger_role = reserve` pays a credit card bill or subscription.
    - *Drawer-card discipline:* alert if any `dormant` or non-primary card posts a new purchase or interest charge.
    - *Expected pot funding:* verify recurring monthly member contributions landed in each `shared_fund`.

---

### 7. Versioned Period Close & Restatement (`PeriodClose`)

Turns monthly and quarterly reviews from ad-hoc agent scripts into a reproducible, inspectable database artifact.

- **Snapshot model (`period_closes`):**
  - Stores a versioned JSON snapshot per period (`YYYY-MM` or `YYYY-Qn`) with `status` (`draft | provisional | closed`), `blind_spots`, and two canonical summary views:
    1. **Headline summary:** earned income, normalized personal spend (1× fixed run-rate), net-of-refunds spend, cash-timing spend, `net_saved` vs configurable floor/stretch targets (`green | yellow | red`), net external invested (registered vs non-registered), unclassified outflows, shared-pot balances, and live counterparty receivable/payable.
    2. **Exclusive bucket breakdown:** gross → partner offsets → counterparty-paid share → off-feed share → reconciled personal, guarded by an automated **zero-drift assertion** (`sum(buckets) == reconciled_gross`).
- **Non-destructive restatement:**
  - When a dead feed is backfilled or a shared split is corrected, regenerating a historical period creates a new revision and records the delta against the previous close rather than silently mutating history.
- **Portable export & sink hooks:**
  - Export any close as structured JSON or Markdown; optional one-way webhook/export adapters let external tools mirror summaries to Git, Obsidian, or Notion without making those tools a dependency.

---

### 8. Agentic Control Plane (`ProposalQueue` + `MCP` + `BriefingState`)

Designed from real multi-agent failure modes so external agents and the built-in assistant are fast, safe, and impossible to confuse.

- **Staged Proposal Queue (`proposals`):**
  - Agents never write raw mutations directly to the ledger. Categorizations, `kind` changes, transfer pairings, shared offsets, and recoverable entries stage into a proposal batch with a before/after totals preview. Users approve or reject individually or in bulk with reversible audit logs.
- **Agent-safe MCP & REST contract:**
  - **Single batch sync (`sync_accounts`):** Syncs an allowlist or specified account IDs in one call and returns HTTP 200 with structured `{synced: [...], failed: [{account_id, code, message}], skipped: [...]}`—eliminating per-account failure loops that trip MCP client circuit breakers.
  - **Uniform decimal JSON everywhere:** No mixed cents/dollars conventions, no markdown-table scraping, proper pagination with explicit totals and no silent row caps.
  - **Full query & lifecycle surface:** Filter transactions by `memo`/notes text, `uncategorized_only`, `kind`, `date_range`, `service_month`, and `account_id`; expose full account lifecycle and reconciliation tools; return `/health` + `db_fingerprint` so agents always verify they are querying the expected live database.
- **Stateful Delta Briefings & Privacy Scopes (`briefing_cursors`, `open_questions`):**
  - **Delta cursor:** Nightly or scheduled briefings query only transactions, sync-status changes, and shared adjustments that arrived since the last acknowledged cursor—avoiding giant rolling log files.
  - **Consecutive zero-row tracking:** Automatically flags `feed_stale` after `N` consecutive quiet days on active accounts instead of reporting "no new spending."
  - **Open-question throttling:** Stores unresolved review questions (e.g., ambiguous e-transfer or unconfirmed shared meal) with `last_asked_at` so automated check-ins do not re-nag more than once per configured cooldown (e.g., 7 days).
  - **API-enforced audience scopes:** Briefing endpoints accept an explicit `audience` (`owner_full | household_shared_only | redacted_context`). A `household_shared_only` payload structurally excludes income, account balances, investments, and non-shared purchases—preventing sensitive data from leaking into shared group chats.

---

## Explicitly Out of Scope (Still Not Building)

- Hardcoded third-party app dependencies in core (no mandatory Notion, Tricount, Splitwise, WhatsApp, or Telegram SDKs—expose clean adapters/webhooks/MCP instead).
- Zero-based / rigid every-dollar envelope budgeting.
- Multi-tenant hosted SaaS or cloud sync.
- Tax filing / T-slip generation, trade execution, or automated brokerage recommendations.
