"""Stable response-shape assertions for ledger filters and exports."""

from datetime import date

from backend.config import settings
from backend.db.models import Account, AccountType, DataSource, Holding, Transaction


def test_ledger_shape_includes_filter_metadata(client, db, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    account = Account(
        institution="Manual",
        name="Cash",
        account_type=AccountType.CHEQUING,
        currency="CAD",
        source=DataSource.MANUAL,
    )
    db.add(account)
    db.flush()
    tx = Transaction(
        date=date(2026, 4, 28),
        amount=-4.5,
        merchant="Coffee",
        category="Dining",
        account_id=account.id,
        source=DataSource.MANUAL,
        currency="CAD",
        hash=Transaction.compute_hash(date(2026, 4, 28), -4.5, "Coffee", account.id),
        category_reason="manual",
    )
    db.add(tx)
    db.commit()
    response = client.get("/api/transactions?days=3650&category=Dining&source=manual&limit=10&offset=0")
    assert response.status_code == 200
    payload = response.json()
    assert {"total", "summary", "transactions"}.issubset(payload)
    assert payload["total"] == 1
    assert payload["summary"]["debit_total"] == 4.5
    assert payload["summary"]["credit_total"] == 0.0
    assert {
        "id", "date", "amount", "debit", "credit", "merchant", "description",
        "account_type", "account_on_budget", "category", "category_reason", "pending", "source",
    }.issubset(payload["transactions"][0])


def test_explicit_account_filter_includes_off_budget_and_flow_filter(client, db, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    off_budget = Account(
        institution="Wealthsimple",
        name="TFSA",
        account_type=AccountType.TFSA,
        currency="CAD",
        on_budget=False,
        source=DataSource.WEALTHSIMPLE,
    )
    db.add(off_budget)
    db.flush()
    db.add_all([
        Transaction(
            date=date(2026, 4, 28),
            amount=-500.0,
            merchant="BUY XEQT",
            description="Bought 10 shares",
            category="Other",
            account_id=off_budget.id,
            source=DataSource.WEALTHSIMPLE,
            currency="CAD",
            hash=Transaction.compute_hash(date(2026, 4, 28), -500.0, "BUY XEQT", off_budget.id),
        ),
        Transaction(
            date=date(2026, 4, 29),
            amount=25.0,
            merchant="DIV XEQT",
            category="Income",
            account_id=off_budget.id,
            source=DataSource.WEALTHSIMPLE,
            currency="CAD",
            hash=Transaction.compute_hash(date(2026, 4, 29), 25.0, "DIV XEQT", off_budget.id),
        ),
    ])
    db.commit()

    # Default "All" hides off-budget accounts
    default_list = client.get("/api/transactions?days=3650").json()
    assert default_list["total"] == 0

    # Picking the off-budget account explicitly shows its transactions immediately
    selected = client.get(f"/api/transactions?days=3650&account_id={off_budget.id}").json()
    assert selected["total"] == 2
    assert selected["summary"]["debit_total"] == 500.0
    assert selected["summary"]["credit_total"] == 25.0

    # Flow filter separates debits vs credits cleanly
    debits = client.get(f"/api/transactions?days=3650&account_id={off_budget.id}&flow=debit").json()
    assert debits["total"] == 1
    assert debits["transactions"][0]["debit"] == 500.0
    assert debits["transactions"][0]["credit"] is None

    credits = client.get(f"/api/transactions?days=3650&account_id={off_budget.id}&flow=credit").json()
    assert credits["total"] == 1
    assert credits["transactions"][0]["credit"] == 25.0
    assert credits["transactions"][0]["debit"] is None

    accts = client.get("/api/transactions/accounts").json()["accounts"]
    assert accts[0]["transaction_count"] == 2
    assert accts[0]["latest_transaction_date"] == "2026-04-29"
    assert accts[0]["holding_count"] == 0


def test_debit_credit_sort_keeps_empty_rows_last_and_currency_summary(client, db, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    acct = Account(
        institution="Wealthsimple",
        name="Chequing",
        account_type=AccountType.CHEQUING,
        currency="CAD",
        on_budget=True,
        source=DataSource.WEALTHSIMPLE,
    )
    db.add(acct)
    db.flush()
    db.add_all([
        Transaction(
            date=date(2026, 4, 28), amount=-10.0, merchant="Coffee", category="Dining",
            account_id=acct.id, source=DataSource.WEALTHSIMPLE, currency="CAD",
            hash=Transaction.compute_hash(date(2026, 4, 28), -10.0, "Coffee", acct.id),
        ),
        Transaction(
            date=date(2026, 4, 29), amount=-50.0, merchant="Grocery", category="Groceries",
            account_id=acct.id, source=DataSource.WEALTHSIMPLE, currency="CAD",
            hash=Transaction.compute_hash(date(2026, 4, 29), -50.0, "Grocery", acct.id),
        ),
        Transaction(
            date=date(2026, 4, 30), amount=20.0, merchant="Refund USD", category="Other",
            account_id=acct.id, source=DataSource.WEALTHSIMPLE, currency="USD",
            hash=Transaction.compute_hash(date(2026, 4, 30), 20.0, "Refund USD", acct.id),
        ),
    ])
    db.add(Holding(
        ticker="XEQT", asset_name="iShares Core Equity ETF", quantity=10.0,
        book_value=300.0, market_value=330.0, currency="CAD",
        as_of_date=date(2026, 4, 30), account_id=acct.id,
    ))
    db.commit()

    debit_asc = client.get("/api/transactions?days=3650&sort_by=debit&sort_dir=asc").json()
    assert [t["debit"] for t in debit_asc["transactions"]] == [10.0, 50.0, None]
    assert debit_asc["summary"]["by_currency"]["CAD"]["debit_total"] == 60.0
    assert debit_asc["summary"]["by_currency"]["USD"]["credit_total"] == 20.0

    credit_asc = client.get("/api/transactions?days=3650&sort_by=credit&sort_dir=asc").json()
    assert credit_asc["transactions"][0]["credit"] == 20.0
    assert credit_asc["transactions"][1]["credit"] is None

    accts = client.get("/api/transactions/accounts").json()["accounts"]
    assert accts[0]["holding_count"] == 1

    holdings_resp = client.get("/api/holdings").json()
    assert holdings_resp["by_currency"]["CAD"]["market_value"] == 330.0
    assert holdings_resp["holdings"][0]["account_name"] == "Chequing"


def test_holdings_fx_allocation_history_and_diff(client, db, monkeypatch):
    from backend.ingestion import fx as fx_mod

    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(fx_mod, "fetch_rate_sync", lambda src, dst="CAD": (1.40, date(2026, 11, 30)) if src == "USD" else (1.0, date(2026, 11, 30)))

    tfsa = Account(institution="Wealthsimple", name="TFSA", account_type=AccountType.TFSA, currency="CAD", on_budget=False, source=DataSource.WEALTHSIMPLE)
    rrsp = Account(institution="Wealthsimple", name="RRSP", account_type=AccountType.RRSP, currency="CAD", on_budget=False, source=DataSource.WEALTHSIMPLE)
    db.add_all([tfsa, rrsp])
    db.flush()

    db.add_all([
        # Earlier snapshot: 2026-10-25
        Holding(ticker="XEQT", asset_name="XEQT ETF", quantity=10.0, book_value=300.0, market_value=320.0, currency="CAD", as_of_date=date(2026, 10, 25), account_id=tfsa.id),
        Holding(ticker="OLD", asset_name="Exited Co", quantity=5.0, book_value=50.0, market_value=60.0, currency="CAD", as_of_date=date(2026, 10, 25), account_id=tfsa.id),
        Holding(ticker="AAPL", asset_name="Apple Inc", quantity=2.0, book_value=200.0, market_value=250.0, currency="USD", as_of_date=date(2026, 10, 25), account_id=rrsp.id),
        # Later snapshot: 2026-11-30
        Holding(ticker="XEQT", asset_name="XEQT ETF", quantity=15.0, book_value=450.0, market_value=510.0, currency="CAD", as_of_date=date(2026, 11, 30), account_id=tfsa.id),
        Holding(ticker="AAPL", asset_name="Apple Inc", quantity=2.0, book_value=200.0, market_value=300.0, currency="USD", as_of_date=date(2026, 11, 30), account_id=rrsp.id),
        Holding(ticker="NVDA", asset_name="NVIDIA Corp", quantity=1.0, book_value=100.0, market_value=120.0, currency="USD", as_of_date=date(2026, 11, 30), account_id=rrsp.id),
    ])
    db.commit()

    # Latest holdings with CAD-equivalent FX conversion and allocation
    latest = client.get("/api/holdings").json()
    assert latest["fx"]["USD_CAD"]["rate"] == 1.4
    # 510 CAD + (300 + 120) USD * 1.4 = 510 + 588 = 1098 CAD
    assert latest["cad_equivalent"]["market_value"] == 1098.0
    assert {row["account_type"] for row in latest["by_account_type"]} == {"tfsa", "rrsp"}
    assert sum(row["share_pct"] for row in latest["by_account_type"]) == 100.0

    # History series across both snapshots
    hist = client.get("/api/holdings/history").json()
    assert len(hist["series"]) == 2
    assert hist["series"][0]["date"] == "2026-10-25"
    assert hist["series"][1]["date"] == "2026-11-30"
    assert hist["series"][0]["market_value_cad"] == 730.0  # 320 + 60 + 250*1.4
    assert hist["series"][1]["market_value_cad"] == 1098.0
    assert hist["summary"]["market_delta_cad"] == 368.0

    # Diff between the two snapshots
    diff = client.get("/api/holdings/diff?from_date=2026-10-25&to_date=2026-11-30").json()
    assert diff["summary"]["added_count"] == 1
    assert diff["summary"]["removed_count"] == 1
    assert diff["summary"]["increased_count"] == 2
    by_ticker = {c["ticker"]: c for c in diff["changes"]}
    assert by_ticker["NVDA"]["status"] == "added"
    assert by_ticker["OLD"]["status"] == "removed"
    assert by_ticker["XEQT"]["quantity_delta"] == 5.0
    assert by_ticker["AAPL"]["market_delta_cad"] == 70.0  # +50 USD * 1.4


def test_csv_export_shape_contains_diagnostics_and_split_columns(client, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    response = client.get("/api/transactions/export.csv?days=3650")
    assert response.status_code == 200
    header = response.text.splitlines()[0].split(",")
    assert "category_reason" in header
    assert "parent_transaction_id" in header
    assert "split_group_id" in header
