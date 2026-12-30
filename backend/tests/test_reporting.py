"""Shared cash-flow definition and recurring detection (ln-06)."""
import json
from datetime import date, timedelta

from backend.ai.briefings import build_transaction_briefing_context
from backend.ai.tools import execute_tool
from backend.db.models import Account, AccountType, DataSource, Transaction
from backend.reporting import cash_flow, detect_recurring


def _account(db, name, account_type=AccountType.CHEQUING, on_budget=True):
    account = Account(
        institution="Test Bank",
        name=name,
        account_type=account_type,
        currency="CAD",
        balance=100,
        on_budget=on_budget,
        source=DataSource.SIMPLEFIN,
        external_id=name,
    )
    db.add(account)
    db.flush()
    return account


def _tx(db, account_id, amount, merchant, category="Dining", tx_date=None,
        pending=False, split_parent=False, sequence=0):
    tx_date = tx_date or date.today()
    tx = Transaction(
        date=tx_date,
        amount=amount,
        merchant=merchant,
        normalized_merchant=merchant,
        category=category,
        account_id=account_id,
        source=DataSource.SIMPLEFIN,
        currency="CAD",
        hash=Transaction.compute_hash(tx_date, amount, merchant, account_id, sequence),
        sequence=sequence,
        pending=pending,
        split_parent=split_parent,
    )
    db.add(tx)
    db.flush()
    return tx


def _four_row_fixture(db, sequence_start=0):
    """$10 on-budget purchase, two opposite $100 Transfers, $25 off-budget."""
    chequing = _account(db, "Chequing")
    savings = _account(db, "Savings", AccountType.SAVINGS)
    off_budget = _account(db, "Off Budget", on_budget=False)
    _tx(db, chequing.id, -10.00, "Cafe", sequence=sequence_start)
    _tx(db, chequing.id, -100.00, "Move money", category="Transfer", sequence=sequence_start + 1)
    _tx(db, savings.id, 100.00, "Move money", category="Transfer", sequence=sequence_start + 2)
    _tx(db, off_budget.id, -25.00, "Cafe", sequence=sequence_start + 3)
    db.commit()
    return chequing, savings, off_budget


def test_four_row_fixture_agrees_across_dashboard_briefing_and_tool(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    _four_row_fixture(db)
    today = date.today()

    flow = cash_flow(db, today, today)
    assert flow.spending == 10.00
    assert flow.income == 0.0
    assert flow.net == -10.00
    assert flow.transfer_count == 2
    # Off-budget purchase is excluded from cash flow but untouched in the
    # ledger itself (explicit browsing still sees it). Checked via the
    # transactions list endpoint below.

    dashboard = client.get("/api/dashboard?days=1").json()
    assert dashboard["kpis"]["expenses"] == 10.00
    assert dashboard["kpis"]["income"] == 0.00
    assert dashboard["kpis"]["income"] - dashboard["kpis"]["expenses"] == -10.00
    assert dashboard["transfer_count"] == 2

    context = build_transaction_briefing_context(db, period="daily", end_date=today)
    assert context["totals"]["expenses"] == 10.00
    assert context["totals"]["income"] == 0.00
    assert context["totals"]["net_cash_flow"] == -10.00

    tool = json.loads(execute_tool("query_spending", {"days": 1}, db))
    assert tool["total"] == 10.00
    assert tool["breakdown"] == {"Dining": 10.00}

    # Explicit transfer browsing in the tool still works.
    transfers = json.loads(execute_tool(
        "query_spending", {"days": 1, "category": "Transfer"}, db
    ))
    assert transfers["total"] == 100.00

    # Explicit off-budget browsing: the ledger list still returns the
    # off-budget purchase (it is only excluded from cash-flow totals).
    ledger = client.get("/api/transactions?days=1&include_off_budget=true").json()
    merchants = [tx["merchant"] for tx in ledger["transactions"]]
    assert merchants.count("Cafe") == 2


def test_cash_flow_split_parent_investment_and_pending_treatment(db):
    chequing = _account(db, "Chequing")
    tfsa = _account(db, "TFSA", AccountType.TFSA)
    today = date.today()

    # Split: parent excluded, children counted once.
    parent = _tx(db, chequing.id, -60.00, "Store", tx_date=today, split_parent=True, sequence=1)
    _tx(db, chequing.id, -35.00, "Store", category="Groceries", tx_date=today, sequence=2)
    _tx(db, chequing.id, -25.00, "Store", category="Dining", tx_date=today, sequence=3)
    # Investment account purchase on that account: excluded entirely.
    _tx(db, tfsa.id, -500.00, "Buy XEQT", category="Shopping", tx_date=today, sequence=4)
    # Pending purchase: included (decision flagged in PR), reported separately.
    _tx(db, chequing.id, -5.00, "Pending Cafe", tx_date=today, pending=True, sequence=5)
    db.commit()

    flow = cash_flow(db, today, today)
    assert flow.spending == 65.00
    assert flow.income == 0.0
    assert flow.net == -65.00
    assert flow.pending_spending == 5.00
    assert flow.pending_count == 1
    assert parent.id not in {tx.id for tx in flow.transactions}
    assert flow.category_totals["Groceries"]["amount"] == 35.00


def test_search_transactions_finds_off_budget_rows(db):
    """Regression (review round 1): chat search must not silently lose
    off-budget accounts — it is browsing, not a spending total."""
    off_budget_card = _account(
        db, "Off Budget Card", AccountType.CREDIT_CARD, on_budget=False
    )
    on_budget = _account(db, "Chequing")
    tfsa = _account(db, "TFSA", AccountType.TFSA)
    _tx(db, off_budget_card.id, -42.00, "Cafe Nero", sequence=1)
    _tx(db, on_budget.id, -10.00, "Cafe Nero", sequence=2)
    _tx(db, tfsa.id, -99.00, "Cafe Nero", sequence=3)
    db.commit()

    found = json.loads(execute_tool("search_transactions", {"merchant": "Cafe Nero"}, db))
    amounts = sorted(tx["amount"] for tx in found["transactions"])
    # Off-budget (-42) and on-budget (-10) found; investment row (-99) excluded as on base.
    assert found["count"] == 2
    assert amounts == [-42.00, -10.00]

    on_budget_only = json.loads(execute_tool(
        "search_transactions", {"merchant": "Cafe Nero", "include_off_budget": False}, db
    ))
    assert on_budget_only["count"] == 1
    assert on_budget_only["transactions"][0]["amount"] == -10.00


def test_dashboard_forecast_projects_recurring_inflow(db, client, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    chequing = _account(db, "Chequing")
    today = date.today()
    for index, days_ago in enumerate((90, 60, 30)):
        _tx(db, chequing.id, 2000.00, "Payroll", category="Income",
            tx_date=today - timedelta(days=days_ago), sequence=index)
    db.commit()

    forecast = client.get("/api/dashboard/cashflow-forecast?months=1").json()
    payroll = [r for r in forecast["recurring"] if r["merchant"] == "payroll"]
    assert len(payroll) == 1
    assert payroll[0]["avg_amount"] == 2000.00
    assert forecast["months"][0]["projected_in"] == 2000.00
    assert forecast["months"][0]["projected_out"] == 0.00


def _bill(tx_date, amount=-50.00, merchant="Hydro One", category="Utilities"):
    return Transaction(
        date=tx_date, amount=amount, merchant=merchant,
        normalized_merchant=merchant, category=category,
        currency="CAD", pending=False, split_parent=False,
    )


def test_detect_recurring_three_monthly_bills_plus_transfer_same_merchant():
    rows = [
        _bill(date(2026, 1, 15)),
        _bill(date(2026, 2, 15)),
        _bill(date(2026, 3, 15)),
        # Same merchant name, transfer category, different amount/date:
        # must not suppress or join the bill series.
        _bill(date(2026, 2, 1), amount=-999.00, category="Transfer"),
    ]
    series = detect_recurring(rows, as_of=date(2026, 3, 15))
    assert len(series) == 1
    bill = series[0]
    assert bill.merchant == "hydro one"
    assert bill.count == 3
    assert bill.avg_amount == -50.00
    assert 28 <= bill.cadence_days <= 31
    assert bill.next_estimated == bill.last_seen + timedelta(days=bill.cadence_days)
    assert bill.is_outflow


def test_recurring_endpoint_and_dashboard_forecast_see_bills_not_transfer(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    chequing = _account(db, "Chequing")
    today = date.today()
    for index, days_ago in enumerate((90, 60, 30)):
        _tx(db, chequing.id, -50.00, "Hydro One", category="Utilities",
            tx_date=today - timedelta(days=days_ago), sequence=index)
    # Transfer sharing the merchant name must not drop the series.
    _tx(db, chequing.id, -50.00, "Hydro One", category="Transfer",
        tx_date=today - timedelta(days=45), sequence=10)
    db.commit()

    recurring = client.get("/api/transactions/recurring").json()
    rows = [r for r in recurring["recurring"] if r["merchant"] == "hydro one"]
    assert len(rows) == 1
    assert rows[0]["count"] == 3
    assert rows[0]["avg_amount"] == 50.00

    forecast = client.get("/api/dashboard/cashflow-forecast?months=1").json()
    merchants = [r["merchant"] for r in forecast["recurring"]]
    assert "hydro one" in merchants
    hydro = next(r for r in forecast["recurring"] if r["merchant"] == "hydro one")
    assert hydro["count"] == 3
    assert hydro["avg_amount"] == -50.00


def test_briefing_recurring_activity_uses_shared_detection(db):
    chequing = _account(db, "Chequing")
    end = date(2026, 4, 25)
    for index, tx_date in enumerate([date(2026, 2, 4), date(2026, 3, 6), date(2026, 4, 25)]):
        _tx(db, chequing.id, -80.00, "Insurance Co", category="Insurance",
            tx_date=tx_date, sequence=index)
    _tx(db, chequing.id, -80.00, "Insurance Co", category="Transfer",
        tx_date=date(2026, 3, 20), sequence=10)
    db.commit()

    context = build_transaction_briefing_context(db, period="weekly", end_date=end)
    seen = [r["merchant"] for r in context["recurring_activity"]["seen_this_period"]]
    assert "Insurance Co" in seen
