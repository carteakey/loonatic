"""Tests for SimpleFIN account sync metadata."""
from datetime import datetime, timedelta

from backend.config import settings
from backend.db.models import Account, AccountType, DataSource, Transaction
from backend.routers.import_data import _simplefin_stale_reason
from backend.ingestion.simplefin import SimpleFinClient


def _posted(days_ago: int) -> int:
    return int((datetime.now() - timedelta(days=days_ago)).timestamp())


def test_simplefin_sync_persists_account_metadata(client, db, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SIMPLEFIN_ACCESS_URL", "https://user:pass@example.com/simplefin")

    async def fake_fetch(self, start_date=None, end_date=None):
        return {
            "accounts": [
                {
                    "id": "acct-a",
                    "name": "Chequing",
                    "org": {"name": "Test Bank"},
                    "balance": "100.00",
                    "available-balance": "90.00",
                    "balance-date": str(_posted(0)),
                    "currency": "CAD",
                    "transactions": [
                        {"id": "tx-a", "posted": _posted(1), "amount": "-12.34", "description": "LOBLAWS"},
                    ],
                }
            ]
        }

    monkeypatch.setattr(SimpleFinClient, "fetch_accounts", fake_fetch)

    response = client.post("/api/import/simplefin/sync")

    assert response.status_code == 200
    assert response.json()["accounts_synced"] == 1
    account = db.query(Account).filter(Account.external_id == "acct-a").one()
    assert account.last_sync_at is not None
    assert account.last_successful_balance_date is not None
    assert account.last_successful_transaction_date is not None
    assert account.last_sync_error is None
    assert account.simplefin_account_present is True
    assert account.stale_reason is None


def test_simplefin_sync_marks_missing_accounts_stale(client, db, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SIMPLEFIN_ACCESS_URL", "https://user:pass@example.com/simplefin")

    responses = [
        {
            "accounts": [
                {
                    "id": "acct-a",
                    "name": "Chequing",
                    "org": {"name": "Test Bank"},
                    "balance": "100.00",
                    "currency": "CAD",
                    "transactions": [],
                },
                {
                    "id": "acct-b",
                    "name": "Visa",
                    "org": {"name": "Test Bank"},
                    "balance": "-25.00",
                    "currency": "CAD",
                    "transactions": [],
                },
            ]
        },
        {
            "accounts": [
                {
                    "id": "acct-a",
                    "name": "Chequing",
                    "org": {"name": "Test Bank"},
                    "balance": "100.00",
                    "currency": "CAD",
                    "transactions": [],
                }
            ]
        },
    ]

    async def fake_fetch(self, start_date=None, end_date=None):
        return responses.pop(0)

    monkeypatch.setattr(SimpleFinClient, "fetch_accounts", fake_fetch)

    first = client.post("/api/import/simplefin/sync")
    second = client.post("/api/import/simplefin/sync")

    assert first.status_code == 200
    assert second.status_code == 200
    missing = db.query(Account).filter(Account.external_id == "acct-b").one()
    assert missing.simplefin_account_present is False
    assert missing.stale_reason == "missing_from_simplefin_response"
    assert any(
        row["stale_reason"] == "missing_from_simplefin_response"
        for row in second.json()["stale_accounts"]
    )


def test_simplefin_stale_reason_uses_sync_timestamp_not_activity_date():
    account = Account(
        institution="Test Bank",
        name="Quiet Savings",
        account_type="savings",
        currency="CAD",
        balance=1000,
        source="simplefin",
        external_id="acct-quiet",
        last_sync_at=datetime(2026, 4, 25, 8, 0),
        last_successful_transaction_date=datetime(2026, 1, 1).date(),
    )

    assert _simplefin_stale_reason(account, today=datetime(2026, 4, 25).date()) is None

    account.last_sync_at = datetime(2026, 4, 21, 8, 0)
    assert _simplefin_stale_reason(account, today=datetime(2026, 4, 25).date()) == "simplefin_sync_stale"


# ─── Provider identity (ln-04) ────────────────────────────────────────────

def test_normalize_transactions_retains_provider_tx_id():
    raw = {
        "accounts": [
            {
                "id": "acct-a",
                "currency": "CAD",
                "transactions": [
                    {"id": "tx-99", "posted": _posted(1), "amount": "-10.00", "description": "COFFEE"},
                    {"posted": _posted(1), "amount": "-3.00", "description": "NO ID"},
                ],
            }
        ]
    }

    txs = SimpleFinClient.normalize_transactions(raw)

    assert txs[0]["provider_tx_id"] == "tx-99"
    assert txs[0]["external_account_id"] == "acct-a"
    assert txs[1]["provider_tx_id"] is None


def _sync_payload(transactions):
    return {
        "accounts": [
            {
                "id": "acct-a",
                "name": "Chequing",
                "org": {"name": "Test Bank"},
                "balance": "100.00",
                "currency": "CAD",
                "transactions": transactions,
            }
        ]
    }


def _install_sync(client, db, monkeypatch, payloads):
    monkeypatch.setattr(settings, "PASSWORD", "")
    monkeypatch.setattr(settings, "SIMPLEFIN_ACCESS_URL", "https://user:pass@example.com/simplefin")

    async def fake_fetch(self, start_date=None, end_date=None):
        return payloads.pop(0)

    monkeypatch.setattr(SimpleFinClient, "fetch_accounts", fake_fetch)


def test_simplefin_pending_to_posted_same_date_updates_in_place(client, db, monkeypatch):
    pending = {"id": "tx-1", "posted": _posted(2), "amount": "-10.00", "description": "COFFEE", "pending": True}
    posted = {"id": "tx-1", "posted": _posted(2), "amount": "-10.00", "description": "COFFEE", "pending": False}
    _install_sync(client, db, monkeypatch, [_sync_payload([pending]), _sync_payload([posted])])

    assert client.post("/api/import/simplefin/sync").status_code == 200
    second = client.post("/api/import/simplefin/sync")
    assert second.status_code == 200
    assert second.json()["imported"] == 0

    rows = db.query(Transaction).all()
    assert len(rows) == 1
    assert rows[0].amount == -10.00
    assert rows[0].pending is False


def test_simplefin_pending_to_posted_shifted_date_updates_in_place(client, db, monkeypatch):
    pending = {"id": "tx-1", "posted": _posted(3), "amount": "-20.00", "description": "COFFEE", "pending": True}
    posted = {"id": "tx-1", "posted": _posted(1), "amount": "-20.00", "description": "COFFEE", "pending": False}
    _install_sync(client, db, monkeypatch, [_sync_payload([pending]), _sync_payload([posted])])

    assert client.post("/api/import/simplefin/sync").status_code == 200
    first = db.query(Transaction).one()
    # provider_tx_id is stored on first insert (and the row hash is the
    # stable provider hash, which is what survives the date shift).
    assert first.provider_tx_id == "tx-1"
    assert first.hash == Transaction.compute_provider_hash(first.account_id, "tx-1")
    posted_date = first.date
    assert client.post("/api/import/simplefin/sync").status_code == 200

    rows = db.query(Transaction).all()
    assert len(rows) == 1  # no $20 double-count from the shifted posting date
    assert rows[0].date != posted_date
    assert rows[0].pending is False
    assert rows[0].amount == -20.00
    assert rows[0].provider_tx_id == "tx-1"


def test_simplefin_posted_then_pending_same_provider_id_still_one_row(client, db, monkeypatch):
    """Arrival order reversed: the later feed version updates the single row."""
    posted = {"id": "tx-1", "posted": _posted(1), "amount": "-10.00", "description": "COFFEE", "pending": False}
    pending = {"id": "tx-1", "posted": _posted(3), "amount": "-10.00", "description": "COFFEE", "pending": True}
    _install_sync(client, db, monkeypatch, [_sync_payload([posted]), _sync_payload([pending])])

    assert client.post("/api/import/simplefin/sync").status_code == 200
    assert client.post("/api/import/simplefin/sync").status_code == 200

    assert db.query(Transaction).count() == 1


def test_simplefin_identical_purchases_not_suppressed(client, db, monkeypatch):
    txs = [
        {"id": "tx-1", "posted": _posted(1), "amount": "-10.00", "description": "COFFEE"},
        {"id": "tx-2", "posted": _posted(1), "amount": "-10.00", "description": "COFFEE"},
    ]
    _install_sync(client, db, monkeypatch, [_sync_payload(txs), _sync_payload(txs)])

    assert client.post("/api/import/simplefin/sync").json()["imported"] == 2
    # Re-syncing the same feed inserts nothing new.
    assert client.post("/api/import/simplefin/sync").json()["imported"] == 0

    rows = db.query(Transaction).all()
    assert len(rows) == 2
    assert sum(r.amount for r in rows) == -20.00


def test_dedup_provider_identity_updates_row_with_provider_tx_id(db):
    from datetime import date as date_type

    from backend.ingestion.dedup import dedup_transactions

    account = Account(
        institution="Test Bank", name="Chequing", account_type=AccountType.CHEQUING,
        currency="CAD", balance=0, source=DataSource.SIMPLEFIN, external_id="chq",
    )
    db.add(account)
    db.flush()
    pending_date = date_type(2026, 4, 28)
    db.add(Transaction(
        date=pending_date, amount=-10.00, merchant="COFFEE", category="Dining",
        account_id=account.id, source=DataSource.SIMPLEFIN, currency="CAD",
        hash=Transaction.compute_hash(pending_date, -10.00, "COFFEE", account.id),
        provider_tx_id="tx-1", pending=True,
    ))
    db.commit()

    incoming = [{
        "date": "2026-04-30", "amount": -10.00, "merchant": "COFFEE",
        "account_id": account.id, "source": "simplefin", "currency": "CAD",
        "description": "COFFEE", "pending": False, "provider_tx_id": "tx-1",
    }]
    new_txs, skipped = dedup_transactions(incoming, db)
    db.commit()

    assert new_txs == []
    assert skipped == 1
    row = db.query(Transaction).one()
    assert row.date.isoformat() == "2026-04-30"
    assert row.pending is False
    assert row.category == "Dining"  # pending -> posted is not a re-categorization
    assert row.hash == Transaction.compute_provider_hash(account.id, "tx-1")
