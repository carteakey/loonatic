"""Regression tests for holdings history, agent transfer exclusion and categorizer patterns."""
import json
import re
from datetime import date

from backend.ai.tools import execute_tool
from backend.db.models import Account, AccountType, DataSource, Holding, Transaction
from backend.ingestion.categorizer import DEFAULT_RULES

HEADER = (
    "Account Name,Account Type,Exchange,Security Type,Ticker,Security Name,Quantity,Market Price,"
    "Market Value,Book Value,Market Value (CAD),Book Value (CAD),Gain/Loss (CAD),Gain/Loss %,"
    "Asset Class,Sector,Country,Currency,In-house Fund,Maturity Date,Yield\n"
)


def _holdings_csv(as_of: str, market_value: float) -> bytes:
    return (
        HEADER
        + f"TFSA,TFSA,TSX,ETF,XEQT,iShares Core Equity Portfolio,100,35.00,{market_value},3000.00,"
        f"{market_value},3000.00,0,0,Equity,Global,Global,CAD,No,,\n"
        + f'"As of {as_of} 10:00 GMT-04:00"\n'
    ).encode()


def _upload(client, content: bytes):
    return client.post(
        "/api/import/wealthsimple",
        files={"file": ("holdings.csv", content, "text/csv")},
    )


def test_holdings_import_keeps_previous_snapshots(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    assert _upload(client, _holdings_csv("2026-10-01", 3500.00)).status_code == 200
    assert _upload(client, _holdings_csv("2026-11-01", 3700.00)).status_code == 200

    dates = sorted(h.as_of_date for h in db.query(Holding).all())
    assert dates == [date(2026, 10, 1), date(2026, 11, 1)]

    # Re-importing the same date replaces that snapshot rather than duplicating it.
    assert _upload(client, _holdings_csv("2026-11-01", 3800.00)).status_code == 200
    assert db.query(Holding).count() == 2


def test_holdings_totals_use_latest_snapshot_only(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    _upload(client, _holdings_csv("2026-10-01", 3500.00))
    _upload(client, _holdings_csv("2026-11-01", 3700.00))

    dashboard = client.get("/api/dashboard?days=30").json()
    assert dashboard["kpis"]["holdings_market_value"] == 3700.00

    tool = json.loads(execute_tool("get_holdings", {}, db))
    assert tool["total_market"] == 3700.00

    listing = client.get("/api/holdings").json()
    assert listing["total_market_value"] == 3700.00


def test_agent_spending_excludes_transfers(db):
    account = Account(
        institution="Test Bank", name="Chequing", account_type=AccountType.CHEQUING,
        currency="CAD", balance=0, source=DataSource.SIMPLEFIN, external_id="chq",
    )
    db.add(account)
    db.flush()
    today = date.today()
    for seq, (amount, merchant, category) in enumerate([
        (-40.00, "Loblaws", "Groceries"),
        (-1500.00, "Credit card payment", "Transfer"),
    ]):
        db.add(Transaction(
            date=today, amount=amount, merchant=merchant, category=category,
            account_id=account.id, source=DataSource.SIMPLEFIN, currency="CAD",
            hash=Transaction.compute_hash(today, amount, merchant, account.id, seq), sequence=seq,
        ))
    db.commit()

    result = json.loads(execute_tool("query_spending", {"days": 30}, db))
    assert result["total"] == 40.00
    assert "Transfer" not in result["breakdown"]

    # Asking for transfers explicitly still works.
    transfers = json.loads(execute_tool("query_spending", {"days": 30, "category": "Transfer"}, db))
    assert transfers["total"] == 1500.00


def _rule_category(merchant: str) -> str | None:
    for pattern, category in DEFAULT_RULES:
        if re.search(pattern, merchant, re.IGNORECASE):
            return category
    return None


def test_short_patterns_need_word_boundaries():
    assert _rule_category("SINGAPORE AIRLINES") != "Shopping"
    assert _rule_category("PREVENTION SERVICES") != "Entertainment"
    assert _rule_category("ALLENS PUB") != "Health"
    assert _rule_category("GAP CANADA 1234") == "Shopping"
    assert _rule_category("TICKETMASTER EVENT") == "Entertainment"
    assert _rule_category("CLEARLY CONTACT LENSES") == "Health"


def _account(db, external_id, name="Chequing"):
    account = Account(
        institution="Test Bank", name=name, account_type=AccountType.CHEQUING,
        currency="CAD", balance=0, source=DataSource.SIMPLEFIN, external_id=external_id,
    )
    db.add(account)
    db.flush()
    return account


def test_redetect_transfers_in_db_is_1_to_1(db):
    """One debit vs two credits: only one pair is linked, both legs stored."""
    from backend.ingestion.transfer_detector import redetect_transfers_in_db

    chq = _account(db, "chq-1")
    sav = _account(db, "sav-1", name="Savings")
    other = _account(db, "oth-1", name="Investing")
    day = date(2026, 4, 28)
    for seq, (amount, acct) in enumerate([(-500.00, chq), (500.00, sav), (500.00, other)]):
        db.add(Transaction(
            date=day, amount=amount, merchant="Transfer move", category="Other",
            account_id=acct.id, source=DataSource.SIMPLEFIN, currency="CAD",
            hash=Transaction.compute_hash(day, amount, "Transfer move", acct.id, seq),
            sequence=seq,
        ))
    db.commit()

    result = redetect_transfers_in_db(db)

    assert result["scanned"] == 3
    assert result["newly_marked"] == 2
    rows = db.query(Transaction).order_by(Transaction.id.asc()).all()
    linked = [r for r in rows if r.transfer_pair_id]
    assert len(linked) == 2
    assert linked[0].transfer_pair_id == linked[1].transfer_pair_id
    assert all(r.category == "Transfer" for r in linked)
    # The debit is paired; exactly one credit remains Spending with no link.
    assert rows[0].category == "Transfer"
    unlinked = [r for r in rows if not r.transfer_pair_id]
    assert len(unlinked) == 1
    assert unlinked[0].amount == 500.00
    assert unlinked[0].category == "Other"


def test_recategorize_preserves_linked_transfer_pair(client, db, monkeypatch):
    """Batch recategorize must not flip linked transfer legs to Dining."""
    from backend.config import settings
    from backend.db.models import CategoryRule

    monkeypatch.setattr(settings, "PASSWORD", "")
    chq = _account(db, "chq-2")
    card = _account(db, "card-1", name="Visa")
    day = date(2026, 4, 28)
    pair_id = "a" * 32
    db.add_all([
        Transaction(
            date=day, amount=-100.00, merchant="Cluny Bistro", category="Transfer",
            transfer_pair_id=pair_id, account_id=chq.id, source=DataSource.SIMPLEFIN,
            currency="CAD",
            hash=Transaction.compute_hash(day, -100.00, "Cluny Bistro", chq.id),
        ),
        Transaction(
            date=day, amount=100.00, merchant="Cluny Bistro", category="Transfer",
            transfer_pair_id=pair_id, account_id=card.id, source=DataSource.SIMPLEFIN,
            currency="CAD",
            hash=Transaction.compute_hash(day, 100.00, "Cluny Bistro", card.id),
        ),
        # Unlinked control row: recategorize does run and flips this one.
        Transaction(
            date=day, amount=-20.00, merchant="Cluny Bistro", category="Other",
            category_reason="default", account_id=chq.id, source=DataSource.SIMPLEFIN,
            currency="CAD",
            hash=Transaction.compute_hash(day, -20.00, "Cluny Bistro", chq.id),
        ),
    ])
    db.add(CategoryRule(pattern="Cluny Bistro", category="Dining", priority=10))
    db.commit()

    res = client.post("/api/transactions/recategorize")
    assert res.status_code == 200
    assert res.json()["updated"] == 1  # only the unlinked control row

    linked = db.query(Transaction).filter(Transaction.transfer_pair_id == pair_id).all()
    assert len(linked) == 2
    assert all(r.category == "Transfer" for r in linked)

    control = db.query(Transaction).filter(Transaction.amount == -20.00).one()
    assert control.category == "Dining"


def test_recategorize_preserves_transfer_rows_from_real_sync(client, db, monkeypatch):
    """End-to-end: legs created by a real SimpleFIN sync (stored Transfer
    with a shared persisted pair id) must survive batch recategorize."""
    from datetime import datetime, timedelta

    from backend.config import settings
    from backend.db.models import CategoryRule
    from backend.ingestion.simplefin import SimpleFinClient

    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SIMPLEFIN_ACCESS_URL", "https://user:pass@example.com/simplefin")
    posted = int((datetime.now() - timedelta(days=1)).timestamp())
    payload = {
        "accounts": [
            {
                "id": "acct-a", "name": "Chequing", "org": {"name": "Test Bank"},
                "balance": "100.00", "currency": "CAD",
                "transactions": [
                    {"id": "tx-out", "posted": posted, "amount": "-500.00", "description": "MOVE MONEY OUT"},
                    {"id": "tx-fee", "posted": posted, "amount": "-20.00", "description": "MOVE MONEY FEE"},
                ],
            },
            {
                "id": "acct-b", "name": "Savings", "org": {"name": "Test Bank"},
                "balance": "600.00", "currency": "CAD",
                "transactions": [
                    {"id": "tx-in", "posted": posted, "amount": "500.00", "description": "MOVE MONEY IN"},
                ],
            },
        ]
    }

    async def fake_fetch(self, start_date=None, end_date=None):
        return payload

    monkeypatch.setattr(SimpleFinClient, "fetch_accounts", fake_fetch)
    sync = client.post("/api/import/simplefin/sync")
    assert sync.status_code == 200
    assert sync.json()["imported"] == 3

    legs = db.query(Transaction).filter(Transaction.amount.in_([-500.00, 500.00])).all()
    assert len(legs) == 2
    assert all(r.category == "Transfer" for r in legs)  # detected at import
    assert legs[0].transfer_pair_id
    assert legs[0].transfer_pair_id == legs[1].transfer_pair_id

    db.add(CategoryRule(pattern="MOVE MONEY", category="Dining", priority=10))
    db.commit()

    res = client.post("/api/transactions/recategorize")
    assert res.status_code == 200
    assert res.json()["updated"] == 1  # only the unlinked -20 control flips

    legs = db.query(Transaction).filter(Transaction.amount.in_([-500.00, 500.00])).all()
    assert all(r.category == "Transfer" for r in legs)

    control = db.query(Transaction).filter(Transaction.amount == -20.00).one()
    assert control.category == "Dining"


def test_simplefin_sync_links_existing_leg_and_recategorize_preserves_pair(client, db, monkeypatch):
    """Real sync: +500 credit in acct A pairs with a pre-existing -500 Other
    debit in acct B; both legs become Transfer with one shared pair id, and
    batch recategorize (Dining rule) cannot flip either leg."""
    from datetime import datetime, timedelta

    from backend.config import settings
    from backend.db.models import CategoryRule
    from backend.ingestion.simplefin import SimpleFinClient

    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SIMPLEFIN_ACCESS_URL", "https://user:pass@example.com/simplefin")

    sav = _account(db, "acct-b", name="Savings")
    debit_day = date.today() - timedelta(days=1)
    db.add(Transaction(
        date=debit_day, amount=-500.00, merchant="MOVE MONEY OUT", category="Other",
        account_id=sav.id, source=DataSource.SIMPLEFIN, currency="CAD",
        hash=Transaction.compute_hash(debit_day, -500.00, "MOVE MONEY OUT", sav.id),
    ))
    db.commit()
    debit_id = db.query(Transaction).one().id

    posted = int((datetime.now() - timedelta(days=1)).timestamp())
    payload = {
        "accounts": [
            {
                "id": "acct-a", "name": "Chequing", "org": {"name": "Test Bank"},
                "balance": "100.00", "currency": "CAD",
                "transactions": [
                    {"id": "tx-in", "posted": posted, "amount": "500.00", "description": "MOVE MONEY IN"},
                ],
            },
            {
                "id": "acct-b", "name": "Savings", "org": {"name": "Test Bank"},
                "balance": "600.00", "currency": "CAD",
                "transactions": [],
            },
        ]
    }

    async def fake_fetch(self, start_date=None, end_date=None):
        return payload

    monkeypatch.setattr(SimpleFinClient, "fetch_accounts", fake_fetch)
    sync = client.post("/api/import/simplefin/sync")
    assert sync.status_code == 200
    assert sync.json()["imported"] == 1

    debit = db.query(Transaction).filter(Transaction.id == debit_id).one()
    credit = db.query(Transaction).filter(Transaction.amount == 500.00).one()
    assert debit.category == "Transfer"
    assert credit.category == "Transfer"
    assert credit.provider_tx_id == "tx-in"
    assert debit.transfer_pair_id
    assert debit.transfer_pair_id == credit.transfer_pair_id

    db.add(CategoryRule(pattern="MOVE MONEY", category="Dining", priority=10))
    db.commit()
    res = client.post("/api/transactions/recategorize")
    assert res.status_code == 200
    assert res.json()["updated"] == 0

    debit = db.query(Transaction).filter(Transaction.id == debit_id).one()
    credit = db.query(Transaction).filter(Transaction.amount == 500.00).one()
    assert debit.category == "Transfer"
    assert credit.category == "Transfer"
    assert debit.transfer_pair_id == credit.transfer_pair_id
