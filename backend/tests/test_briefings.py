"""Tests for scheduled transaction briefing endpoints."""
import json
from datetime import date, datetime, timedelta

import pytest

from backend.config import settings
from backend.db.models import Account, AccountType, DataSource, Transaction


def _add_account(db):
    account = Account(
        institution="Test Bank",
        name="Chequing",
        account_type=AccountType.CHEQUING,
        currency="CAD",
        balance=1250.00,
        available_balance=1200.00,
        balance_date=datetime(2026, 4, 25, 12, 0),
        last_sync_at=datetime(2026, 4, 25, 12, 0),
        source=DataSource.SIMPLEFIN,
        external_id="acct-1",
    )
    db.add(account)
    db.flush()
    return account


def _add_tx(db, tx_date, amount, merchant, category="Other", account_id=None, pending=False, sequence=0):
    db.add(Transaction(
        date=tx_date,
        amount=amount,
        merchant=merchant,
        normalized_merchant=merchant.title(),
        category=category,
        account_id=account_id,
        source=DataSource.SIMPLEFIN,
        currency="CAD",
        hash=Transaction.compute_hash(tx_date, amount, merchant, account_id, sequence),
        sequence=sequence,
        pending=pending,
    ))


@pytest.fixture(autouse=True)
def automation_token(monkeypatch):
    monkeypatch.setattr(settings, "AUTOMATION_TOKEN", "test-token")


def test_briefing_requires_automation_token(client):
    response = client.post("/api/briefings/transactions", json={"period": "daily", "mode": "context"})

    assert response.status_code == 401
    assert response.json()["detail"] == "Missing automation token"


@pytest.mark.parametrize(
    "header_name",
    ["X-Loonatic-Automation-Token", "X-AutoFin-Automation-Token", "X-ClawFin-Automation-Token"],
)
def test_briefing_accepts_current_and_legacy_automation_headers(client, header_name):
    response = client.post(
        "/api/briefings/transactions",
        headers={header_name: "test-token"},
        json={"period": "daily", "mode": "context", "end_date": "2026-04-25"},
    )

    assert response.status_code == 200


def test_daily_context_briefing_returns_metrics(client, db):
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 25), -42.50, "Loblaws", "Groceries", account.id)
    _add_tx(db, date(2026, 4, 25), -15.00, "Tim Hortons", "Dining", account.id, pending=True)
    _add_tx(db, date(2026, 4, 25), 2500.00, "Payroll", "Income", account.id)
    _add_tx(db, date(2026, 4, 24), -20.00, "Loblaws", "Groceries", account.id, sequence=1)
    db.commit()

    response = client.post(
        "/api/briefings/transactions",
        headers={"X-Loonatic-Automation-Token": "test-token"},
        json={"period": "daily", "mode": "context", "end_date": "2026-04-25"},
    )

    assert response.status_code == 200
    payload = response.json()
    context = payload["context"]
    assert payload["mode"] == "context"
    assert "summary" not in payload
    assert context["range"] == {"start": "2026-04-25", "end": "2026-04-25", "days": 1}
    assert context["totals"]["income"] == 2500.00
    assert context["totals"]["expenses"] == 57.50
    assert context["totals"]["net_cash_flow"] == 2442.50
    assert context["counts"]["transactions"] == 3
    assert context["counts"]["pending"] == 1
    assert context["top_categories"][0]["name"] == "Groceries"
    assert context["top_merchants"][0]["name"] == "Loblaws"
    assert context["account_freshness"]["reconnect_nudge"] is False


def test_weekly_context_can_include_transactions(client, db):
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 20), -100.00, "Costco", "Groceries", account.id)
    _add_tx(db, date(2026, 4, 19), -30.00, "Netflix", "Subscriptions", account.id)
    db.commit()

    response = client.post(
        "/api/briefings/transactions",
        headers={"X-Loonatic-Automation-Token": "test-token"},
        json={
            "period": "weekly",
            "mode": "context",
            "end_date": "2026-04-25",
            "include_transactions": True,
        },
    )

    assert response.status_code == 200
    context = response.json()["context"]
    assert context["range"]["start"] == "2026-04-19"
    assert context["top_merchants"][0]["name"] == "Costco"
    assert context["transactions"][0]["merchant"] == "Costco"
    assert context["privacy"]["transactions_included"] is True


def test_generate_briefing_calls_ai_provider(client, db, monkeypatch):
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 25), -42.50, "Loblaws", "Groceries", account.id)
    db.commit()

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        assert tools is None
        assert temperature == 0.2
        assert "Loblaws" in messages[1]["content"]
        return {"content": "Weekly status: spent CAD 42.50 on groceries.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/briefings/transactions",
        headers={"X-Loonatic-Automation-Token": "test-token"},
        json={"period": "weekly", "mode": "generate", "end_date": "2026-04-25"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"] == "Weekly status: spent CAD 42.50 on groceries."


def test_chat_briefing_uses_user_safe_endpoint(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 25), -42.50, "Loblaws", "Groceries", account.id)
    db.commit()

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        assert "Loblaws" in messages[1]["content"]
        return {"content": "Weekly status from chat briefing.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/chat/briefing",
        json={"period": "weekly", "end_date": "2026-04-25"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"] == "Weekly status from chat briefing."
    assert payload["context"]["period"] == "weekly"


def test_chat_briefing_accepts_daily_period(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 25), -42.50, "Loblaws", "Groceries", account.id)
    db.commit()

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        assert "Loblaws" in messages[1]["content"]
        return {"content": "Daily status from chat briefing.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/chat/briefing",
        json={"period": "daily", "end_date": "2026-04-25"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"] == "Daily status from chat briefing."
    assert payload["context"]["period"] == "daily"


def test_chat_briefing_rejects_unknown_period(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    response = client.post("/api/chat/briefing", json={"period": "monthly"})
    assert response.status_code == 200
    assert response.json() == {"error": "period must be 'daily' or 'weekly'", "summary": None}


def test_chat_private_daily_redacts_merchant_before_provider(client, db, monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "PASSWORD", "")
    account = _add_account(db)
    _add_tx(db, date(2026, 4, 25), -42.50, "qxw-sentinel-cafe-7", "Dining", account.id)
    _add_tx(db, date(2026, 4, 25), -5.00, "control-cafe", "Dining", account.id, sequence=1)
    db.commit()

    captured = []

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        captured.append(messages)
        return {"content": "Private daily status.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/chat/briefing",
        json={"period": "daily", "end_date": "2026-04-25", "redact_merchants": True},
    )

    assert response.status_code == 200
    assert response.json()["summary"] == "Private daily status."
    assert response.json()["context"]["privacy"]["merchants_redacted"] is True
    assert "sentinel" not in response.text.lower()
    assert "sentinel" not in json.dumps(captured).lower()
    assert "REDACTED" in json.dumps(captured)


SENTINEL_MERCHANT = "qxw-sentinel-merchant-9"


def _add_sentinel_recurring(db, account_id):
    # Weekly -12.00 charges ending in the briefing week: 7-day cadence, zero
    # variance, so the sentinel appears in recurring_activity seen/due lists
    # as well as top_merchants and largest_transactions for the week.
    for index, tx_date in enumerate([
        date(2026, 4, 4), date(2026, 4, 11), date(2026, 4, 18), date(2026, 4, 25),
    ]):
        _add_tx(db, tx_date, -12.00, SENTINEL_MERCHANT, "Subscriptions", account_id, sequence=100 + index)
    _add_tx(db, date(2026, 4, 25), -5.00, "control-cafe", "Dining", account_id, sequence=200)


def _sentinel_forms_lower():
    # _add_tx stores merchant.title() as normalized_merchant; check every form.
    return {SENTINEL_MERCHANT.lower(), SENTINEL_MERCHANT.title().lower()}


@pytest.mark.parametrize("include_transactions", [True, False])
def test_briefing_redacts_sentinel_merchant_everywhere(client, db, monkeypatch, include_transactions):
    account = _add_account(db)
    _add_sentinel_recurring(db, account.id)
    db.commit()

    captured = []

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        captured.append(messages)
        return {"content": "Weekly status: spent CAD 17.00.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/briefings/transactions",
        headers={"X-Loonatic-Automation-Token": "test-token"},
        json={
            "period": "weekly",
            "mode": "generate",
            "end_date": "2026-04-25",
            "include_transactions": include_transactions,
            "redact_merchants": True,
        },
    )

    assert response.status_code == 200
    serialized_response = response.text.lower()
    serialized_provider = json.dumps(captured).lower()
    for form in _sentinel_forms_lower():
        assert form not in serialized_response
        assert form not in serialized_provider
    assert "sentinel" not in serialized_response
    assert "sentinel" not in serialized_provider

    context = response.json()["context"]
    assert context["privacy"]["merchants_redacted"] is True
    # Grouping/ranking happened on real merchants before masking.
    assert [row["amount"] for row in context["top_merchants"]] == [12.00, 5.00]
    assert all(row["name"] == "REDACTED" for row in context["top_merchants"])
    assert context["largest_transactions"][0]["merchant"] == "REDACTED"
    assert context["largest_transactions"][0]["amount"] == -12.00
    recurring = context["recurring_activity"]
    assert recurring["seen_this_period"]
    assert recurring["due_next_7_days"]
    assert all(row["merchant"] == "REDACTED" for row in recurring["seen_this_period"])
    assert all(row["merchant"] == "REDACTED" for row in recurring["due_next_7_days"])
    if include_transactions:
        assert context["transactions"]
        assert all(row["merchant"] == "REDACTED" for row in context["transactions"])
    else:
        assert "transactions" not in context
    assert captured
    assert "REDACTED" in json.dumps(captured)


@pytest.mark.parametrize("include_transactions", [True, False])
def test_briefing_without_redaction_includes_sentinel_merchant(client, db, monkeypatch, include_transactions):
    account = _add_account(db)
    _add_sentinel_recurring(db, account.id)
    db.commit()

    captured = []

    async def fake_chat_completion(messages, tools=None, temperature=0.3):
        captured.append(messages)
        return {"content": "Weekly status: spent CAD 17.00.", "tool_calls": None}

    monkeypatch.setattr("backend.ai.briefings.provider.chat_completion", fake_chat_completion)

    response = client.post(
        "/api/briefings/transactions",
        headers={"X-Loonatic-Automation-Token": "test-token"},
        json={
            "period": "weekly",
            "mode": "generate",
            "end_date": "2026-04-25",
            "include_transactions": include_transactions,
            "redact_merchants": False,
        },
    )

    assert response.status_code == 200
    serialized_response = response.text.lower()
    serialized_provider = json.dumps(captured).lower()
    for form in _sentinel_forms_lower():
        assert form in serialized_response
        assert form in serialized_provider

    context = response.json()["context"]
    assert context["privacy"]["merchants_redacted"] is False
    assert context["top_merchants"][0]["name"].lower() == SENTINEL_MERCHANT.lower()
    assert context["largest_transactions"][0]["merchant"].lower() == SENTINEL_MERCHANT.lower()
    recurring_merchants = {
        row["merchant"].lower()
        for key in ("seen_this_period", "due_next_7_days")
        for row in context["recurring_activity"][key]
    }
    assert SENTINEL_MERCHANT.lower() in recurring_merchants
    if include_transactions:
        assert SENTINEL_MERCHANT.lower() in {
            row["merchant"].lower() for row in context["transactions"]
        }
