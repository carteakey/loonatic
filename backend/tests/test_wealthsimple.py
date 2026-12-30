import io
import csv
from datetime import date
from backend.ingestion.wealthsimple import parse_holdings, parse_activity

def _csv_to_rows(content: str):
    reader = csv.reader(io.StringIO(content))
    rows = list(reader)
    return rows[0], rows[1:]

def test_parse_wealthsimple_holdings_21_col():
    """Ensure the 21-column Wealthsimple holdings CSV is parsed correctly."""
    csv_content = (
        "Account Name,Account Type,Exchange,Security Type,Ticker,Security Name,Quantity,Market Price,Market Value,Book Value,Market Value (CAD),Book Value (CAD),Gain/Loss (CAD),Gain/Loss %,Asset Class,Sector,Country,Currency,In-house Fund,Maturity Date,Yield\n"
        "Non-registered,Cash,TSX,ETF,XEQT,iShares Core Equity Portfolio,150.5,35.00,5267.50,5000.00,5267.50,5000.00,267.50,5.35,Equity,Global,Global,CAD,No,,\n"
        "TFSA,TFSA,NASDAQ,Stock,AAPL,Apple Inc.,10.0,200.00,2000.00,1800.00,2740.00,2466.00,274.00,11.11,Equity,Technology,US,USD,No,,\n"
        '"As of 2025-05-26 10:00 GMT-04:00"\n'
    )
    headers, rows = _csv_to_rows(csv_content)
    holdings = parse_holdings(headers, rows)
    
    assert len(holdings) == 2
    
    h1 = holdings[0]
    assert h1["asset_name"] == "iShares Core Equity Portfolio"
    assert h1["ticker"] == "XEQT"
    assert h1["quantity"] == 150.5
    assert h1["book_value"] == 5000.00
    assert h1["market_value"] == 5267.50
    assert h1["currency"] == "CAD"
    assert h1["as_of_date"] == "2025-05-26"
    assert h1["account_type_hint"] == "Cash"

    h2 = holdings[1]
    assert h2["asset_name"] == "Apple Inc."
    assert h2["ticker"] == "AAPL"
    assert h2["quantity"] == 10.0
    assert h2["book_value"] == 2466.00   # Book value (CAD)
    assert h2["market_value"] == 2740.00 # Market value (CAD)
    # The chosen values are the supplied CAD amounts, so the holding must be
    # recorded as CAD — recording them as USD would re-multiply by the FX rate.
    assert h2["currency"] == "CAD"
    assert h2["as_of_date"] == "2025-05-26"
    assert h2["account_type_hint"] == "TFSA"

def test_parse_wealthsimple_activity():
    """Ensure Wealthsimple activity CSV is parsed correctly."""
    csv_content = (
        "Date,Account,Type,Symbol,Description,Quantity,Price,Amount,Currency\n"
        "2025-05-26,TFSA,Buy,XEQT,iShares Core,10.0,35.00,350.00,CAD\n"
        "2025-05-27,Cash,Deposit,,Fund Transfer,,,-1000.00,CAD\n"
    )
    headers, rows = _csv_to_rows(csv_content)
    transactions = parse_activity(headers, rows)
    
    assert len(transactions) == 2
    
    t1 = transactions[0]
    assert t1["date"] == "2025-05-26"
    assert t1["merchant"] == "Buy XEQT iShares Core"
    assert t1["amount"] == 350.00
    assert t1["currency"] == "CAD"
    assert t1["source"] == "wealthsimple"


def test_parse_wealthsimple_holdings_current_usd_currency_matching():
    """USD positions in current holdings reports keep book and market value in USD."""
    from backend.ingestion.wealthsimple import detect_wealthsimple_type

    csv_content = (
        "Account Name,Account Type,Account Classification,Account Number,Symbol,Exchange,MIC,Name,Security Type,Quantity,Position Direction,Market Price,Market Price Currency,Book Value (CAD),Book Value Currency (CAD),Book Value (Market),Book Value Currency (Market),Market Value,Market Value Currency,Market Unrealized Returns,Market Unrealized Returns Currency\n"
        "FHSA,FHSA,Trade,ACCT001CAD,SPY,NYSEARCA,ARCX,SPDR S&P 500,ETF,2.0,Long,500.00,USD,1400.00,CAD,1000.00,USD,1050.00,USD,50.00,USD\n"
        "TFSA,TFSA,Trade,\"ACCT002CAD, ACCT002USD\",XEQT,TSX,XTSE,iShares Core Equity,ETF,10.0,Long,35.00,CAD,320.00,CAD,320.00,CAD,350.00,CAD,30.00,CAD\n"
        '"As of 2026-11-30 19:51 GMT-05:00"\n'
    )
    headers, rows = _csv_to_rows(csv_content)
    assert detect_wealthsimple_type(headers) == "holdings"
    holdings = parse_holdings(headers, rows)
    assert len(holdings) == 2

    usd = holdings[0]
    assert usd["ticker"] == "SPY"
    assert usd["currency"] == "USD"
    assert usd["book_value"] == 1000.00
    assert usd["market_value"] == 1050.00
    assert usd["account_id_hint"] == "ACCT001CAD"
    assert usd["as_of_date"] == "2026-11-30"

    cad = holdings[1]
    assert cad["currency"] == "CAD"
    assert cad["book_value"] == 320.00
    assert cad["market_value"] == 350.00
    assert cad["account_id_hint"] == "ACCT002CAD"


def test_parse_wealthsimple_chequing_and_credit_card_and_investment_exports():
    """All modern Wealthsimple activity export formats parse cleanly."""
    from backend.ingestion.wealthsimple import detect_wealthsimple_type

    chequing_csv = (
        "transaction_date,transaction_time,account_number,account_type,transaction_type,transaction_sub_type,status,payee,payee_email,amount,currency,notes\n"
        "2026-11-01,00:00:00,10000001,Chequing,Interest,,Completed,,,12.34,CAD,\n"
        "2026-11-26,10:00:00,10000001,Chequing,Credit Card Payment,,Completed,,,-500.00,CAD,\n"
        "2026-11-30,11:00:00,10000001,Chequing,Deposit,Eft,Cancelled,,,3000.00,CAD,\n"
        "2026-11-15,09:00:00,10000001,Chequing,Withdrawal,E Transfer,Completed,Alex,alex@example.com,-50.00,CAD,Dinner\n"
    )
    headers, rows = _csv_to_rows(chequing_csv)
    assert detect_wealthsimple_type(headers) == "activity"
    chq = parse_activity(headers, rows)
    assert len(chq) == 3  # Cancelled row skipped
    assert chq[0]["merchant"] == "Wealthsimple Interest"
    assert chq[0]["category_hint"] == "Income"
    assert chq[1]["category_hint"] == "Transfer"
    assert chq[2]["merchant"] == "Alex"
    assert chq[2]["memo"] == "Dinner"
    assert chq[2]["account_id_hint"] == "10000001"

    cc_csv = (
        "transaction_date,account_name,transaction_type,status,merchant,amount,currency,notes,category,tags\n"
        "2026-11-30,Wealthsimple credit card,Purchase,Pending,Transit Pass,-9.90,CAD,,Public transit,\n"
        "2026-11-26,Wealthsimple credit card,Payment,Completed,,500.00,CAD,,Uncategorized,\n"
    )
    headers, rows = _csv_to_rows(cc_csv)
    assert detect_wealthsimple_type(headers) == "activity"
    cc = parse_activity(headers, rows)
    assert len(cc) == 2
    assert cc[0]["pending"] is True
    assert cc[0]["category_hint"] == "Transit"
    assert cc[1]["category_hint"] == "Transfer"
    assert "Payment" in cc[1]["merchant"]

    cc_stmt_csv = (
        "transaction_date,post_date,type,details,amount,currency\n"
        "2026-06-04,2026-06-05,Purchase,LOCAL CAFE,14.06,CAD\n"
        "2026-06-20,2026-06-20,Payment,PAYMENT RECEIVED,100.00,CAD\n"
    )
    headers, rows = _csv_to_rows(cc_stmt_csv)
    assert detect_wealthsimple_type(headers) == "activity"
    stmt = parse_activity(headers, rows)
    assert stmt[0]["amount"] == -14.06
    assert stmt[1]["amount"] == 100.00
    assert stmt[1]["category_hint"] == "Transfer"

    inv_csv = (
        "effective_date,effective_time,settlement_date,account_id,account_name,account_type,activity_type,activity_sub_type,description,direction,symbol,name,currency,quantity,unit_price,commission,net_cash_amount\n"
        "2026-11-05,00:00:00,,ACCT001CAD,FHSA,FHSA,Dividend,-,CASH distribution,,CASH,Global X CASH,CAD,,,,38.70\n"
        "2026-11-06,00:00:00,,ACCT001CAD,FHSA,FHSA,CorporateAction,SUBDIVISION,Stock split,LONG,XYZ,XYZ Corp,CAD,1,,,0\n"
    )
    headers, rows = _csv_to_rows(inv_csv)
    assert detect_wealthsimple_type(headers) == "activity"
    inv = parse_activity(headers, rows)
    assert len(inv) == 1  # zero-cash CorporateAction skipped
    assert inv[0]["account_id_hint"] == "ACCT001CAD"
    assert inv[0]["category_hint"] == "Income"
    assert inv[0]["amount"] == 38.70


def test_wealthsimple_import_endpoint_links_accounts_and_dedups(client, db, monkeypatch):
    """Importing holdings + activities creates/links Wealthsimple accounts and dedups cleanly."""
    from backend.config import settings
    from backend.db.models import Account, AccountType, Holding, Transaction

    monkeypatch.setattr(settings, "PASSWORD", "")

    cc_csv = (
        "transaction_date,account_name,transaction_type,status,merchant,amount,currency,notes,category,tags\n"
        "2026-11-29,Wealthsimple credit card,Purchase,Completed,Corner Coffee,-5.50,CAD,,Coffee,\n"
        "2026-11-26,Wealthsimple credit card,Payment,Completed,,500.00,CAD,,Uncategorized,\n"
    )
    r1 = client.post("/api/import/wealthsimple", files={"file": ("cc.csv", cc_csv.encode(), "text/csv")})
    assert r1.status_code == 200
    assert r1.json()["imported"] == 2
    assert r1.json()["accounts_linked"] == 1

    # Re-importing the exact same CSV skips duplicates
    r2 = client.post("/api/import/wealthsimple", files={"file": ("cc.csv", cc_csv.encode(), "text/csv")})
    assert r2.status_code == 200
    assert r2.json()["imported"] == 0
    assert r2.json()["skipped"] == 2

    cc_acct = db.query(Account).filter(Account.external_id == "ws:credit-card").first()
    assert cc_acct is not None
    assert cc_acct.account_type == AccountType.CREDIT_CARD
    assert cc_acct.on_budget is True

    txs = db.query(Transaction).filter(Transaction.account_id == cc_acct.id).all()
    assert len(txs) == 2
    by_merchant = {t.merchant: t for t in txs}
    assert by_merchant["Corner Coffee"].category == "Dining"
    assert by_merchant["Wealthsimple credit card Payment"].category == "Transfer"

    # Investment activity links to off-budget TFSA account so it never pollutes budget spend
    inv_csv = (
        "effective_date,effective_time,settlement_date,account_id,account_name,account_type,activity_type,activity_sub_type,description,direction,symbol,name,currency,quantity,unit_price,commission,net_cash_amount\n"
        "2026-11-10,00:00:00,,TFSA123CAD,TFSA,TFSA,Trade,BUY,Bought 10 XEQT,LONG,XEQT,iShares,CAD,10,35.0,0,-350.00\n"
    )
    r3 = client.post("/api/import/wealthsimple", files={"file": ("inv.csv", inv_csv.encode(), "text/csv")})
    assert r3.status_code == 200
    assert r3.json()["imported"] == 1

    tfsa_acct = db.query(Account).filter(Account.external_id == "ws:TFSA123CAD").first()
    assert tfsa_acct is not None
    assert tfsa_acct.account_type == AccountType.TFSA
    assert tfsa_acct.on_budget is False

    # Holdings link to the same TFSA account
    hold_csv = (
        "Account Name,Account Type,Account Classification,Account Number,Symbol,Exchange,MIC,Name,Security Type,Quantity,Position Direction,Market Price,Market Price Currency,Book Value (CAD),Book Value Currency (CAD),Book Value (Market),Book Value Currency (Market),Market Value,Market Value Currency,Market Unrealized Returns,Market Unrealized Returns Currency\n"
        "TFSA,TFSA,Trade,TFSA123CAD,XEQT,TSX,XTSE,iShares Core Equity,ETF,10,Long,35,CAD,320,CAD,320,CAD,350,CAD,30,CAD\n"
        '"As of 2026-11-30 19:51 GMT-05:00"\n'
    )
    r4 = client.post("/api/import/wealthsimple", files={"file": ("hold.csv", hold_csv.encode(), "text/csv")})
    assert r4.status_code == 200
    assert r4.json()["imported"] == 1
    holding = db.query(Holding).first()
    assert holding is not None
    assert holding.account_id == tfsa_acct.id

    # Manual balance & name update via PATCH /accounts/{id}
    patched = client.patch(
        f"/api/transactions/accounts/{tfsa_acct.id}",
        json={"name": "TFSA — Self-Directed", "balance": 1234.56},
    )
    assert patched.status_code == 200
    db.refresh(tfsa_acct)
    assert tfsa_acct.name == "TFSA — Self-Directed"
    assert tfsa_acct.balance == 1234.56


def test_legacy_and_current_exports_agree_on_cad_total_without_double_fx():
    """Legacy (CAD) and current (native USD) exports for the same position
    must produce the same final CAD total — exactly one FX conversion."""
    from backend.routers.holdings import _to_cad

    legacy_csv = (
        "Account Name,Account Type,Exchange,Security Type,Ticker,Security Name,Quantity,Market Price,Market Value,Book Value,Market Value (CAD),Book Value (CAD),Gain/Loss (CAD),Gain/Loss %,Asset Class,Sector,Country,Currency,In-house Fund,Maturity Date,Yield\n"
        "TFSA,TFSA,NASDAQ,Stock,AAPL,Apple Inc.,10.0,200.00,2000.00,1800.00,2740.00,2466.00,274.00,11.11,Equity,Technology,US,USD,No,,\n"
        '"As of 2025-05-26 10:00 GMT-04:00"\n'
    )
    headers, rows = _csv_to_rows(legacy_csv)
    legacy = parse_holdings(headers, rows)[0]
    assert legacy["currency"] == "CAD"
    assert legacy["market_value"] == 2740.00

    current_csv = (
        "Account Name,Account Type,Account Classification,Account Number,Symbol,Exchange,MIC,Name,Security Type,Quantity,Position Direction,Market Price,Market Price Currency,Book Value (CAD),Book Value Currency (CAD),Book Value (Market),Book Value Currency (Market),Market Value,Market Value Currency,Market Unrealized Returns,Market Unrealized Returns Currency\n"
        "TFSA,TFSA,Trade,ACCT001USD,AAPL,NASDAQ,XNAS,Apple Inc.,Stock,10.0,Long,200.00,USD,2466.00,CAD,1800.00,USD,2000.00,USD,200.00,USD\n"
        '"As of 2025-05-26 10:00 GMT-04:00"\n'
    )
    headers, rows = _csv_to_rows(current_csv)
    current = parse_holdings(headers, rows)[0]
    assert current["currency"] == "USD"
    assert current["market_value"] == 2000.00
    assert current["book_value"] == 1800.00

    fx_map = {"USD": {"rate": 1.37}}
    legacy_cad = _to_cad(legacy["market_value"], legacy["currency"], fx_map)
    current_cad = _to_cad(current["market_value"], current["currency"], fx_map)
    assert legacy_cad == 2740.00
    assert current_cad == 2740.00
    # The old double-FX bug: CAD amount stored as USD, then multiplied again.
    assert legacy_cad != 3753.80


_HOLDINGS_HEADER = (
    "Account Name,Account Type,Account Classification,Account Number,Symbol,Exchange,MIC,Name,"
    "Security Type,Quantity,Position Direction,Market Price,Market Price Currency,"
    "Book Value (CAD),Book Value Currency (CAD),Book Value (Market),Book Value Currency (Market),"
    "Market Value,Market Value Currency,Market Unrealized Returns,Market Unrealized Returns Currency\n"
)


def _holdings_row(acct_num, acct_name, acct_type, symbol, qty=10):
    return (
        f"{acct_name},{acct_type},Trade,{acct_num},{symbol},TSX,XTSE,{symbol} Fund,ETF,"
        f"{qty},Long,35,CAD,{qty * 32},CAD,{qty * 32},CAD,{qty * 35},CAD,{qty * 3},CAD\n"
    )


def test_wealthsimple_holdings_import_scopes_replacement_to_file_accounts(client, db, monkeypatch):
    """Re-importing a one-account snapshot must not delete another account's
    holdings on the same date; whole-portfolio scope requires explicit opt-in."""
    from backend.config import settings
    from backend.db.models import Account, Holding

    monkeypatch.setattr(settings, "PASSWORD", "")

    both_csv = (
        _HOLDINGS_HEADER
        + _holdings_row("ACCT-A", "TFSA", "TFSA", "XEQT")
        + _holdings_row("ACCT-B", "RRSP", "RRSP", "VCN")
        + '"As of 2026-11-30 19:51 GMT-05:00"\n'
    )
    r = client.post("/api/import/wealthsimple", files={"file": ("both.csv", both_csv.encode(), "text/csv")})
    assert r.status_code == 200
    assert r.json()["imported"] == 2

    acct_a = db.query(Account).filter(Account.external_id == "ws:ACCT-A").first()
    acct_b = db.query(Account).filter(Account.external_id == "ws:ACCT-B").first()
    assert acct_a is not None and acct_b is not None

    # Preview of a one-account file: writes nothing, reports B's removals and
    # that A's same-date holdings are preserved.
    b_only_csv = (
        _HOLDINGS_HEADER
        + _holdings_row("ACCT-B", "RRSP", "RRSP", "VCN", qty=12)
        + '"As of 2026-11-30 19:51 GMT-05:00"\n'
    )
    preview = client.post("/api/import/wealthsimple/preview", files={"file": ("b.csv", b_only_csv.encode(), "text/csv")})
    assert preview.status_code == 200
    body = preview.json()
    assert body["writes_database"] is False
    assert body["snapshot_dates"] == ["2026-11-30"]
    assert body["removals_total"] == 1
    assert body["accounts"][0]["account_id_hint"] == "ACCT-B"
    assert body["accounts"][0]["removes_existing"] == 1
    assert len(body["preserved"]) == 1
    assert body["preserved"][0]["account_id"] == acct_a.id
    assert db.query(Holding).count() == 2

    # Default commit replaces only the confirmed (account, date) pair.
    r2 = client.post("/api/import/wealthsimple", files={"file": ("b.csv", b_only_csv.encode(), "text/csv")})
    assert r2.status_code == 200
    assert r2.json()["imported"] == 1
    assert r2.json()["removed"] == 1
    a_holdings = db.query(Holding).filter(Holding.account_id == acct_a.id).all()
    b_holdings = db.query(Holding).filter(Holding.account_id == acct_b.id).all()
    assert len(a_holdings) == 1
    assert a_holdings[0].ticker == "XEQT"
    assert len(b_holdings) == 1
    assert b_holdings[0].quantity == 12

    # Explicit whole-portfolio scope replaces every account on the date.
    r3 = client.post(
        "/api/import/wealthsimple",
        files={"file": ("b.csv", b_only_csv.encode(), "text/csv")},
        data={"replace_scope": "whole_portfolio"},
    )
    assert r3.status_code == 200
    assert db.query(Holding).filter(Holding.account_id == acct_a.id).count() == 0
    assert db.query(Holding).filter(Holding.account_id == acct_b.id).count() == 1

    # Unknown scope is rejected instead of silently widening deletion.
    r4 = client.post(
        "/api/import/wealthsimple",
        files={"file": ("b.csv", b_only_csv.encode(), "text/csv")},
        data={"replace_scope": "everything"},
    )
    assert r4.status_code == 400
