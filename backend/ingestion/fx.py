"""
Bank of Canada FX rate fetcher.

Uses the BoC Valet API to get daily exchange rates.
Docs: https://www.bankofcanada.ca/valet/docs

Note: Rates have a one-business-day lag and don't cover crypto or minor currencies.
"""
import httpx
from datetime import date
from sqlalchemy.orm import Session
from backend.db.models import FxRate


# BoC series for major currencies against CAD
BOC_SERIES = {
    "USD": "FXUSDCAD",
    "EUR": "FXEURCAD",
    "GBP": "FXGBPCAD",
}

VALET_BASE = "https://www.bankofcanada.ca/valet/observations"


def _parse_valet_observation(data: dict, series: str) -> tuple[float, date] | None:
    observations = data.get("observations", [])
    if not observations:
        return None
    latest = observations[-1]
    rate_str = latest.get(series, {}).get("v")
    date_str = latest.get("d")
    if not rate_str:
        return None
    obs_date = date.today()
    if date_str:
        try:
            obs_date = date.fromisoformat(date_str)
        except ValueError:
            pass
    return float(rate_str), obs_date


async def fetch_rate(from_currency: str, to_currency: str = "CAD") -> float | None:
    """Fetch the latest FX rate from Bank of Canada (async)."""
    if from_currency.upper() == to_currency.upper():
        return 1.0
    if to_currency.upper() != "CAD":
        return None

    series = BOC_SERIES.get(from_currency.upper())
    if not series:
        return None

    url = f"{VALET_BASE}/{series}/json"
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(url, params={"recent": 1}, timeout=5)
            resp.raise_for_status()
            parsed = _parse_valet_observation(resp.json(), series)
            return parsed[0] if parsed else None
        except Exception:
            return None


def fetch_rate_sync(from_currency: str, to_currency: str = "CAD") -> tuple[float, date] | None:
    """Fetch the latest FX rate from Bank of Canada synchronously."""
    if from_currency.upper() == to_currency.upper():
        return 1.0, date.today()
    if to_currency.upper() != "CAD":
        return None

    series = BOC_SERIES.get(from_currency.upper())
    if not series:
        return None

    url = f"{VALET_BASE}/{series}/json"
    try:
        resp = httpx.get(url, params={"recent": 1}, timeout=4)
        resp.raise_for_status()
        return _parse_valet_observation(resp.json(), series)
    except Exception:
        return None


def get_rate_info_sync(
    from_currency: str,
    to_currency: str = "CAD",
    db: Session | None = None,
    allow_fetch: bool = True,
) -> dict:
    """
    Get FX rate + metadata synchronously, checking DB cache first.

    Returns {"rate": float, "rate_date": str | None, "source": str}.
    """
    src = (from_currency or "CAD").upper()
    dst = (to_currency or "CAD").upper()
    if src == dst:
        return {"rate": 1.0, "rate_date": date.today().isoformat(), "source": "identity"}

    today = date.today()
    if db is not None:
        cached = (
            db.query(FxRate)
            .filter(
                FxRate.from_currency == src,
                FxRate.to_currency == dst,
            )
            .order_by(FxRate.rate_date.desc())
            .first()
        )
        # Reuse rate fetched within the last 3 days (covers weekends/holidays)
        if cached and (today - cached.rate_date).days <= 3:
            return {
                "rate": float(cached.rate),
                "rate_date": cached.rate_date.isoformat(),
                "source": cached.source or "bank_of_canada",
            }
    else:
        cached = None

    if allow_fetch:
        fetched = fetch_rate_sync(src, dst)
        if fetched is not None:
            rate, obs_date = fetched
            if db is not None:
                existing = (
                    db.query(FxRate)
                    .filter(
                        FxRate.from_currency == src,
                        FxRate.to_currency == dst,
                        FxRate.rate_date == obs_date,
                    )
                    .first()
                )
                if existing:
                    existing.rate = rate
                else:
                    db.add(FxRate(
                        from_currency=src,
                        to_currency=dst,
                        rate=rate,
                        rate_date=obs_date,
                        source="bank_of_canada",
                    ))
                db.commit()
            return {
                "rate": round(rate, 4),
                "rate_date": obs_date.isoformat(),
                "source": "bank_of_canada",
            }

    if cached is not None:
        return {
            "rate": float(cached.rate),
            "rate_date": cached.rate_date.isoformat(),
            "source": f"{cached.source or 'cached'}_stale",
        }

    return {"rate": 1.0, "rate_date": None, "source": "fallback_1to1"}


async def get_rate(from_currency: str, to_currency: str = "CAD", db: Session | None = None) -> float:
    """
    Get FX rate, checking DB cache first.

    Returns 1.0 for CAD->CAD. Returns cached rate if fresh (today).
    Fetches from BoC if stale or missing.
    """
    from_currency = from_currency.upper()
    to_currency = to_currency.upper()

    if from_currency == to_currency:
        return 1.0

    # Check cache
    if db:
        cached = (
            db.query(FxRate)
            .filter(
                FxRate.from_currency == from_currency,
                FxRate.to_currency == to_currency,
                FxRate.rate_date == date.today(),
            )
            .first()
        )
        if cached:
            return cached.rate

    # Fetch fresh rate
    rate = await fetch_rate(from_currency, to_currency)
    if rate is None:
        if db:
            fallback = (
                db.query(FxRate)
                .filter(
                    FxRate.from_currency == from_currency,
                    FxRate.to_currency == to_currency,
                )
                .order_by(FxRate.rate_date.desc())
                .first()
            )
            if fallback:
                return fallback.rate
        return 1.0

    if db:
        db.add(FxRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=rate,
            rate_date=date.today(),
            source="bank_of_canada",
        ))
        db.commit()

    return rate


def convert(amount: float, from_currency: str, rate: float) -> float:
    """Convert an amount to CAD using a given rate."""
    if (from_currency or "CAD").upper() == "CAD":
        return round(amount, 2)
    return round(amount * rate, 2)
