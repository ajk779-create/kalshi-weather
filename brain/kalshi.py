"""Read-only client for Kalshi's public market data.

Every call either returns complete data or raises KalshiError. Callers must not trade
on a partial or failed download.
"""
import fcntl
import os
import tempfile
import threading
import time

import requests

BASE = "https://external-api.kalshi.com/trade-api/v2"


class KalshiError(RuntimeError):
    pass


_local = threading.local()
MIN_GAP = 0.45  # Kalshi throttles unauthenticated callers above roughly 2 requests/second
_SLOT = os.path.join(tempfile.gettempdir(), "kalshi_brain_next_slot")


def _pace():
    """Wait for our turn. The next free slot lives in a locked file so parallel jobs share one limit."""
    with open(_SLOT, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            slot = float(f.read() or 0)
        except ValueError:
            slot = 0.0
        now = time.time()
        slot = now if slot < now or slot > now + 120 else slot
        f.seek(0)
        f.truncate()
        f.write(repr(slot + MIN_GAP))
    time.sleep(max(0, slot - now))


def _session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
    return _local.s


def get(path: str, params: dict | None = None, tries: int = 9, timeout: int = 30, missing_ok: bool = False):
    err = None
    for i in range(tries):
        _pace()
        try:
            r = _session().get(f"{BASE}{path}", params=params, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404 and missing_ok:
                return None
            err = f"HTTP {r.status_code}: {r.text[:200]}"
            if r.status_code not in (429, 500, 502, 503, 504):
                break
        except (requests.RequestException, ValueError) as e:
            err = repr(e)
        time.sleep(min(0.5 * 2**i, 10))
    raise KalshiError(f"GET {path} {params}: {err}")


def paged(path: str, key: str, params: dict, max_pages: int = 200) -> list:
    out, cursor = [], None
    for _ in range(max_pages):
        q = dict(params)
        if cursor:
            q["cursor"] = cursor
        d = get(path, q)
        out += d.get(key) or []
        cursor = d.get("cursor")
        if not cursor:
            return out
    raise KalshiError(f"GET {path}: more than {max_pages} pages")


def num(v) -> float:
    """API numbers arrive as strings, floats or null."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def markets(series: str, status: str = "open") -> list:
    return paged("/markets", "markets", {"series_ticker": series, "status": status, "limit": 1000})


def market(ticker: str) -> dict | None:
    """A market by ticker, falling back to the archive once Kalshi has moved it there."""
    d = get(f"/markets/{ticker}", missing_ok=True) or get(f"/historical/markets/{ticker}", missing_ok=True)
    return d.get("market") if d else None


def trades(ticker: str, min_ts: int) -> list:
    """Every public trade since min_ts. Block trades are negotiated off-book, so they are dropped."""
    t = paged("/markets/trades", "trades", {"ticker": ticker, "min_ts": int(min_ts), "limit": 1000})
    return [x for x in t if not x.get("is_block_trade")]


def series_fee(series: str) -> tuple[str, float]:
    s = get(f"/series/{series}")["series"]
    return s.get("fee_type") or "quadratic", float(s.get("fee_multiplier") or 1)


def quote(m: dict) -> dict:
    """Best bid/ask with an empty side reported as NaN rather than as 0 or 1."""
    b, a = num(m.get("yes_bid_dollars")), num(m.get("yes_ask_dollars"))
    b = b if 0 < b < 1 else float("nan")
    a = a if 0 < a < 1 else float("nan")
    return {
        "yes_bid": b, "yes_ask": a, "yes_mid": (a + b) / 2, "spread": a - b,
        "volume": num(m.get("volume_fp")), "volume_24h": num(m.get("volume_24h_fp")),
        "open_interest": num(m.get("open_interest_fp")),
    }
