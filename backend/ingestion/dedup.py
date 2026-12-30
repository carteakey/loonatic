"""
Dedup engine — SHA256 hash with per-day sequence counter.

Handles identical transactions on the same day (e.g., two $4.50 Tim Hortons)
by incrementing a sequence counter until a unique hash is found.

Provider-identified transactions (e.g. SimpleFIN, which supplies a stable
transaction id per account) use that identity instead of the fingerprint:
``(account_id, provider_tx_id)``. A pending transaction that later posts —
possibly on a different date — updates the existing row in place rather
than inserting a second copy. Distinct provider ids are never suppressed,
so repeated identical real purchases survive. Transactions without a
provider id keep the fingerprint behaviour.
"""
from collections import defaultdict
from datetime import date, timedelta
from sqlalchemy.orm import Session
from backend.db.models import Transaction


def _provider_tx_id(tx: dict) -> str | None:
    value = tx.get("provider_tx_id") or tx.get("provider_id") or tx.get("external_tx_id")
    return str(value) if value else None


def _as_date(value) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _update_in_place(existing: Transaction, tx: dict, provider_hash: str, db: Session) -> None:
    """Refresh a provider-identified row from its latest feed version.

    Category, category_reason and any transfer link are deliberately left
    untouched: going pending -> posted is not a re-categorization event.
    """
    if tx.get("date"):
        existing.date = _as_date(tx["date"])
    if tx.get("amount") is not None:
        existing.amount = tx["amount"]
    if tx.get("merchant"):
        existing.merchant = tx["merchant"]
    if tx.get("currency"):
        existing.currency = tx["currency"]
    if "description" in tx:
        existing.description = tx.get("description")
    if "memo" in tx:
        existing.memo = tx.get("memo")
    if "pending" in tx:
        existing.pending = bool(tx.get("pending", False))
    existing.provider_tx_id = _provider_tx_id(tx)
    if existing.hash != provider_hash:
        clash = (
            db.query(Transaction.id)
            .filter(Transaction.hash == provider_hash, Transaction.id != existing.id)
            .first()
        )
        if clash is None:
            existing.hash = provider_hash


def dedup_transactions(
    transactions: list[dict],
    db: Session,
    account_id: int | None = None,
) -> tuple[list[dict], int]:
    """
    Deduplicate transactions against the database.

    Returns:
        (new_transactions, skipped_count)
    """
    new = []
    skipped = 0

    # ─── Provider-identified transactions ────────────────────────────────
    seen_new: dict[tuple, dict] = {}
    seen_existing: dict[tuple, Transaction] = {}

    for tx in transactions:
        provider_tx_id = _provider_tx_id(tx)
        if not provider_tx_id:
            continue
        tx["provider_tx_id"] = provider_tx_id
        acct_id = tx.get("account_id", account_id)
        tx["account_id"] = acct_id
        identity = (acct_id, provider_tx_id)
        provider_hash = Transaction.compute_provider_hash(acct_id, provider_tx_id)

        if identity in seen_new:
            # Same provider transaction twice in one batch: keep the first
            # insert, refresh it with the latest version.
            first = seen_new[identity]
            for field in ("date", "amount", "merchant", "currency", "description", "memo", "pending"):
                if field in tx:
                    first[field] = tx[field]
            skipped += 1
            continue
        if identity in seen_existing:
            _update_in_place(seen_existing[identity], tx, provider_hash, db)
            db.flush()
            skipped += 1
            continue

        query = db.query(Transaction).filter(Transaction.provider_tx_id == provider_tx_id)
        if acct_id is not None:
            query = query.filter(Transaction.account_id == acct_id)
        existing = query.first()
        if existing is None:
            # Rows inserted before provider_tx_id was persisted still carry
            # the stable provider hash.
            existing = db.query(Transaction).filter(Transaction.hash == provider_hash).first()

        if existing is None and acct_id is not None and tx.get("amount") is not None and tx.get("merchant"):
            # Legacy fallback: a pending row imported before provider ids
            # were retained. Adopt it only when it is the single pending
            # candidate with the same account/amount/merchant nearby, so
            # repeated identical purchases are never silently merged.
            tx_date = _as_date(tx["date"]) if tx.get("date") else None
            if tx_date is not None:
                candidates = (
                    db.query(Transaction)
                    .filter(
                        Transaction.account_id == acct_id,
                        Transaction.provider_tx_id.is_(None),
                        Transaction.pending.is_(True),
                        Transaction.amount == tx["amount"],
                        Transaction.date >= tx_date - timedelta(days=7),
                        Transaction.date <= tx_date + timedelta(days=7),
                    )
                    .all()
                )
                candidates = [
                    c for c in candidates
                    if (c.merchant or "").strip().lower() == tx["merchant"].strip().lower()
                ]
                if len(candidates) == 1:
                    existing = candidates[0]

        if existing is not None:
            _update_in_place(existing, tx, provider_hash, db)
            db.flush()
            seen_existing[identity] = existing
            skipped += 1
            continue

        tx["hash"] = provider_hash
        tx["sequence"] = 0
        new.append(tx)
        seen_new[identity] = tx

    # ─── Fingerprint transactions (CSV and other id-less feeds) ──────────
    incoming_groups = defaultdict(list)
    for tx in transactions:
        if _provider_tx_id(tx):
            continue
        tx_date = date.fromisoformat(tx["date"]) if isinstance(tx["date"], str) else tx["date"]
        merchant = tx.get("merchant", "")
        amount = tx.get("amount", 0.0)
        acct_id = tx.get("account_id", account_id)

        # Base signature ignores sequence
        sig = (tx_date, amount, merchant.strip().lower(), acct_id)
        incoming_groups[sig].append(tx)

    for sig, txs in incoming_groups.items():
        tx_date, amount, merchant_lower, acct_id = sig
        n_incoming = len(txs)

        # We check hashes 0 to n_incoming - 1
        existing_count = 0
        for seq in range(n_incoming):
            h = Transaction.compute_hash(tx_date, amount, merchant_lower, acct_id, seq)
            exists = db.query(Transaction.id).filter(Transaction.hash == h).first()
            if exists:
                existing_count += 1
            else:
                # Assuming dense sequences, if seq N is missing, N+1 is missing too.
                break

        # If we have more incoming than existing, insert the difference
        if n_incoming > existing_count:
            # We skip 'existing_count' transactions, and insert the rest
            transactions_to_insert = txs[existing_count:]
            skipped += existing_count

            # Start assigning sequences from 'existing_count'
            current_seq = existing_count
            for tx in transactions_to_insert:
                tx["hash"] = Transaction.compute_hash(tx_date, amount, merchant_lower, acct_id, current_seq)
                tx["sequence"] = current_seq
                tx["account_id"] = acct_id
                new.append(tx)
                current_seq += 1
        else:
            # All incoming transactions already exist
            skipped += n_incoming

    return new, skipped
