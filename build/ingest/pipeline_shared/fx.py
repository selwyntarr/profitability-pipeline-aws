from . import config


def to_gbp(amount: float, currency: str) -> float:
    rates = config.load("fx_rates")["rates_to_gbp"]
    code = (currency or "").upper()
    if code not in rates:
        raise ValueError(f"unknown currency: {currency!r}")
    return round(amount * rates[code], 4)
