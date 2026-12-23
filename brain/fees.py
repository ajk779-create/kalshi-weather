"""Kalshi trading fees.

Trade fee  = rate * multiplier * contracts * price * (1 - price)
  taker rate 0.07 on every quadratic series
  maker rate 0.0175, only on series whose fee_type is quadratic_with_maker_fees
Direct accounts are rounded up to $0.0001, not to a whole cent
(https://docs.kalshi.com/getting_started/fee_rounding).
"""
import math

TAKER_RATE = 0.07
MAKER_RATE = 0.0175


def _ceil_centicent(x: float) -> float:
    return math.ceil(round(x * 1e4, 6)) / 1e4


def taker_fee(price: float, contracts: float = 1, multiplier: float = 1.0) -> float:
    return _ceil_centicent(TAKER_RATE * multiplier * contracts * price * (1 - price))


def maker_fee(price: float, fee_type: str, contracts: float = 1, multiplier: float = 1.0) -> float:
    if "maker_fees" not in (fee_type or ""):
        return 0.0
    return _ceil_centicent(MAKER_RATE * multiplier * contracts * price * (1 - price))
