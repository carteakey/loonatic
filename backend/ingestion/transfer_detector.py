"""
Transfer pair detector — runs post-dedup, pre-insert (import pipeline)
and on-demand over committed DB rows (retrigger endpoint).

Internal transfer definition: money moves between your own accounts
(net worth unchanged). This explicitly covers:
  - Chequing → Savings
  - Chequing → TFSA / RRSP / FHSA (on-budget to off/investment)
  - Credit card payment (chequing debit + credit card credit)

NOT a transfer: sending money to another person (e-transfer to someone
else typically has no matching counterpart in your own accounts).

Pairing criteria (conservative):
  - Matching absolute amounts (within 1 cent tolerance for FX rounding)
  - Opposite signs
  - Date delta ≤ 2 days (SimpleFIN posting lag between accounts)
  - Different account_ids — same-account debit+credit is a correction, not a transfer
    NOTE: if both transactions have account_id=None (CSV without account),
    we still pair them since we can't tell they're the same account.

Pairing is strictly 1:1: each transaction participates in at most one
pair. Matched legs share a ``transfer_pair_id`` — a durable link that is
independent of the category name, so recategorization cannot split a
pair apart.
"""
import uuid
from datetime import date as date_type, timedelta


# ─── Shared pairing primitives ────────────────────────────────────────────

AMT_TOL = 0.01  # 1-cent tolerance


def _as_date(d) -> date_type:
    if isinstance(d, date_type):
        return d
    if isinstance(d, str):
        return date_type.fromisoformat(d)
    return d


def _is_pair(amt_a, date_a, acct_a, amt_b, date_b, acct_b) -> bool:
    """Return True if two transactions look like an internal transfer pair."""
    # Must be opposite signs
    if amt_a * amt_b >= 0:
        return False
    # Matching absolute amounts (within tolerance)
    if abs(abs(amt_a) - abs(amt_b)) > AMT_TOL:
        return False
    # Within 2 days
    if abs((_as_date(date_b) - _as_date(date_a)).days) > 2:
        return False
    # Different accounts (if both known)
    if acct_a and acct_b and acct_a == acct_b:
        return False
    return True


def is_linked_transfer(category, transfer_pair_id=None) -> bool:
    """True if a row/dict is protected as a transfer leg.

    Either an explicit ``transfer_pair_id`` link, or — for legs detected at
    import time and stored before pair ids could be persisted — the
    ``Transfer`` category itself. Shared by the detector and recategorize.
    """
    return bool(transfer_pair_id) or category == "Transfer"


def _is_linked(tx: dict) -> bool:
    """True if a transaction dict already carries a transfer link."""
    return is_linked_transfer(tx.get("category"), tx.get("transfer_pair_id"))


# ─── Import-time detector (operates on dicts, pre-insert) ─────────────────

def detect_internal_transfers(
    new_txs: list[dict],
    existing_txs: list[dict] | None = None,
    matched_existing: list[dict] | None = None,
) -> int:
    """
    Mark transfer pairs within new_txs (and optionally against existing_txs)
    as category="Transfer", assigning both legs the same transfer_pair_id.

    Pairing is 1:1 on both sides: an already-committed transaction can be
    consumed by at most one new transaction, so one historical debit can
    never pair with two credits.

    new_txs: list of transaction dicts (mutable, category set in place).
    existing_txs: already-committed transactions to match against. Pass the
                  last 5 days of committed txns for SimpleFIN syncs. These
                  dicts are treated as read-only and are never mutated.
                  Dicts should carry "id" (DB primary key) and, when present,
                  "transfer_pair_id".
    matched_existing: optional list to fill with explicit updates for matched
                  existing rows: {"id", "category": "Transfer",
                  "transfer_pair_id"}. The caller applies these to the ORM
                  rows in the same transaction as the new inserts, so both
                  legs persist atomically.

    Returns the number of newly marked transfers (counting new_txs legs).
    """
    marked = 0

    def fresh_pair_id() -> str:
        return uuid.uuid4().hex

    # Index existing transactions by rounded absolute amount for fast lookup.
    # Keep the position so each existing row can be consumed at most once.
    existing_by_amt: dict[float, list[tuple[int, dict]]] = {}
    for idx, tx in enumerate(existing_txs or []):
        if _is_linked(tx):
            continue
        key = round(abs(tx["amount"]), 2)
        existing_by_amt.setdefault(key, []).append((idx, tx))

    paired: set[int] = set()
    used_existing: set[int] = set()

    # First pass: pair within new_txs
    for i, tx_a in enumerate(new_txs):
        if i in paired or _is_linked(tx_a):
            continue
        for j, tx_b in enumerate(new_txs):
            if j <= i or j in paired or _is_linked(tx_b):
                continue
            if _is_pair(
                tx_a["amount"], tx_a["date"], tx_a.get("account_id"),
                tx_b["amount"], tx_b["date"], tx_b.get("account_id"),
            ):
                pair_id = tx_a.get("transfer_pair_id") or tx_b.get("transfer_pair_id") or fresh_pair_id()
                new_txs[i]["category"] = "Transfer"
                new_txs[j]["category"] = "Transfer"
                new_txs[i]["transfer_pair_id"] = pair_id
                new_txs[j]["transfer_pair_id"] = pair_id
                paired.update({i, j})
                marked += 2
                break

    # Second pass: match unpaired new_txs against committed existing txns.
    # Each existing transaction is consumed after one match (1:1).
    for i, tx_a in enumerate(new_txs):
        if i in paired or _is_linked(tx_a):
            continue
        key = round(abs(tx_a["amount"]), 2)
        for existing_idx, tx_b in existing_by_amt.get(key, []):
            if existing_idx in used_existing:
                continue
            if _is_pair(
                tx_a["amount"], tx_a["date"], tx_a.get("account_id"),
                tx_b["amount"], tx_b["date"], tx_b.get("account_id"),
            ):
                pair_id = fresh_pair_id()
                new_txs[i]["category"] = "Transfer"
                new_txs[i]["transfer_pair_id"] = pair_id
                # tx_b (existing_txs) is read-only input: intentionally not mutated.
                # Report the matched update explicitly for the caller to apply.
                if matched_existing is not None:
                    matched_existing.append({
                        "id": tx_b.get("id"),
                        "category": "Transfer",
                        "transfer_pair_id": pair_id,
                    })
                used_existing.add(existing_idx)
                paired.add(i)
                marked += 1
                break

    return marked


# ─── DB re-trigger (operates on committed Transaction ORM rows) ────────────

def redetect_transfers_in_db(db, days: int | None = None) -> dict:
    """
    Scan committed transactions in the DB, pair them, and update
    category="Transfer" plus a shared transfer_pair_id for matched pairs.

    Pairing is strictly 1:1 and both legs of every pair are applied in a
    single DB transaction (one commit; rollback on error), so no leg is
    ever persisted half-paired.

    Runs over ALL transactions by default (days=None), or the last N days.
    Already-Transfer / already-linked rows are left as-is (conservative —
    don't un-mark; the user may have set it intentionally).

    Returns {"scanned": int, "newly_marked": int, "already_marked": int}
    """
    from backend.db.models import Transaction
    from datetime import date as dt_date

    q = db.query(Transaction)
    if days is not None:
        cutoff = dt_date.today() - timedelta(days=days)
        q = q.filter(Transaction.date >= cutoff)

    txs = q.order_by(Transaction.date.asc(), Transaction.id.asc()).all()

    # Convert ORM rows to lightweight dicts, keep id for update mapping
    rows = [
        {
            "id": t.id,
            "amount": t.amount,
            "date": t.date,
            "account_id": t.account_id,
            "category": t.category,
            "transfer_pair_id": getattr(t, "transfer_pair_id", None),
            "_orig_category": t.category,
            "_orig_pair_id": getattr(t, "transfer_pair_id", None),
        }
        for t in txs
    ]

    already_marked = sum(1 for r in rows if r["category"] == "Transfer")

    # Build amount index (skip already-Transfer or already-linked rows)
    by_amt: dict[float, list[int]] = {}  # abs_amount -> list of row indices
    for idx, r in enumerate(rows):
        if r["category"] == "Transfer" or r["transfer_pair_id"]:
            continue
        key = round(abs(r["amount"]), 2)
        by_amt.setdefault(key, []).append(idx)

    paired_ids: set[int] = {r["id"] for r in rows if r["transfer_pair_id"]}

    # O(n) per amount bucket — iterate in date order so pairs are close together
    newly_marked = 0
    for i, r_a in enumerate(rows):
        if r_a["category"] == "Transfer" or r_a["transfer_pair_id"] or r_a["id"] in paired_ids:
            continue

        key = round(abs(r_a["amount"]), 2)
        candidates = by_amt.get(key, [])

        for j in candidates:
            if j == i:
                continue
            r_b = rows[j]
            if r_b["category"] == "Transfer" or r_b["transfer_pair_id"] or r_b["id"] in paired_ids:
                continue
            if _is_pair(
                r_a["amount"], r_a["date"], r_a["account_id"],
                r_b["amount"], r_b["date"], r_b["account_id"],
            ):
                pair_id = uuid.uuid4().hex
                rows[i]["category"] = "Transfer"
                rows[j]["category"] = "Transfer"
                rows[i]["transfer_pair_id"] = pair_id
                rows[j]["transfer_pair_id"] = pair_id
                paired_ids.update({r_a["id"], r_b["id"]})
                newly_marked += 2
                break

    # Write back changed rows and commit both legs of every pair together.
    tx_map = {t.id: t for t in txs}
    try:
        for r in rows:
            if r["category"] != r["_orig_category"] or r["transfer_pair_id"] != r["_orig_pair_id"]:
                orm_tx = tx_map.get(r["id"])
                if orm_tx:
                    orm_tx.category = "Transfer"
                    orm_tx.transfer_pair_id = r["transfer_pair_id"]
        db.flush()
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "scanned": len(rows),
        "newly_marked": newly_marked,
        "already_marked": already_marked,
    }
