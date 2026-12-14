"""Holdings API router — positions, allocation, snapshot history, and diffs."""
from collections import defaultdict
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from backend.db.database import get_db
from backend.db.models import Holding, Account
from backend.ingestion.fx import convert, get_rate_info_sync

router = APIRouter()


def latest_holdings(db: Session) -> list[Holding]:
    """Holdings from the most recent snapshot date.

    Holdings history is kept per as_of_date, so summing every row would count
    each position once per imported snapshot.
    """
    latest = db.query(func.max(Holding.as_of_date)).scalar()
    if latest is None:
        return []
    return db.query(Holding).filter(Holding.as_of_date == latest).all()


def _resolve_fx_map(currencies: set[str], db: Session) -> dict[str, dict]:
    fx_map: dict[str, dict] = {}
    for ccy in sorted(currencies):
        code = (ccy or "CAD").upper()
        if code == "CAD":
            continue
        fx_map[code] = get_rate_info_sync(code, "CAD", db=db)
    return fx_map


def _to_cad(amount: float, currency: str | None, fx_map: dict[str, dict]) -> float:
    code = (currency or "CAD").upper()
    if code == "CAD":
        return float(amount or 0.0)
    rate = fx_map.get(code, {}).get("rate", 1.0)
    return convert(float(amount or 0.0), code, rate)


def _fx_payload(fx_map: dict[str, dict]) -> dict[str, dict]:
    return {f"{ccy}_CAD": info for ccy, info in fx_map.items()}


@router.get("/dates")
def list_snapshot_dates(db: Session = Depends(get_db)):
    """Distinct as_of_date values in the Holdings table, newest first."""
    rows = (
        db.query(Holding.as_of_date, func.count(Holding.id))
        .group_by(Holding.as_of_date)
        .order_by(Holding.as_of_date.desc())
        .all()
    )
    dates = [
        {"date": d.isoformat() if d else None, "count": c}
        for d, c in rows if d is not None
    ]
    return {"dates": dates, "count": len(dates)}


@router.get("/history")
def holdings_history(
    account_id: int | None = Query(None, description="Optional account filter"),
    db: Session = Depends(get_db),
):
    """Portfolio book value, market value, and unrealized P/L across every snapshot date."""
    query = db.query(Holding).filter(Holding.as_of_date.isnot(None))
    if account_id is not None:
        query = query.filter(Holding.account_id == account_id)
    rows = query.order_by(Holding.as_of_date.asc()).all()

    currencies = {(h.currency or "CAD").upper() for h in rows}
    fx_map = _resolve_fx_map(currencies, db)

    by_date: dict[date, list[Holding]] = defaultdict(list)
    for h in rows:
        by_date[h.as_of_date].append(h)

    series = []
    for snap_date in sorted(by_date.keys()):
        items = by_date[snap_date]
        ccy_buckets: dict[str, dict] = {}
        acct_ids = set()
        book_cad = 0.0
        market_cad = 0.0

        for h in items:
            if h.account_id:
                acct_ids.add(h.account_id)
            ccy = (h.currency or "CAD").upper()
            b = ccy_buckets.setdefault(ccy, {"count": 0, "book_value": 0.0, "market_value": 0.0})
            b["count"] += 1
            b["book_value"] += h.book_value
            b["market_value"] += h.market_value
            book_cad += _to_cad(h.book_value, ccy, fx_map)
            market_cad += _to_cad(h.market_value, ccy, fx_map)

        for ccy, b in ccy_buckets.items():
            gain = b["market_value"] - b["book_value"]
            b["book_value"] = round(b["book_value"], 2)
            b["market_value"] = round(b["market_value"], 2)
            b["gain_loss"] = round(gain, 2)
            b["gain_pct"] = round((gain / b["book_value"] * 100), 2) if b["book_value"] else 0.0

        gain_cad = market_cad - book_cad
        series.append({
            "date": snap_date.isoformat(),
            "positions": len(items),
            "accounts": len(acct_ids),
            "book_value_cad": round(book_cad, 2),
            "market_value_cad": round(market_cad, 2),
            "gain_loss_cad": round(gain_cad, 2),
            "gain_pct": round((gain_cad / book_cad * 100), 2) if book_cad else 0.0,
            "by_currency": ccy_buckets,
        })

    summary = None
    if series:
        first, last = series[0], series[-1]
        mkt_delta = round(last["market_value_cad"] - first["market_value_cad"], 2)
        book_delta = round(last["book_value_cad"] - first["book_value_cad"], 2)
        summary = {
            "start_date": first["date"],
            "end_date": last["date"],
            "snapshots": len(series),
            "start_market_cad": first["market_value_cad"],
            "end_market_cad": last["market_value_cad"],
            "market_delta_cad": mkt_delta,
            "market_delta_pct": round((mkt_delta / first["market_value_cad"] * 100), 2) if first["market_value_cad"] else 0.0,
            "book_delta_cad": book_delta,
            "gain_delta_cad": round(last["gain_loss_cad"] - first["gain_loss_cad"], 2),
        }

    return {
        "fx": _fx_payload(fx_map),
        "summary": summary,
        "series": series,
    }


@router.get("/diff")
def diff_holdings_snapshots(
    from_date: str | None = Query(None, description="Baseline YYYY-MM-DD snapshot date"),
    to_date: str | None = Query(None, description="Target YYYY-MM-DD snapshot date"),
    account_id: int | None = Query(None, description="Optional account filter"),
    group_by: str = Query("ticker", description="'ticker' or 'account_ticker'"),
    db: Session = Depends(get_db),
):
    """Compare two holdings snapshots to surface added, exited, and changed positions."""
    avail_dates = [
        row[0]
        for row in (
            db.query(Holding.as_of_date)
            .filter(Holding.as_of_date.isnot(None))
            .distinct()
            .order_by(Holding.as_of_date.desc())
            .all()
        )
    ]
    if len(avail_dates) < 2:
        return {
            "from_date": avail_dates[0].isoformat() if avail_dates else None,
            "to_date": avail_dates[0].isoformat() if avail_dates else None,
            "fx": {},
            "summary": None,
            "changes": [],
        }

    def _parse_date(raw: str | None, default_dt: date) -> date:
        if not raw:
            return default_dt
        try:
            return date.fromisoformat(raw)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid date: {raw}")

    d_to = _parse_date(to_date, avail_dates[0])
    d_from = _parse_date(from_date, avail_dates[1])

    q_from = db.query(Holding).filter(Holding.as_of_date == d_from)
    q_to = db.query(Holding).filter(Holding.as_of_date == d_to)
    if account_id is not None:
        q_from = q_from.filter(Holding.account_id == account_id)
        q_to = q_to.filter(Holding.account_id == account_id)

    from_rows = q_from.all()
    to_rows = q_to.all()

    acct_ids = {h.account_id for h in [*from_rows, *to_rows] if h.account_id}
    accts_by_id = {
        a.id: a for a in db.query(Account).filter(Account.id.in_(acct_ids)).all()
    } if acct_ids else {}

    currencies = {(h.currency or "CAD").upper() for h in [*from_rows, *to_rows]}
    fx_map = _resolve_fx_map(currencies, db)

    by_account_mode = group_by == "account_ticker"

    def _aggregate(rows: list[Holding]) -> dict[tuple, dict]:
        buckets: dict[tuple, dict] = {}
        for h in rows:
            ccy = (h.currency or "CAD").upper()
            ident = (h.ticker or h.asset_name or "UNKNOWN").upper()
            key = (h.account_id or 0, ident, ccy) if by_account_mode else (ident, ccy)
            b = buckets.setdefault(key, {
                "ticker": h.ticker or "—",
                "asset_name": h.asset_name or "",
                "currency": ccy,
                "account_id": h.account_id if by_account_mode else None,
                "account_ids": set(),
                "quantity": 0.0,
                "book_value": 0.0,
                "market_value": 0.0,
            })
            if h.account_id:
                b["account_ids"].add(h.account_id)
            if not b["asset_name"] and h.asset_name:
                b["asset_name"] = h.asset_name
            b["quantity"] += float(h.quantity or 0.0)
            b["book_value"] += float(h.book_value or 0.0)
            b["market_value"] += float(h.market_value or 0.0)
        return buckets

    agg_from = _aggregate(from_rows)
    agg_to = _aggregate(to_rows)
    all_keys = set(agg_from.keys()) | set(agg_to.keys())

    changes = []
    added_count = removed_count = increased_count = decreased_count = unchanged_count = 0
    from_market_cad = to_market_cad = from_book_cad = to_book_cad = 0.0

    for key in all_keys:
        a = agg_from.get(key)
        b = agg_to.get(key)
        ref = b or a
        ccy = ref["currency"]
        f_qty = a["quantity"] if a else 0.0
        t_qty = b["quantity"] if b else 0.0
        f_book = a["book_value"] if a else 0.0
        t_book = b["book_value"] if b else 0.0
        f_mkt = a["market_value"] if a else 0.0
        t_mkt = b["market_value"] if b else 0.0

        from_market_cad += _to_cad(f_mkt, ccy, fx_map)
        to_market_cad += _to_cad(t_mkt, ccy, fx_map)
        from_book_cad += _to_cad(f_book, ccy, fx_map)
        to_book_cad += _to_cad(t_book, ccy, fx_map)

        qty_delta = t_qty - f_qty
        book_delta = t_book - f_book
        mkt_delta = t_mkt - f_mkt
        mkt_delta_cad = _to_cad(mkt_delta, ccy, fx_map)

        if a is None:
            status = "added"
            added_count += 1
        elif b is None:
            status = "removed"
            removed_count += 1
        elif abs(qty_delta) < 1e-6 and abs(mkt_delta) < 0.01:
            status = "unchanged"
            unchanged_count += 1
            continue
        elif mkt_delta >= 0:
            status = "increased"
            increased_count += 1
        else:
            status = "decreased"
            decreased_count += 1

        acct_ids_union = (a["account_ids"] if a else set()) | (b["account_ids"] if b else set())
        acct_id = ref["account_id"] if by_account_mode else (next(iter(acct_ids_union)) if len(acct_ids_union) == 1 else None)
        acct_obj = accts_by_id.get(acct_id) if acct_id else None

        changes.append({
            "status": status,
            "ticker": ref["ticker"],
            "asset_name": ref["asset_name"],
            "currency": ccy,
            "account_id": acct_id,
            "account_name": acct_obj.name if acct_obj else (f"{len(acct_ids_union)} accounts" if len(acct_ids_union) > 1 else None),
            "account_type": acct_obj.account_type.value if acct_obj and acct_obj.account_type else None,
            "from_quantity": round(f_qty, 4),
            "to_quantity": round(t_qty, 4),
            "quantity_delta": round(qty_delta, 4),
            "from_book": round(f_book, 2),
            "to_book": round(t_book, 2),
            "book_delta": round(book_delta, 2),
            "from_market": round(f_mkt, 2),
            "to_market": round(t_mkt, 2),
            "market_delta": round(mkt_delta, 2),
            "market_delta_cad": round(mkt_delta_cad, 2),
            "market_delta_pct": round((mkt_delta / f_mkt * 100), 2) if f_mkt else None,
        })

    changes.sort(key=lambda r: abs(r["market_delta_cad"]), reverse=True)
    total_mkt_delta = round(to_market_cad - from_market_cad, 2)
    total_book_delta = round(to_book_cad - from_book_cad, 2)

    return {
        "from_date": d_from.isoformat(),
        "to_date": d_to.isoformat(),
        "group_by": "account_ticker" if by_account_mode else "ticker",
        "fx": _fx_payload(fx_map),
        "summary": {
            "from_market_cad": round(from_market_cad, 2),
            "to_market_cad": round(to_market_cad, 2),
            "market_delta_cad": total_mkt_delta,
            "market_delta_pct": round((total_mkt_delta / from_market_cad * 100), 2) if from_market_cad else 0.0,
            "book_delta_cad": total_book_delta,
            "price_move_cad": round(total_mkt_delta - total_book_delta, 2),
            "added_count": added_count,
            "removed_count": removed_count,
            "increased_count": increased_count,
            "decreased_count": decreased_count,
            "unchanged_count": unchanged_count,
        },
        "changes": changes,
    }


@router.get("")
def list_holdings(
    as_of: str | None = Query(None, description="YYYY-MM-DD snapshot date; defaults to latest"),
    db: Session = Depends(get_db),
):
    # Pick effective snapshot date
    effective: date | None = None
    if as_of:
        try:
            effective = date.fromisoformat(as_of)
        except ValueError:
            effective = None

    if effective is None:
        latest = db.query(func.max(Holding.as_of_date)).scalar()
        effective = latest

    query = db.query(Holding)
    if effective is not None:
        query = query.filter(Holding.as_of_date == effective)
    holdings = query.all()

    # Resolve account metadata for grouping
    acct_ids = {h.account_id for h in holdings if h.account_id}
    accts_by_id = {
        a.id: a
        for a in db.query(Account).filter(Account.id.in_(acct_ids)).all()
    } if acct_ids else {}

    currencies = {(h.currency or "CAD").upper() for h in holdings}
    fx_map = _resolve_fx_map(currencies, db)

    total_book = sum(h.book_value for h in holdings)
    total_market = sum(h.market_value for h in holdings)

    by_currency: dict[str, dict] = {}
    by_type_map: dict[str, dict] = {}
    by_acct_map: dict[int | None, dict] = {}
    cad_book_total = 0.0
    cad_market_total = 0.0

    serialized = []
    for h in holdings:
        ccy = (h.currency or "CAD").upper()
        acct = accts_by_id.get(h.account_id)
        acct_type = acct.account_type.value if acct and acct.account_type else "other"
        acct_name = acct.name if acct else None

        book_cad = _to_cad(h.book_value, ccy, fx_map)
        market_cad = _to_cad(h.market_value, ccy, fx_map)
        cad_book_total += book_cad
        cad_market_total += market_cad

        bucket = by_currency.setdefault(ccy, {"count": 0, "book_value": 0.0, "market_value": 0.0})
        bucket["count"] += 1
        bucket["book_value"] += h.book_value
        bucket["market_value"] += h.market_value

        tb = by_type_map.setdefault(acct_type, {"account_type": acct_type, "count": 0, "book_value_cad": 0.0, "market_value_cad": 0.0})
        tb["count"] += 1
        tb["book_value_cad"] += book_cad
        tb["market_value_cad"] += market_cad

        ab = by_acct_map.setdefault(h.account_id, {
            "account_id": h.account_id,
            "account_name": acct_name or "Unassigned",
            "account_type": acct_type,
            "count": 0,
            "book_value_cad": 0.0,
            "market_value_cad": 0.0,
        })
        ab["count"] += 1
        ab["book_value_cad"] += book_cad
        ab["market_value_cad"] += market_cad

        serialized.append({
            "id": h.id,
            "ticker": h.ticker,
            "asset_name": h.asset_name,
            "quantity": h.quantity,
            "book_value": h.book_value,
            "market_value": h.market_value,
            "book_value_cad": round(book_cad, 2),
            "market_value_cad": round(market_cad, 2),
            "gain_loss": round(h.market_value - h.book_value, 2),
            "gain_pct": round((h.market_value - h.book_value) / h.book_value * 100, 2) if h.book_value else 0,
            "currency": h.currency,
            "as_of_date": h.as_of_date.isoformat() if h.as_of_date else None,
            "account_id": h.account_id,
            "account_name": acct_name,
            "account_type": acct_type if acct else None,
        })

    for ccy, bucket in by_currency.items():
        gain = bucket["market_value"] - bucket["book_value"]
        bucket["book_value"] = round(bucket["book_value"], 2)
        bucket["market_value"] = round(bucket["market_value"], 2)
        bucket["gain_loss"] = round(gain, 2)
        bucket["gain_pct"] = round((gain / bucket["book_value"] * 100), 2) if bucket["book_value"] else 0.0

    def _finalize_alloc(rows_iter):
        out = []
        for r in rows_iter:
            gain = r["market_value_cad"] - r["book_value_cad"]
            r["book_value_cad"] = round(r["book_value_cad"], 2)
            r["market_value_cad"] = round(r["market_value_cad"], 2)
            r["gain_loss_cad"] = round(gain, 2)
            r["gain_pct"] = round((gain / r["book_value_cad"] * 100), 2) if r["book_value_cad"] else 0.0
            r["share_pct"] = round((r["market_value_cad"] / cad_market_total * 100), 1) if cad_market_total > 0 else 0.0
            out.append(r)
        out.sort(key=lambda item: item["market_value_cad"], reverse=True)
        return out

    cad_gain_total = cad_market_total - cad_book_total

    return {
        "as_of": effective.isoformat() if effective else None,
        "total_book_value": round(total_book, 2),
        "total_market_value": round(total_market, 2),
        "total_gain_loss": round(total_market - total_book, 2),
        "fx": _fx_payload(fx_map),
        "cad_equivalent": {
            "book_value": round(cad_book_total, 2),
            "market_value": round(cad_market_total, 2),
            "gain_loss": round(cad_gain_total, 2),
            "gain_pct": round((cad_gain_total / cad_book_total * 100), 2) if cad_book_total else 0.0,
        },
        "by_currency": by_currency,
        "by_account_type": _finalize_alloc(by_type_map.values()),
        "by_account": _finalize_alloc(by_acct_map.values()),
        "holdings": serialized,
    }
