"""Dashboard API router — pre-computed KPIs and breakdowns."""
from collections import defaultdict
from datetime import date, timedelta
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.db.models import Transaction, Account, Holding, Snapshot
from backend.ingestion.fx import convert, get_rate_info_sync
from backend.reporting import budget_transaction_query, cash_flow, detect_recurring
from backend.routers.holdings import latest_holdings

router = APIRouter()


@router.get("")
def get_dashboard(
    days: int = Query(30, ge=1, le=3650),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    cutoff = start_date or (date.today() - timedelta(days=days))
    period_end = end_date or date.today()
    window_days = max(1, (period_end - cutoff).days + 1)
    prev_cutoff = cutoff - timedelta(days=window_days)

    # Current and previous periods share the reporting definition.
    current = cash_flow(db, cutoff, period_end)
    previous = cash_flow(db, prev_cutoff, cutoff - timedelta(days=1))
    txs = current.transactions

    income = current.income
    expenses = current.spending
    prev_income = previous.income
    prev_expenses = previous.spending
    transfer_count = current.transfer_count

    savings_rate = ((income - expenses) / income * 100) if income > 0 else 0

    # Account balance only. Holdings are reported separately to avoid double-counting
    # investment accounts that already sync as SimpleFIN account balances.
    accounts = db.query(Account).all()
    holdings = latest_holdings(db)
    total_accounts = sum(a.balance for a in accounts)
    fx_cache: dict[str, float] = {}
    total_holdings = 0.0
    for h in holdings:
        ccy = (h.currency or "CAD").upper()
        if ccy == "CAD":
            total_holdings += h.market_value
        else:
            if ccy not in fx_cache:
                fx_cache[ccy] = get_rate_info_sync(ccy, "CAD", db=db)["rate"]
            total_holdings += convert(h.market_value, ccy, fx_cache[ccy])

    prev_category_spending = {
        cat: data["amount"] for cat, data in previous.category_totals.items()
    }

    spending_breakdown = []
    for cat, data in sorted(current.category_totals.items(), key=lambda x: -x[1]["amount"]):
        prev_amount = prev_category_spending.get(cat, 0)
        delta_pct = ((data["amount"] - prev_amount) / prev_amount * 100) if prev_amount > 0 else 0
        spending_breakdown.append({
            "category": cat,
            "amount": round(data["amount"], 2),
            "count": data["count"],
            "pct_of_total": round(data["amount"] / expenses * 100, 1) if expenses > 0 else 0,
            "delta_pct": round(delta_pct, 1),
        })

    top_merchants = [
        {"merchant": m, "amount": round(d["amount"], 2), "count": d["count"]}
        for m, d in sorted(current.merchant_totals.items(), key=lambda x: -x[1]["amount"])[:10]
    ]

    daily_spending = current.daily_spending

    return {
        "period_days": window_days,
        "start_date": cutoff.isoformat(),
        "end_date": period_end.isoformat(),
        "kpis": {
            "income": round(income, 2),
            "expenses": round(expenses, 2),
            "savings_rate": round(savings_rate, 1),
            "net_worth": round(total_accounts, 2),
            "account_balance": round(total_accounts, 2),
            "holdings_market_value": round(total_holdings, 2),
            "net_worth_source": "accounts_only",
            "income_delta_pct": round(((income - prev_income) / prev_income * 100) if prev_income > 0 else 0, 1),
            "expenses_delta_pct": round(((expenses - prev_expenses) / prev_expenses * 100) if prev_expenses > 0 else 0, 1),
        },
        "spending_breakdown": spending_breakdown,
        "top_merchants": top_merchants,
        "daily_spending": dict(sorted(daily_spending.items())),
        "account_count": len(accounts),
        "transaction_count": len(txs),
        "transfer_count": transfer_count,
    }


# ─── Net worth over time ─────────────────────────────────────────────

_PERIOD_DAYS = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "ALL": 3650}


@router.get("/net-worth")
def get_net_worth(
    period: str = Query("1Y"),
    db: Session = Depends(get_db),
):
    """
    Returns a date series of net worth.

    Prefers Snapshot table when populated. Otherwise synthesizes a series
    from current Account balances + sum of Holdings by walking backward
    through Transaction history (running balance of cash-affecting txns).
    """
    days = _PERIOD_DAYS.get(period.upper(), 366)
    cutoff = date.today() - timedelta(days=days)

    # Prefer real snapshots if present
    snaps = (
        db.query(Snapshot)
        .filter(Snapshot.date >= cutoff)
        .order_by(Snapshot.date.asc())
        .all()
    )
    if snaps:
        return {
            "source": "snapshot",
            "period": period,
            "series": [{"date": s.date.isoformat(), "amount": round(s.net_worth, 2)} for s in snaps],
        }

    # Synthesize from current balances + transaction history
    accounts = db.query(Account).all()
    current = sum(a.balance for a in accounts)

    txs = (
        budget_transaction_query(db)
        .filter(Transaction.date >= cutoff)
        .order_by(Transaction.date.asc())
        .all()
    )

    # Running balance by walking backward: value(yesterday) = value(today) - today's txns
    # Pre-aggregate daily net-change
    daily_change: dict[date, float] = defaultdict(float)
    for tx in txs:
        daily_change[tx.date] += tx.amount

    today = date.today()
    series = []
    running = current
    day = today
    # Emit series from cutoff → today. Walk forward from cutoff using computed historical values.
    # First compute the value at cutoff by walking backward through daily_change from today.
    history_values: dict[date, float] = {today: current}
    d = today
    while d > cutoff:
        prev = d - timedelta(days=1)
        # value at prev = value at d - (txns that happened on d)
        history_values[prev] = history_values[d] - daily_change.get(d, 0.0)
        d = prev

    # Now emit sparsely — weekly for long periods, daily for short
    step = 1 if days <= 92 else 7
    d = cutoff
    while d <= today:
        series.append({"date": d.isoformat(), "amount": round(history_values.get(d, current), 2)})
        d += timedelta(days=step)

    # Ensure today is always the last point
    if series and series[-1]["date"] != today.isoformat():
        series.append({"date": today.isoformat(), "amount": round(current, 2)})

    return {"source": "synthetic", "period": period, "series": series}


# ─── Cash flow forecast ──────────────────────────────────────────────


def _recurring_rows(txs):
    series = detect_recurring(txs, as_of=date.today())
    return [
        {
            "merchant": s.merchant,
            "avg_amount": s.avg_amount,
            "cadence_days": s.cadence_days,
            "count": s.count,
            "last_seen": s.last_seen.isoformat(),
            "next_estimated": s.next_estimated.isoformat(),
        }
        for s in series
    ]


@router.get("/cashflow-forecast")
def get_cashflow_forecast(
    months: int = Query(3, ge=1, le=12),
    db: Session = Depends(get_db),
):
    lookback = date.today() - timedelta(days=180)
    txs = budget_transaction_query(db).filter(Transaction.date >= lookback).all()
    recurring = _recurring_rows(txs)

    today = date.today()
    # Project forward for N months
    projected = []
    for m in range(1, months + 1):
        # Period end = today + m*30 days
        period_start = today + timedelta(days=(m - 1) * 30)
        period_end = today + timedelta(days=m * 30)
        label = period_end.strftime("%b %Y")

        proj_in = 0.0
        proj_out = 0.0
        for r in recurring:
            # How many times will this recurring fire in the window?
            cadence = r["cadence_days"]
            # Approximate: 30 / cadence occurrences per month
            occurrences = max(1, round(30 / cadence)) if cadence <= 30 else 0
            if cadence > 30:
                # Bi-monthly or quarterly — fire on alternating months
                occurrences = 1 if m % max(1, round(cadence / 30)) == 0 else 0
            amt = r["avg_amount"] * occurrences
            if amt >= 0:
                proj_in += amt
            else:
                proj_out += abs(amt)

        projected.append({
            "month": period_end.strftime("%Y-%m"),
            "label": label,
            "projected_in": round(proj_in, 2),
            "projected_out": round(proj_out, 2),
            "net": round(proj_in - proj_out, 2),
        })

    return {
        "months": projected,
        "detected_count": len(recurring),
        "recurring": recurring[:30],
    }
