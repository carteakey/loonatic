"""
Wealthsimple CSV parser — holdings + activity (chequing, credit card, investments, statements).

Supported Wealthsimple CSV export formats:
1. Holdings report (`holdings-report-*.csv` and legacy 21-column format)
2. Chequing / Cash activities (`chequing-activities-*.csv`)
3. Credit card activities (`credit-card-activities-*.csv`)
4. Credit card monthly statement transactions (`credit-card-statement-transactions-*.csv`)
5. Investment / multi-account activities (`activities-export-*.csv`)
6. Account monthly statement transactions (`*-monthly-statement-transactions-*.csv`)
7. Legacy simple activity CSV (`Date, Account, Type, Symbol, Description, ... Amount, Currency`)
"""
from datetime import datetime


SKIPPED_STATUSES = {"cancelled", "canceled", "reversed", "failed", "rejected", "declined"}

CREDIT_CARD_CATEGORY_MAP = {
    "restaurants": "Dining",
    "coffee": "Dining",
    "other food and drink": "Dining",
    "takeout and delivery": "Dining",
    "bars and nightlife": "Dining",
    "groceries": "Groceries",
    "public transit": "Transit",
    "gas, parking, and tolls": "Transit",
    "taxis and rideshares": "Transit",
    "subscriptions": "Subscriptions",
    "rent": "Rent",
    "other housing": "Housing",
    "home and auto": "Housing",
    "maintenance": "Housing",
    "internet and phone": "Utilities",
    "home and renter's insurance": "Insurance",
    "medical": "Health",
    "fitness": "Health",
    "entertainment": "Entertainment",
    "other shopping": "Shopping",
    "clothing": "Shopping",
    "beauty": "Shopping",
}


def parse_holdings(header_row: list[str], rows: list[list[str]]) -> list[dict]:
    """Parse Wealthsimple holdings export.

    Supports both the current Wealthsimple holdings report (Market Value in native
    currency + Book Value (Market) + Book Value (CAD)) and legacy 21-column exports
    that include Market Value (CAD).
    """
    headers = [h.strip().lower() for h in header_row]
    holdings = []

    acct_name_idx = _find_col(headers, ["account name"])
    acct_type_idx = _find_col(headers, ["account type"])
    acct_num_idx = _find_col(headers, ["account number", "account id"])
    symbol_idx = _find_col(headers, ["symbol", "ticker"])
    name_idx = _find_col(headers, ["security name", "name"])
    security_type_idx = _find_col(headers, ["security type"])
    qty_idx = _find_col(headers, ["quantity"])
    book_cad_idx = _find_col(headers, ["book value (cad)"])
    book_market_idx = _find_col(headers, ["book value (market)"])
    book_market_currency_idx = _find_col(headers, ["book value currency (market)"])
    market_val_cad_idx = _find_exact_col(headers, ["market value (cad)"])
    market_val_idx = market_val_cad_idx if market_val_cad_idx is not None else _find_col(headers, ["market value"])
    market_val_currency_idx = _find_col(headers, ["market value currency (cad)", "market value currency", "currency"])
    exchange_idx = _find_col(headers, ["exchange"])

    # Check for as-of date in footer
    as_of_date = None
    for row in reversed(rows):
        if row and (row[0].strip().startswith('"As of') or row[0].strip().startswith("As of")):
            text = row[0].strip().strip('"')
            parts = text.replace("As of ", "").split(" ")
            if parts:
                as_of_date = parts[0]
            break

    for row in rows:
        if not row or len(row) < 10:
            continue
        first_cell = row[0].strip().strip('"')
        if first_cell.startswith("As of") or not first_cell:
            continue

        symbol = _safe_get(row, symbol_idx, "").strip().strip('"')
        name = _safe_get(row, name_idx, "").strip().strip('"')
        if not symbol and not name:
            continue

        book_cad = _parse_float(_safe_get(row, book_cad_idx, "0"))
        market_val = _parse_float(_safe_get(row, market_val_idx, "0"))
        if market_val_cad_idx is not None:
            # The chosen market value is the supplied Market Value (CAD) amount;
            # record CAD so CAD-equivalent totals do not apply FX a second time.
            market_currency = "CAD"
        else:
            market_currency = _safe_get(row, market_val_currency_idx, "CAD").strip().strip('"').upper() or "CAD"

        # Keep book_value and market_value in matching currencies when Market Value (CAD)
        # is absent (e.g., USD stocks in current Wealthsimple holdings reports).
        book_val = book_cad
        if market_val_cad_idx is None and market_currency != "CAD" and book_market_idx is not None:
            book_mkt_currency = _safe_get(row, book_market_currency_idx, "").strip().strip('"').upper()
            if not book_mkt_currency or book_mkt_currency == market_currency:
                book_val = _parse_float(_safe_get(row, book_market_idx, "0"))

        raw_acct_num = _safe_get(row, acct_num_idx, "").strip().strip('"')
        primary_acct_num = raw_acct_num.split(",")[0].strip() if raw_acct_num else ""

        holding = {
            "ticker": symbol or None,
            "asset_name": name or symbol,
            "quantity": _parse_float(_safe_get(row, qty_idx, "0")),
            "book_value": book_val,
            "market_value": market_val,
            "currency": market_currency,
            "account_id_hint": primary_acct_num,
            "account_type_hint": _safe_get(row, acct_type_idx, "").strip().strip('"'),
            "account_name_hint": _safe_get(row, acct_name_idx, "").strip().strip('"'),
            "security_type": _safe_get(row, security_type_idx, "").strip().strip('"'),
            "exchange": _safe_get(row, exchange_idx, "").strip().strip('"'),
            "as_of_date": as_of_date,
            "source": "wealthsimple",
        }
        holdings.append(holding)

    return holdings


def parse_activity(header_row: list[str], rows: list[list[str]]) -> list[dict]:
    """Parse Wealthsimple activity/transaction exports across all supported schemas."""
    headers = [h.strip().lower() for h in header_row]
    header_set = set(headers)

    if {"transaction_date", "account_number", "transaction_type", "amount"}.issubset(header_set):
        return _parse_chequing_activity(headers, rows)
    if {"transaction_date", "transaction_type", "merchant", "amount"}.issubset(header_set):
        return _parse_credit_card_activity(headers, rows)
    if {"transaction_date", "post_date", "type", "details", "amount"}.issubset(header_set):
        return _parse_credit_card_statement(headers, rows)
    if {"effective_date", "activity_type", "net_cash_amount"}.issubset(header_set):
        return _parse_investment_activity(headers, rows)
    if {"date", "transaction", "description", "amount", "balance"}.issubset(header_set):
        return _parse_monthly_statement(headers, rows)
    return _parse_legacy_activity(headers, rows)


def _parse_chequing_activity(headers: list[str], rows: list[list[str]]) -> list[dict]:
    date_idx = _find_exact_col(headers, ["transaction_date"])
    acct_num_idx = _find_exact_col(headers, ["account_number"])
    acct_type_idx = _find_exact_col(headers, ["account_type"])
    type_idx = _find_exact_col(headers, ["transaction_type"])
    sub_type_idx = _find_exact_col(headers, ["transaction_sub_type"])
    status_idx = _find_exact_col(headers, ["status"])
    payee_idx = _find_exact_col(headers, ["payee"])
    amount_idx = _find_exact_col(headers, ["amount"])
    currency_idx = _find_exact_col(headers, ["currency"])
    notes_idx = _find_exact_col(headers, ["notes"])

    transactions = []
    for row in rows:
        if not row or len(row) < 4:
            continue
        tx_date = _parse_date_str(_safe_get(row, date_idx, ""))
        if not tx_date:
            continue

        status = _safe_get(row, status_idx, "").strip().lower()
        if status in SKIPPED_STATUSES:
            continue

        acct_num = _safe_get(row, acct_num_idx, "").strip()
        acct_type = _safe_get(row, acct_type_idx, "Chequing").strip() or "Chequing"
        tx_type = _safe_get(row, type_idx, "").strip()
        sub_type = _safe_get(row, sub_type_idx, "").strip()
        payee = _safe_get(row, payee_idx, "").strip()
        notes = _safe_get(row, notes_idx, "").strip()
        amount = _parse_float(_safe_get(row, amount_idx, "0"))
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"

        if payee:
            merchant = payee
        elif tx_type.lower() == "interest":
            merchant = "Wealthsimple Interest"
        elif sub_type:
            merchant = f"{tx_type} ({sub_type})"
        else:
            merchant = tx_type or "Wealthsimple Chequing"

        desc = " · ".join(part for part in (tx_type, sub_type, payee) if part)
        type_lower = tx_type.lower()
        category_hint = None
        if type_lower in {"internal transfer", "credit card payment"}:
            category_hint = "Transfer"
        elif type_lower in {"interest", "reimbursement"}:
            category_hint = "Income"

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant,
            "currency": currency,
            "description": desc or None,
            "memo": notes or None,
            "pending": status == "pending",
            "category_hint": category_hint,
            "account_id_hint": acct_num,
            "account_type_hint": acct_type,
            "account_name_hint": f"Chequing ({acct_num})" if acct_num else "Chequing",
            "source": "wealthsimple",
        })
    return transactions


def _parse_credit_card_activity(headers: list[str], rows: list[list[str]]) -> list[dict]:
    date_idx = _find_exact_col(headers, ["transaction_date"])
    acct_name_idx = _find_exact_col(headers, ["account_name"])
    type_idx = _find_exact_col(headers, ["transaction_type"])
    status_idx = _find_exact_col(headers, ["status"])
    merchant_idx = _find_exact_col(headers, ["merchant"])
    amount_idx = _find_exact_col(headers, ["amount"])
    currency_idx = _find_exact_col(headers, ["currency"])
    notes_idx = _find_exact_col(headers, ["notes"])
    category_idx = _find_exact_col(headers, ["category"])

    transactions = []
    for row in rows:
        if not row or len(row) < 4:
            continue
        tx_date = _parse_date_str(_safe_get(row, date_idx, ""))
        if not tx_date:
            continue

        status = _safe_get(row, status_idx, "").strip().lower()
        if status in SKIPPED_STATUSES:
            continue

        acct_name = _safe_get(row, acct_name_idx, "").strip() or "Wealthsimple Credit Card"
        tx_type = _safe_get(row, type_idx, "").strip()
        merchant = _safe_get(row, merchant_idx, "").strip()
        amount = _parse_float(_safe_get(row, amount_idx, "0"))
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"
        notes = _safe_get(row, notes_idx, "").strip()
        ws_category = _safe_get(row, category_idx, "").strip().lower()

        if not merchant:
            merchant = f"{acct_name} {tx_type}".strip() if tx_type else acct_name

        category_hint = None
        if tx_type.lower() == "payment":
            category_hint = "Transfer"
        elif ws_category in CREDIT_CARD_CATEGORY_MAP:
            category_hint = CREDIT_CARD_CATEGORY_MAP[ws_category]

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant,
            "currency": currency,
            "description": f"{tx_type}: {merchant}" if tx_type else merchant,
            "memo": notes or None,
            "pending": status == "pending",
            "category_hint": category_hint,
            "account_id_hint": "credit-card",
            "account_type_hint": "Credit Card",
            "account_name_hint": acct_name,
            "source": "wealthsimple",
        })
    return transactions


def _parse_credit_card_statement(headers: list[str], rows: list[list[str]]) -> list[dict]:
    date_idx = _find_exact_col(headers, ["transaction_date"])
    type_idx = _find_exact_col(headers, ["type"])
    details_idx = _find_exact_col(headers, ["details"])
    amount_idx = _find_exact_col(headers, ["amount"])
    currency_idx = _find_exact_col(headers, ["currency"])

    transactions = []
    for row in rows:
        if not row or len(row) < 5:
            continue
        tx_date = _parse_date_str(_safe_get(row, date_idx, ""))
        if not tx_date:
            continue

        tx_type = _safe_get(row, type_idx, "").strip()
        details = _safe_get(row, details_idx, "").strip()
        raw_amount = _parse_float(_safe_get(row, amount_idx, "0"))
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"

        type_lower = tx_type.lower()
        if type_lower in {"payment", "refund", "credit", "cashback"}:
            amount = abs(raw_amount)
        else:
            amount = -abs(raw_amount)

        merchant = details or f"Wealthsimple Credit Card {tx_type}".strip()
        category_hint = "Transfer" if type_lower == "payment" else None

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant,
            "currency": currency,
            "description": f"{tx_type}: {details}" if details else tx_type,
            "category_hint": category_hint,
            "account_id_hint": "credit-card",
            "account_type_hint": "Credit Card",
            "account_name_hint": "Wealthsimple Credit Card",
            "source": "wealthsimple",
        })
    return transactions


def _parse_investment_activity(headers: list[str], rows: list[list[str]]) -> list[dict]:
    date_idx = _find_exact_col(headers, ["effective_date"])
    acct_id_idx = _find_exact_col(headers, ["account_id"])
    acct_name_idx = _find_exact_col(headers, ["account_name"])
    acct_type_idx = _find_exact_col(headers, ["account_type"])
    type_idx = _find_exact_col(headers, ["activity_type"])
    sub_type_idx = _find_exact_col(headers, ["activity_sub_type"])
    desc_idx = _find_exact_col(headers, ["description"])
    symbol_idx = _find_exact_col(headers, ["symbol"])
    amount_idx = _find_exact_col(headers, ["net_cash_amount"])
    currency_idx = _find_exact_col(headers, ["currency"])

    transactions = []
    for row in rows:
        if not row or len(row) < 6:
            continue
        tx_date = _parse_date_str(_safe_get(row, date_idx, ""))
        if not tx_date:
            continue

        activity_type = _safe_get(row, type_idx, "").strip()
        sub_type = _safe_get(row, sub_type_idx, "").strip()
        if sub_type == "-":
            sub_type = ""
        symbol = _safe_get(row, symbol_idx, "").strip()
        description = _safe_get(row, desc_idx, "").strip()
        raw_amount = _safe_get(row, amount_idx, "").strip()
        amount = _parse_float(raw_amount)

        # Non-monetary corporate actions (splits, demergers, listing changes) carry no cash movement.
        if amount == 0.0 and activity_type.lower() == "corporateaction":
            continue

        acct_id = _safe_get(row, acct_id_idx, "").strip()
        acct_name = _safe_get(row, acct_name_idx, "").strip()
        acct_type = _safe_get(row, acct_type_idx, "").strip()
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"

        label_parts = [sub_type or activity_type, symbol]
        merchant = " ".join(p for p in label_parts if p).strip()
        if not merchant:
            merchant = description[:120] if description else "Wealthsimple Activity"
        elif description and not symbol:
            short_desc = description.split(" (executed at ")[0].strip()[:100]
            merchant = f"{merchant} {short_desc}".strip()

        act_lower = activity_type.lower()
        category_hint = None
        if act_lower in {"moneymovement", "fxexchange"}:
            category_hint = "Transfer"
        elif act_lower in {"dividend", "interest", "administrativepayment"}:
            category_hint = "Income"
        elif act_lower in {"fee", "tax"}:
            category_hint = "Fees"

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant[:500],
            "currency": currency,
            "description": description or None,
            "category_hint": category_hint,
            "account_id_hint": acct_id,
            "account_type_hint": acct_type,
            "account_name_hint": acct_name or acct_type or acct_id,
            "source": "wealthsimple",
        })
    return transactions


def _parse_monthly_statement(headers: list[str], rows: list[list[str]]) -> list[dict]:
    date_idx = _find_exact_col(headers, ["date"])
    tx_idx = _find_exact_col(headers, ["transaction"])
    desc_idx = _find_exact_col(headers, ["description"])
    amount_idx = _find_exact_col(headers, ["amount"])
    balance_idx = _find_exact_col(headers, ["balance"])
    currency_idx = _find_exact_col(headers, ["currency"])

    transactions = []
    for row in rows:
        if not row or len(row) < 4:
            continue
        tx_date = _parse_date_str(_safe_get(row, date_idx, ""))
        if not tx_date:
            continue

        tx_code = _safe_get(row, tx_idx, "").strip()
        description = _safe_get(row, desc_idx, "").strip()
        amount = _parse_float(_safe_get(row, amount_idx, "0"))
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"
        balance_str = _safe_get(row, balance_idx, "").strip()

        short_desc = description.split(" (executed at ")[0].strip()[:120]
        merchant = " ".join(part for part in (tx_code, short_desc) if part).strip() or "Wealthsimple Statement"

        code_upper = tx_code.upper()
        category_hint = None
        if code_upper in {"TRFINTF", "TRFOUT", "E_TRFIN", "E_TRFOUT", "EFT", "CON", "DEP", "WD"}:
            category_hint = "Transfer"
        elif code_upper in {"DIV", "INT", "DIST"}:
            category_hint = "Income"
        elif code_upper in {"FEE", "NRT", "TAX"}:
            category_hint = "Fees"

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant[:500],
            "currency": currency,
            "description": description or None,
            "running_balance": _parse_float(balance_str) if balance_str else None,
            "category_hint": category_hint,
            "source": "wealthsimple",
        })
    return transactions


def _parse_legacy_activity(headers: list[str], rows: list[list[str]]) -> list[dict]:
    transactions = []
    date_idx = _find_col(headers, ["date", "transaction date"])
    type_idx = _find_col(headers, ["type", "transaction type"])
    desc_idx = _find_col(headers, ["description"])
    symbol_idx = _find_col(headers, ["symbol", "ticker"])
    amount_idx = _find_col(headers, ["amount", "net amount"])
    currency_idx = _find_col(headers, ["currency"])
    account_idx = _find_col(headers, ["account", "account type"])

    for row in rows:
        if not row or len(row) < 4:
            continue

        raw_date = _safe_get(row, date_idx, "").strip()
        tx_date = _parse_date_str(raw_date)
        if not tx_date:
            continue

        tx_type = _safe_get(row, type_idx, "").strip()
        description = _safe_get(row, desc_idx, "").strip()
        symbol = _safe_get(row, symbol_idx, "").strip()

        merchant = " ".join(filter(None, [tx_type, symbol, description])).strip()
        if not merchant:
            continue

        amount = _parse_float(_safe_get(row, amount_idx, "0"))
        currency = _safe_get(row, currency_idx, "CAD").strip().upper() or "CAD"

        transactions.append({
            "date": tx_date,
            "amount": amount,
            "merchant": merchant,
            "currency": currency,
            "description": description,
            "account_type_hint": _safe_get(row, account_idx, "").strip(),
            "source": "wealthsimple",
        })

    return transactions


def detect_wealthsimple_type(header_row: list[str]) -> str | None:
    """Detect whether this is a holdings or activity export."""
    headers = [h.strip().lower() for h in header_row]
    header_set = set(headers)
    header_str = " ".join(headers)

    if "book value" in header_str or "market value" in header_str:
        return "holdings"
    if {"transaction_date", "account_number", "transaction_type", "amount"}.issubset(header_set):
        return "activity"
    if {"transaction_date", "transaction_type", "merchant", "amount"}.issubset(header_set):
        return "activity"
    if {"transaction_date", "post_date", "type", "details", "amount"}.issubset(header_set):
        return "activity"
    if {"effective_date", "activity_type", "net_cash_amount"}.issubset(header_set):
        return "activity"
    if {"date", "transaction", "description", "amount", "balance"}.issubset(header_set):
        return "activity"
    if "type" in headers and ("amount" in headers or "net amount" in header_str):
        return "activity"
    return None


# ─── Helpers ─────────────────────────────────────────────────────────

def _find_exact_col(headers: list[str], candidates: list[str]) -> int | None:
    for c in candidates:
        for i, h in enumerate(headers):
            if h == c:
                return i
    return None


def _find_col(headers: list[str], candidates: list[str]) -> int | None:
    for c in candidates:
        for i, h in enumerate(headers):
            if c in h:
                return i
    return None


def _safe_get(row: list[str], idx: int | None, default: str = "") -> str:
    if idx is None or idx >= len(row):
        return default
    return row[idx]


def _parse_float(s: str) -> float:
    cleaned = s.replace("$", "").replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _parse_date_str(s: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None
