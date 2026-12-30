"""Import API router — CSV upload, SimpleFin, Wealthsimple."""
import csv
import io
from datetime import date, datetime, timedelta
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from backend.db.database import get_db
from backend.db.models import Transaction, Holding, Account, AccountType, DataSource
from backend.ingestion.parser import parse_csv
from backend.ingestion.wealthsimple import parse_holdings, parse_activity, detect_wealthsimple_type
from backend.ingestion.categorizer import categorize_transactions
from backend.ingestion.dedup import dedup_transactions
from backend.ingestion.transfer_detector import detect_internal_transfers
from backend.ingestion.simplefin import SimpleFinClient
from backend.config import settings
from backend.db.models import AppConfig
from backend.security import decrypt_value, encrypt_value

router = APIRouter()


# ─── CSV Import ──────────────────────────────────────────────────────

@router.post("/csv/preview")
async def preview_csv(
    file: UploadFile = File(...),
    bank_hint: str = Form(None),
):
    """Parse a CSV without writing anything and return a bounded review preview."""
    content = await file.read()
    try:
        csv_text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded")
    result = parse_csv(csv_text, bank_hint=bank_hint)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])
    rows = result.get("transactions") or []
    preview_rows = [
        {
            "date": row.get("date"),
            "amount": row.get("amount"),
            "merchant": row.get("merchant"),
            "category": row.get("category", "Other"),
            "currency": row.get("currency", "CAD"),
            "memo": row.get("memo"),
        }
        for row in rows[:50]
    ]
    warnings = []
    if len(rows) > len(preview_rows):
        warnings.append(f"Showing first {len(preview_rows)} of {len(rows)} parsed rows")
    if not rows:
        warnings.append("No transaction rows were detected")
    return {
        "bank": result.get("bank"),
        "total_rows": result.get("row_count", len(rows)),
        "parsed_rows": len(rows),
        "preview": preview_rows,
        "warnings": warnings,
        "writes_database": False,
    }

@router.post("/csv")
async def import_csv(
    file: UploadFile = File(...),
    bank_hint: str = Form(None),
    account_id: int = Form(None),
    db: Session = Depends(get_db),
):
    content = await file.read()
    csv_text = content.decode("utf-8-sig")  # Handle BOM

    result = parse_csv(csv_text, bank_hint=bank_hint)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])

    transactions = result["transactions"]
    if not transactions:
        return {"bank": result["bank"], "imported": 0, "skipped": 0, "total_rows": result["row_count"]}

    # Categorize
    categorize_transactions(transactions, db)

    # Dedup
    new_txs, skipped = dedup_transactions(transactions, db, account_id=account_id)

    # Detect internal transfers (same amount, opposite sign, ≤2 days apart, different accounts)
    transfers_marked = detect_internal_transfers(new_txs)

    # Insert
    for tx in new_txs:
        db.add(Transaction(
            date=date.fromisoformat(tx["date"]),
            amount=tx["amount"],
            merchant=tx["merchant"],
            category=tx.get("category", "Other"),
            account_id=tx.get("account_id"),
            source=DataSource(tx.get("source", "manual")),
            currency=tx.get("currency", "CAD"),
            hash=tx["hash"],
            sequence=tx.get("sequence", 0),
            description=tx.get("description"),
            memo=tx.get("memo"),
            provider_tx_id=tx.get("provider_tx_id"),
            transfer_pair_id=tx.get("transfer_pair_id"),
            category_reason=tx.get("category_reason") or "import",
        ))

    db.commit()

    return {
        "bank": result["bank"],
        "imported": len(new_txs),
        "skipped": skipped,
        "skipped_reasons": {"duplicate": skipped} if skipped else {},
        "duplicates_skipped": skipped,
        "transfers_marked": transfers_marked,
        "transfer_marked_count": transfers_marked,
        "total_rows": result["row_count"],
    }


# ─── Wealthsimple Import ────────────────────────────────────────────

_WS_INVESTMENT_TYPES = {
    AccountType.TFSA,
    AccountType.RRSP,
    AccountType.FHSA,
    AccountType.MARGIN,
    AccountType.CRYPTO,
}


def _infer_wealthsimple_account_type(type_hint: str, name_hint: str = "") -> AccountType:
    combined = f"{type_hint} {name_hint}".strip().lower()
    if "credit" in combined or "visa" in combined:
        return AccountType.CREDIT_CARD
    if "chequing" in combined or "checking" in combined or "cash" in combined:
        return AccountType.CHEQUING
    if "tfsa" in combined:
        return AccountType.TFSA
    if "rrsp" in combined:
        return AccountType.RRSP
    if "fhsa" in combined:
        return AccountType.FHSA
    if "crypto" in combined:
        return AccountType.CRYPTO
    if "non-registered" in combined or "non registered" in combined or "margin" in combined:
        return AccountType.MARGIN
    if "saving" in combined:
        return AccountType.SAVINGS
    return AccountType.OTHER


def _resolve_wealthsimple_account(
    db: Session,
    cache: dict[str, Account],
    *,
    account_id_hint: str = "",
    account_name_hint: str = "",
    account_type_hint: str = "",
    currency: str = "CAD",
) -> Account | None:
    """Find or create a Wealthsimple Account for an imported holding or activity row."""
    acct_id_hint = (account_id_hint or "").strip()
    acct_name_hint = (account_name_hint or "").strip()
    acct_type_hint = (account_type_hint or "").strip()
    if not (acct_id_hint or acct_name_hint or acct_type_hint):
        return None

    key = acct_id_hint or f"{acct_type_hint}:{acct_name_hint}".lower()
    external_id = f"ws:{key}"
    if external_id in cache:
        return cache[external_id]

    existing = db.query(Account).filter(Account.external_id == external_id).first()
    if existing:
        cache[external_id] = existing
        return existing

    acct_type = _infer_wealthsimple_account_type(acct_type_hint, acct_name_hint)
    if (
        acct_name_hint
        and acct_type_hint
        and acct_type_hint.lower() not in acct_name_hint.lower()
    ):
        display_name = f"{acct_type_hint} — {acct_name_hint}"
    else:
        display_name = acct_name_hint or acct_type_hint or acct_id_hint
    if acct_id_hint and acct_id_hint not in display_name and acct_id_hint != "credit-card":
        display_name = f"{display_name} ({acct_id_hint})"

    account = Account(
        institution="Wealthsimple",
        name=display_name[:200],
        account_type=acct_type,
        currency=currency if currency in {"CAD", "USD"} else "CAD",
        balance=0.0,
        on_budget=acct_type not in _WS_INVESTMENT_TYPES,
        source=DataSource.WEALTHSIMPLE,
        external_id=external_id,
    )
    db.add(account)
    db.flush()
    cache[external_id] = account
    return account


def _wealthsimple_external_id(
    account_id_hint: str = "",
    account_name_hint: str = "",
    account_type_hint: str = "",
) -> str | None:
    """External account id for a Wealthsimple row hint set, or None if hint-less."""
    acct_id_hint = (account_id_hint or "").strip()
    acct_name_hint = (account_name_hint or "").strip()
    acct_type_hint = (account_type_hint or "").strip()
    if not (acct_id_hint or acct_name_hint or acct_type_hint):
        return None
    key = acct_id_hint or f"{acct_type_hint}:{acct_name_hint}".lower()
    return f"ws:{key}"


def _holding_date(h: dict) -> date:
    return date.fromisoformat(h["as_of_date"]) if h.get("as_of_date") else date.today()


def _holdings_snapshot_plan(db: Session, holdings: list[dict]) -> dict:
    """Read-only replacement plan for a holdings file: per-account removals
    for the confirmed (account, date) pairs in the file, plus same-date
    holdings of other accounts that the default scope preserves."""
    snapshot_dates = sorted({_holding_date(h) for h in holdings})

    groups: dict[str, dict] = {}
    for h in holdings:
        external_id = _wealthsimple_external_id(
            h.get("account_id_hint", ""),
            h.get("account_name_hint", ""),
            h.get("account_type_hint", ""),
        )
        key = external_id or ""
        group = groups.setdefault(key, {
            "account_id_hint": (h.get("account_id_hint", "") or "").strip(),
            "account_name_hint": (h.get("account_name_hint", "") or "").strip(),
            "account_type_hint": (h.get("account_type_hint", "") or "").strip(),
            "existing_account_id": None,
            "existing_account_name": None,
            "positions": 0,
            "dates": set(),
        })
        group["positions"] += 1
        group["dates"].add(_holding_date(h))

    file_has_unassigned = False
    for group in groups.values():
        if not group["account_id_hint"] and not group["account_name_hint"] and not group["account_type_hint"]:
            file_has_unassigned = True
            continue
        external_id = _wealthsimple_external_id(
            group["account_id_hint"], group["account_name_hint"], group["account_type_hint"]
        )
        existing = (
            db.query(Account).filter(Account.external_id == external_id).first()
            if external_id else None
        )
        if existing:
            group["existing_account_id"] = existing.id
            group["existing_account_name"] = existing.name

    accounts = []
    removals_total = 0
    pairs: set[tuple[int | None, date]] = set()
    for group in groups.values():
        removes = 0
        for snap_date in group["dates"]:
            acct_id = group["existing_account_id"]
            if acct_id is not None:
                pairs.add((acct_id, snap_date))
                removes += db.query(Holding).filter(
                    Holding.source == DataSource.WEALTHSIMPLE,
                    Holding.account_id == acct_id,
                    Holding.as_of_date == snap_date,
                ).count()
            elif file_has_unassigned and group["existing_account_id"] is None and not (
                group["account_id_hint"] or group["account_name_hint"] or group["account_type_hint"]
            ):
                pairs.add((None, snap_date))
                removes += db.query(Holding).filter(
                    Holding.source == DataSource.WEALTHSIMPLE,
                    Holding.account_id.is_(None),
                    Holding.as_of_date == snap_date,
                ).count()
        group["removes_existing"] = removes
        removals_total += removes
        entry = {k: v for k, v in group.items() if k != "dates"}
        entry["dates"] = sorted(d.isoformat() for d in group["dates"])
        accounts.append(entry)

    preserved = []
    if snapshot_dates:
        existing_rows = (
            db.query(Holding)
            .filter(
                Holding.source == DataSource.WEALTHSIMPLE,
                Holding.as_of_date.in_(snapshot_dates),
            )
            .all()
        )
        acct_ids = {h.account_id for h in existing_rows if h.account_id}
        accts_by_id = {
            a.id: a for a in db.query(Account).filter(Account.id.in_(acct_ids)).all()
        } if acct_ids else {}
        preserved_map: dict[tuple[int | None, date], dict] = {}
        for row in existing_rows:
            if (row.account_id, row.as_of_date) in pairs:
                continue
            bucket = preserved_map.setdefault((row.account_id, row.as_of_date), {
                "account_id": row.account_id,
                "account_name": accts_by_id[row.account_id].name if row.account_id in accts_by_id else None,
                "date": row.as_of_date.isoformat() if row.as_of_date else None,
                "positions": 0,
            })
            bucket["positions"] += 1
        preserved = sorted(preserved_map.values(), key=lambda b: (b["date"] or "", b["account_id"] or 0))

    warnings = []
    if preserved:
        preserved_count = sum(b["positions"] for b in preserved)
        warnings.append(
            f"{preserved_count} existing holding(s) on these dates belong to accounts not in this file "
            "and will be preserved under the default scope."
        )

    return {
        "snapshot_dates": [d.isoformat() for d in snapshot_dates],
        "accounts": accounts,
        "removals_total": removals_total,
        "preserved": preserved,
        "warnings": warnings,
    }


@router.post("/wealthsimple/preview")
async def preview_wealthsimple(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Parse a Wealthsimple export without writing anything.

    For holdings files, returns the snapshot dates, per-account position and
    removal counts for the default confirmed-pair scope, and same-date
    holdings of other accounts that scope preserves.
    """
    content = await file.read()
    csv_text = content.decode("utf-8-sig")

    reader = csv.reader(io.StringIO(csv_text))
    try:
        header_row = next(reader)
    except StopIteration:
        raise HTTPException(status_code=400, detail="Empty CSV")

    rows = list(reader)
    ws_type = detect_wealthsimple_type(header_row)

    if ws_type == "holdings":
        holdings = parse_holdings(header_row, rows)
        return {"type": "holdings", "writes_database": False, **_holdings_snapshot_plan(db, holdings)}
    elif ws_type == "activity":
        activity = parse_activity(header_row, rows)
        return {
            "type": "activity",
            "writes_database": False,
            "parsed_rows": len(activity),
            "warnings": ["Activity imports are deduplicated; nothing is replaced."],
        }
    raise HTTPException(status_code=400, detail="Could not detect Wealthsimple export type")


@router.post("/wealthsimple")
async def import_wealthsimple(
    file: UploadFile = File(...),
    replace_scope: str = Form("confirmed_pairs"),
    db: Session = Depends(get_db),
):
    if replace_scope not in {"confirmed_pairs", "whole_portfolio"}:
        raise HTTPException(status_code=400, detail=f"Invalid replace_scope: {replace_scope}")

    content = await file.read()
    csv_text = content.decode("utf-8-sig")

    reader = csv.reader(io.StringIO(csv_text))
    try:
        header_row = next(reader)
    except StopIteration:
        raise HTTPException(status_code=400, detail="Empty CSV")

    rows = list(reader)
    ws_type = detect_wealthsimple_type(header_row)
    account_cache: dict[str, Account] = {}

    if ws_type == "holdings":
        holdings = parse_holdings(header_row, rows)

        # Each export is a dated snapshot. By default only the confirmed
        # (account, date) pairs present in the file are replaced, so a
        # one-account file cannot delete another account's same-date holdings.
        # Whole-portfolio replacement requires explicit replace_scope.
        snapshot_dates = {_holding_date(h) for h in holdings}
        resolved_accounts: list[Account | None] = []
        for h in holdings:
            resolved_accounts.append(_resolve_wealthsimple_account(
                db,
                account_cache,
                account_id_hint=h.get("account_id_hint", ""),
                account_name_hint=h.get("account_name_hint", ""),
                account_type_hint=h.get("account_type_hint", ""),
                currency="CAD",
            ))

        removed = 0
        if snapshot_dates and replace_scope == "whole_portfolio":
            removed = db.query(Holding).filter(
                Holding.source == DataSource.WEALTHSIMPLE,
                Holding.as_of_date.in_(snapshot_dates),
            ).delete(synchronize_session=False)
        elif snapshot_dates:
            pairs = {
                (acct.id if acct else None, _holding_date(h))
                for h, acct in zip(holdings, resolved_accounts)
            }
            for acct_id, snap_date in pairs:
                q = db.query(Holding).filter(
                    Holding.source == DataSource.WEALTHSIMPLE,
                    Holding.as_of_date == snap_date,
                )
                if acct_id is None:
                    q = q.filter(Holding.account_id.is_(None))
                else:
                    q = q.filter(Holding.account_id == acct_id)
                removed += q.delete(synchronize_session=False)

        for h, acct in zip(holdings, resolved_accounts):
            as_of = h.get("as_of_date")
            db.add(Holding(
                asset_name=h["asset_name"],
                ticker=h.get("ticker"),
                quantity=h["quantity"],
                book_value=h["book_value"],
                market_value=h["market_value"],
                currency=h.get("currency", "CAD"),
                account_id=acct.id if acct else None,
                as_of_date=date.fromisoformat(as_of) if as_of else date.today(),
                source=DataSource.WEALTHSIMPLE,
            ))

        db.commit()
        return {
            "type": "holdings",
            "imported": len(holdings),
            "removed": removed,
            "replace_scope": replace_scope,
            "snapshot_dates": sorted(d.isoformat() for d in snapshot_dates),
            "accounts_linked": len(account_cache),
        }

    elif ws_type == "activity":
        activity = parse_activity(header_row, rows)
        for tx in activity:
            acct = _resolve_wealthsimple_account(
                db,
                account_cache,
                account_id_hint=tx.get("account_id_hint", ""),
                account_name_hint=tx.get("account_name_hint", ""),
                account_type_hint=tx.get("account_type_hint", ""),
                currency=tx.get("currency", "CAD"),
            )
            if acct is not None:
                tx["account_id"] = acct.id

        categorize_transactions(activity, db)
        new_txs, skipped = dedup_transactions(activity, db)

        # Match internal transfers across accounts (e.g. Chequing -> Credit Card payment)
        existing_budget_txs = [
            {
                "id": t.id,
                "amount": t.amount,
                "date": t.date.isoformat(),
                "account_id": t.account_id,
                "category": t.category,
                "transfer_pair_id": getattr(t, "transfer_pair_id", None),
            }
            for t in db.query(Transaction)
            .filter(Transaction.category != "Transfer")
            .all()
        ]
        matched_existing: list[dict] = []
        transfers_marked = detect_internal_transfers(
            new_txs, existing_txs=existing_budget_txs, matched_existing=matched_existing
        )
        # Apply matched existing legs in the same transaction as the inserts below.
        if matched_existing:
            matched_ids = [m["id"] for m in matched_existing if m.get("id") is not None]
            if matched_ids:
                by_id = {
                    t.id: t
                    for t in db.query(Transaction).filter(Transaction.id.in_(matched_ids)).all()
                }
                for matched in matched_existing:
                    existing_row = by_id.get(matched.get("id"))
                    if existing_row is not None:
                        existing_row.category = matched["category"]
                        existing_row.transfer_pair_id = matched["transfer_pair_id"]

        for tx in new_txs:
            db.add(Transaction(
                date=date.fromisoformat(tx["date"]),
                amount=tx["amount"],
                merchant=tx["merchant"],
                category=tx.get("category", "Other"),
                account_id=tx.get("account_id"),
                source=DataSource.WEALTHSIMPLE,
                currency=tx.get("currency", "CAD"),
                hash=tx["hash"],
                sequence=tx.get("sequence", 0),
                description=tx.get("description"),
                memo=tx.get("memo"),
                pending=bool(tx.get("pending", False)),
                provider_tx_id=tx.get("provider_tx_id"),
                transfer_pair_id=tx.get("transfer_pair_id"),
                category_reason=tx.get("category_reason") or "import",
            ))

        db.commit()
        return {
            "type": "activity",
            "imported": len(new_txs),
            "skipped": skipped,
            "skipped_reasons": {"duplicate": skipped} if skipped else {},
            "duplicates_skipped": skipped,
            "transfers_marked": transfers_marked,
            "accounts_linked": len(account_cache),
        }

    else:
        raise HTTPException(status_code=400, detail="Could not detect Wealthsimple export type")


# ─── SimpleFin ───────────────────────────────────────────────────────

class SimpleFinSetup(BaseModel):
    setup_token: str


@router.post("/simplefin/setup")
async def simplefin_setup(req: SimpleFinSetup, db: Session = Depends(get_db)):
    try:
        access_url = await SimpleFinClient.exchange_setup_token(req.setup_token)
        row = db.query(AppConfig).filter(AppConfig.key == "simplefin_access_url").first()
        if row:
            row.value = encrypt_value(access_url)
        else:
            db.add(AppConfig(key="simplefin_access_url", value=encrypt_value(access_url)))
        db.commit()
        return {"status": "connected", "is_configured": True}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"SimpleFin setup failed: {str(e)}")

@router.get("/simplefin/status")
async def simplefin_status(db: Session = Depends(get_db)):
    access_url = _get_simplefin_access_url(db)
    return {
        "is_configured": bool(access_url),
        "source": "env" if settings.SIMPLEFIN_ACCESS_URL else ("database" if access_url else None),
    }

@router.post("/simplefin/sync")
async def simplefin_sync(db: Session = Depends(get_db)):
    access_url = _get_simplefin_access_url(db)
    if not access_url:
        raise HTTPException(status_code=400, detail="SimpleFin not configured. Connect SimpleFin or set LOONATIC_SIMPLEFIN_ACCESS_URL.")

    client = SimpleFinClient(access_url)
    sync_started_at = datetime.utcnow()
    start_date = date.today() - timedelta(days=90)
    try:
        raw_data = await client.fetch_accounts(start_date=start_date)
    except Exception as e:
        error = str(e)[:1000]
        for account in db.query(Account).filter(Account.source == DataSource.SIMPLEFIN).all():
            account.last_sync_at = sync_started_at
            account.last_sync_error = error
            account.stale_reason = _simplefin_stale_reason(
                account,
                today=date.today(),
                sync_error=error,
                account_present=bool(account.simplefin_account_present),
            )
        db.commit()
        raise HTTPException(status_code=502, detail=f"SimpleFin sync failed: {error}")

    # Sync accounts
    sf_accounts = client.normalize_accounts(raw_data)
    seen_external_ids = {acct["external_id"] for acct in sf_accounts}
    latest_tx_by_external_id = _latest_simplefin_transaction_dates(raw_data)
    account_map = {}  # external_id -> db account_id

    for account in db.query(Account).filter(Account.source == DataSource.SIMPLEFIN).all():
        account.last_sync_at = sync_started_at
        account.simplefin_account_present = account.external_id in seen_external_ids
        if not account.simplefin_account_present:
            account.stale_reason = "missing_from_simplefin_response"

    for acct in sf_accounts:
        inferred = acct.get("account_type", "other")
        try:
            acct_type = AccountType(inferred)
        except ValueError:
            acct_type = AccountType.OTHER
        existing = db.query(Account).filter(Account.external_id == acct["external_id"]).first()
        if existing:
            existing.balance = acct["balance"]
            existing.available_balance = acct.get("available_balance")
            existing.balance_date = acct.get("balance_date")
            existing.last_sync_at = sync_started_at
            existing.last_successful_balance_date = acct.get("balance_date")
            existing.last_successful_transaction_date = latest_tx_by_external_id.get(acct["external_id"])
            existing.last_sync_error = None
            existing.simplefin_account_present = True
            existing.stale_reason = _simplefin_stale_reason(existing, today=date.today())
            # Only backfill type if it was the default chequing (i.e. previously imported with hardcoded type)
            if existing.account_type == AccountType.CHEQUING and acct_type != AccountType.CHEQUING:
                existing.account_type = acct_type
            account_map[acct["external_id"]] = existing.id
        else:
            new_acct = Account(
                institution=acct["institution"],
                name=acct["name"],
                account_type=acct_type,
                currency=acct["currency"],
                balance=acct["balance"],
                available_balance=acct.get("available_balance"),
                balance_date=acct.get("balance_date"),
                source=DataSource.SIMPLEFIN,
                external_id=acct["external_id"],
                last_sync_at=sync_started_at,
                last_successful_balance_date=acct.get("balance_date"),
                last_successful_transaction_date=latest_tx_by_external_id.get(acct["external_id"]),
                last_sync_error=None,
                simplefin_account_present=True,
            )
            new_acct.stale_reason = _simplefin_stale_reason(new_acct, today=date.today())
            db.add(new_acct)
            db.flush()
            account_map[acct["external_id"]] = new_acct.id

    # Sync transactions
    sf_transactions = client.normalize_transactions(raw_data)
    for tx in sf_transactions:
        tx["account_id"] = account_map.get(tx.pop("external_account_id", ""))

    categorize_transactions(sf_transactions, db)
    new_txs, skipped = dedup_transactions(sf_transactions, db)

    # Detect internal transfers — also match against recent committed transactions
    # (SimpleFIN syncs are incremental; the counterpart may already be in the DB)
    lookback = date.today() - timedelta(days=5)
    recent_committed = [
        {
            "id": t.id,
            "amount": t.amount,
            "date": t.date.isoformat(),
            "account_id": t.account_id,
            "category": t.category,
            "transfer_pair_id": getattr(t, "transfer_pair_id", None),
        }
        for t in db.query(Transaction)
        .filter(Transaction.date >= lookback, Transaction.category != "Transfer")
        .all()
    ]
    matched_existing: list[dict] = []
    transfers_marked = detect_internal_transfers(
        new_txs, existing_txs=recent_committed, matched_existing=matched_existing
    )
    # Apply matched existing legs in the same transaction as the inserts below.
    if matched_existing:
        matched_ids = [m["id"] for m in matched_existing if m.get("id") is not None]
        if matched_ids:
            by_id = {
                t.id: t
                for t in db.query(Transaction).filter(Transaction.id.in_(matched_ids)).all()
            }
            for matched in matched_existing:
                existing_row = by_id.get(matched.get("id"))
                if existing_row is not None:
                    existing_row.category = matched["category"]
                    existing_row.transfer_pair_id = matched["transfer_pair_id"]

    for tx in new_txs:
        db.add(Transaction(
            date=date.fromisoformat(tx["date"]),
            amount=tx["amount"],
            merchant=tx["merchant"],
            category=tx.get("category", "Other"),
            account_id=tx.get("account_id"),
            source=DataSource.SIMPLEFIN,
            currency=tx.get("currency", "CAD"),
            hash=tx["hash"],
            sequence=tx.get("sequence", 0),
            description=tx.get("description"),
            memo=tx.get("memo"),
            pending=tx.get("pending", False),
            provider_tx_id=tx.get("provider_tx_id"),
            transfer_pair_id=tx.get("transfer_pair_id"),
        ))

    db.commit()

    return {
        "accounts_synced": len(sf_accounts),
        "imported": len(new_txs),
        "skipped": skipped,
        "stale_accounts": [
            {
                "id": account.id,
                "name": account.name,
                "institution": account.institution,
                "stale_reason": account.stale_reason,
                "last_sync_error": account.last_sync_error,
                "simplefin_account_present": bool(account.simplefin_account_present),
            }
            for account in db.query(Account)
            .filter(Account.source == DataSource.SIMPLEFIN, Account.stale_reason.isnot(None))
            .order_by(Account.institution, Account.name)
            .all()
        ],
    }


def _get_simplefin_access_url(db: Session) -> str:
    if settings.SIMPLEFIN_ACCESS_URL:
        return settings.SIMPLEFIN_ACCESS_URL
    row = db.query(AppConfig).filter(AppConfig.key == "simplefin_access_url").first()
    if not row:
        return ""
    return decrypt_value(row.value) or ""


def _latest_simplefin_transaction_dates(raw_data: dict) -> dict[str, date]:
    latest: dict[str, date] = {}
    for account in raw_data.get("accounts", []):
        external_id = account.get("id", "")
        for tx in account.get("transactions", []):
            posted = tx.get("posted", 0) or tx.get("transacted_at", 0)
            if not posted:
                continue
            tx_date = datetime.fromtimestamp(posted).date()
            if external_id and (external_id not in latest or tx_date > latest[external_id]):
                latest[external_id] = tx_date
    return latest


def _simplefin_stale_reason(
    account: Account,
    today: date,
    sync_error: str | None = None,
    account_present: bool = True,
) -> str | None:
    if sync_error:
        lowered = sync_error.lower()
        if any(token in lowered for token in ("401", "403", "unauthorized", "forbidden", "auth")):
            return "simplefin_auth_error"
        return "simplefin_sync_error"
    if not account_present:
        return "missing_from_simplefin_response"

    if not account.last_sync_at:
        return "never_synced"
    if (today - account.last_sync_at.date()).days >= settings.SIMPLEFIN_STALE_DAYS:
        return "simplefin_sync_stale"
    return None
