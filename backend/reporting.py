"""Shared cash-flow reporting and recurring detection.

One definition of spending for the dashboard, briefings, and chat tools:

- Inclusive ``[start, end]`` date range.
- Only on-budget, non-investment accounts are eligible (rows with no
  account are kept for legacy/imported data).
- Split parents are excluded; their children carry the amounts.
- ``Transfer`` rows are excluded from income/spending totals (they move
  money between accounts) but remain in ``transactions`` for explicit
  browsing by callers that ask for them.
- Pending rows are included in totals (matching the previous dashboard
  and briefing behaviour) and are also reported separately via
  ``pending_income`` / ``pending_spending`` so readers can distinguish
  settled money from pending money.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import mean, median

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from backend.db.models import Account, AccountType, Transaction

INVESTMENT_ACCOUNT_TYPES = {
    AccountType.TFSA,
    AccountType.RRSP,
    AccountType.FHSA,
    AccountType.MARGIN,
    AccountType.CRYPTO,
}

TRANSFER_CATEGORY = "Transfer"


def is_transfer_category(category) -> bool:
    return (category or "").strip().lower() == TRANSFER_CATEGORY.lower()


def is_transfer(tx) -> bool:
    return is_transfer_category(tx.category)


def merchant_name(tx) -> str:
    return tx.normalized_merchant or tx.merchant or "Unknown"


def merchant_key(tx) -> str:
    return (tx.normalized_merchant or tx.merchant or "").strip().lower()


def budget_transaction_query(db: Session, *, include_off_budget: bool = False):
    """Transactions eligible for cash-flow/budget reporting.

    ``include_off_budget=True`` (explicit browsing/search only, never
    totals) drops the ``on_budget`` filter but still excludes investment
    account types — matching the ledger's ``include_off_budget`` semantics
    and the pre-unification chat search behaviour.
    """
    eligible_no_account = Transaction.account_id.is_(None)
    if include_off_budget:
        account_filter = or_(
            eligible_no_account,
            Account.account_type.notin_(INVESTMENT_ACCOUNT_TYPES),
        )
    else:
        account_filter = or_(
            eligible_no_account,
            and_(
                Account.account_type.notin_(INVESTMENT_ACCOUNT_TYPES),
                Account.on_budget.is_(True),
            ),
        )
    return (
        db.query(Transaction)
        .outerjoin(Account, Transaction.account_id == Account.id)
        .filter(account_filter, Transaction.split_parent.is_(False))
    )


@dataclass
class CashFlow:
    start: date
    end: date
    # All eligible rows in range (including transfers and pending rows).
    transactions: list = field(default_factory=list)
    income: float = 0.0
    spending: float = 0.0
    pending_income: float = 0.0
    pending_spending: float = 0.0
    transfer_count: int = 0
    category_totals: dict = field(default_factory=dict)
    merchant_totals: dict = field(default_factory=dict)
    daily_spending: dict = field(default_factory=dict)

    @property
    def expenses(self) -> float:
        return self.spending

    @property
    def net(self) -> float:
        return round(self.income - self.spending, 2)

    @property
    def net_cash_flow(self) -> float:
        return self.net

    @property
    def transfer_transactions(self) -> list:
        return [tx for tx in self.transactions if is_transfer(tx)]

    @property
    def non_transfer_transactions(self) -> list:
        return [tx for tx in self.transactions if not is_transfer(tx)]

    @property
    def spending_transactions(self) -> list:
        return [tx for tx in self.transactions if tx.amount < 0 and not is_transfer(tx)]

    @property
    def income_transactions(self) -> list:
        return [tx for tx in self.transactions if tx.amount > 0 and not is_transfer(tx)]

    @property
    def pending_count(self) -> int:
        return sum(1 for tx in self.transactions if tx.pending)

    def __getitem__(self, key):
        aliases = {"expenses": "spending", "net_cash_flow": "net"}
        return getattr(self, aliases.get(key, key))

    def get(self, key, default=None):
        try:
            return self[key]
        except AttributeError:
            return default


def cash_flow(db: Session, start: date, end: date) -> CashFlow:
    """Income/spending/net for the inclusive range, per the module rules."""
    if start > end:
        raise ValueError("start must be on or before end")
    txs = (
        budget_transaction_query(db)
        .filter(Transaction.date >= start, Transaction.date <= end)
        .order_by(Transaction.date.asc(), Transaction.id.asc())
        .all()
    )

    result = CashFlow(start=start, end=end, transactions=list(txs))
    category_totals: dict[str, dict] = defaultdict(lambda: {"amount": 0.0, "count": 0})
    merchant_totals: dict[str, dict] = defaultdict(lambda: {"amount": 0.0, "count": 0})
    daily_spending: dict[str, float] = defaultdict(float)

    for tx in txs:
        if is_transfer(tx):
            result.transfer_count += 1
            continue
        if tx.amount > 0:
            result.income += tx.amount
            if tx.pending:
                result.pending_income += tx.amount
        elif tx.amount < 0:
            amount = abs(tx.amount)
            result.spending += amount
            if tx.pending:
                result.pending_spending += amount
            category = tx.category or "Other"
            category_totals[category]["amount"] += amount
            category_totals[category]["count"] += 1
            name = merchant_name(tx)
            merchant_totals[name]["amount"] += amount
            merchant_totals[name]["count"] += 1
            daily_spending[tx.date.isoformat()] += amount

    result.category_totals = dict(category_totals)
    result.merchant_totals = dict(merchant_totals)
    result.daily_spending = {k: round(v, 2) for k, v in sorted(daily_spending.items())}
    return result


@dataclass
class RecurringSeries:
    merchant: str  # grouping key (lowercased normalized merchant)
    display_name: str  # normalized merchant (or raw) of the last row
    raw_name: str  # raw merchant of the last row
    category: str
    avg_amount: float  # signed mean amount
    typical_amount: float  # abs(avg_amount)
    cadence_days: int
    count: int
    last_seen: date
    next_estimated: date
    currency: str
    is_outflow: bool
    transactions: tuple = ()

    @property
    def annual_cost(self) -> float:
        return round(abs(self.avg_amount) * (365 / self.cadence_days), 2) if self.cadence_days else 0.0

    def __getitem__(self, key):
        aliases = {"typical_amount": "typical_amount", "last_charge": "last_seen"}
        value = getattr(self, aliases.get(key, key))
        if key == "last_charge":
            return value.isoformat()
        return value

    def get(self, key, default=None):
        try:
            return self[key]
        except AttributeError:
            return default


def detect_recurring(
    transactions,
    as_of: date | None = None,
    min_occurrences: int = 3,
    tolerance: float = 0.15,
    min_cadence_days: int = 5,
    max_cadence_days: int = 45,
) -> list[RecurringSeries]:
    """Detect recurring series from eligible rows.

    Pure: takes rows and an as-of date, returns series. Transfer rows and
    split parents are dropped row-by-row (a transfer sharing a merchant
    name with real bills no longer suppresses the series), rows after
    ``as_of`` are ignored, and inflows/outflows never group together.
    """
    groups: dict[tuple[str, bool], list] = defaultdict(list)
    for tx in transactions:
        if tx.split_parent or is_transfer(tx) or tx.amount == 0:
            continue
        if as_of is not None and tx.date > as_of:
            continue
        key = merchant_key(tx)
        if not key:
            continue
        groups[(key, tx.amount < 0)].append(tx)

    detected: list[RecurringSeries] = []
    for (merchant, is_outflow), items in groups.items():
        if len(items) < min_occurrences:
            continue
        items.sort(key=lambda t: t.date)
        intervals = [(items[i].date - items[i - 1].date).days for i in range(1, len(items))]
        if not intervals:
            continue
        cadence = median(intervals)
        if cadence < min_cadence_days or cadence > max_cadence_days:
            continue
        avg_amt = mean([t.amount for t in items])
        if avg_amt == 0:
            continue
        if not all(abs(t.amount - avg_amt) / abs(avg_amt) <= tolerance for t in items):
            continue
        cadence_days = int(round(cadence))
        last = items[-1]
        detected.append(RecurringSeries(
            merchant=merchant,
            display_name=merchant_name(last),
            raw_name=last.merchant or merchant_name(last),
            category=last.category or "Other",
            avg_amount=round(avg_amt, 2),
            typical_amount=round(abs(avg_amt), 2),
            cadence_days=cadence_days,
            count=len(items),
            last_seen=last.date,
            next_estimated=last.date + timedelta(days=cadence_days),
            currency=last.currency or "CAD",
            is_outflow=is_outflow,
            transactions=tuple(items),
        ))

    detected.sort(key=lambda s: abs(s.avg_amount), reverse=True)
    return detected
