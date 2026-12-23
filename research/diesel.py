"""The diesel evidence, end to end: what the evening runs would have bought, and whether anyone could have.

    python3 research/archive.py DIR 48 KXDIESELD          # hourly quotes for every settled market
    python3 research/diesel.py DIR/KXDIESELD.json [more.json ...] TRADES.json

Entry copies strategies/fuel/run_fuel.py: at 02:07 and 03:07 UTC, buy the 70-98 cent side when the
spread is 5 cents or less, once per market. Trades are then downloaded to see how many contracts
really changed hands at that price or better before the close. TRADES.json caches them.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/research"]
from archive import ts
from brain import kalshi as K
from calibration import event_t, long_form

RUNS = (2.12, 3.12)  # hours after midnight UTC


def load(paths):
    rows = []
    for p in paths:
        r = json.load(open(p))
        rows += r["rows"] if isinstance(r, dict) else r
    d = pd.DataFrame(rows).drop_duplicates(["ticker", "t"])
    d["day"] = pd.to_datetime(d.event.str.split("-").str[1], format="%y%b%d")
    d["hour"] = (d.t - d.day.astype("int64") // 10 ** (9 if d.day.dtype == "datetime64[ns]" else 6 if d.day.dtype == "datetime64[us]" else 0)) / 3600
    return d


def bets(d, runs=RUNS, max_age=3):
    q = d[(d.ask - d.bid <= 0.0501) & (d.bid > 0) & (d.ask < 1) & (d.t < d.close)]
    out, held = [], set()
    for h in runs:
        z = q[(q.hour <= h) & (q.hour > h - max_age)].sort_values("t").drop_duplicates("ticker", keep="last")
        x = long_form(z)
        x = x[x.price.between(0.70, 0.98) & ~x.ticker.isin(held)]
        held |= set(x.ticker)
        out.append(x)
    x = pd.concat(out, ignore_index=True)
    x["pnl"] = x.win - x.price - 0.07 * x.price * (1 - x.price)
    return x


def add_fillable(x, cache):
    """Contracts that really traded on our side, at our price or up to a cent worse, after the run."""
    tr = json.load(open(cache)) if os.path.exists(cache) else {}
    for t in x.ticker:
        if t not in tr:
            tr[t] = list(K.paged("/markets/trades", "trades", {"ticker": t, "limit": 1000})) or \
                list(K.paged("/historical/trades", "trades", {"ticker": t, "limit": 1000}))
    json.dump(tr, open(cache, "w"))
    n = []
    for r in x.itertuples():
        side = r.side.lower()
        n.append(sum(K.num(t["count_fp"]) for t in tr[r.ticker]
                     if t["taker_side"] == side and not t.get("is_block_trade") and r.t <= ts(t["created_time"]) <= r.close
                     and K.num(t[f"{side}_price_dollars"]) <= r.price + 0.0101))
    return x.assign(fillable=n)


def show(name, x):
    m, t, e = event_t(x.pnl, x.day)
    print(f"{name:34s} {m:+.4f} per contract, t={t:+.2f}, {len(x)} contracts, {e} days, won {x.win.mean():.1%} at {x.price.mean():.3f}")


if __name__ == "__main__":
    d = load(sys.argv[1:-1])
    for h in (-0.88, 1.12, 2.12, 3.12):
        show(f"one run at {h:+.2f}h from 00:00 UTC", bets(d, (h,)))
    x = add_fillable(bets(d), sys.argv[-1])
    show("the strategy", x)
    show("  could really have been filled", x[x.fillable > 0])
    for month, g in x.groupby(x.day.dt.strftime("%Y-%m")):
        show(f"  {month}", g)
    for cap in (1, 10, 25, 100):
        n = np.minimum(np.floor(x.fillable * 0.25), cap)
        day = (x.pnl * n).groupby(x.day).sum().sort_index()
        cum = day.cumsum()
        print(f"up to {cap:3d} contracts a bet: ${day.mean():+.2f} a day on ${(x.price * n).groupby(x.day).sum().mean():.0f}, "
              f"worst day ${day.min():.0f}, worst losing stretch ${(cum.cummax().clip(lower=0) - cum).max():.0f}")
