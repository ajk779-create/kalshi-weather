"""When should the diesel bets go in? Minute-by-minute quotes for every settled KXDIESELD contract.

    python3 research/diesel_timing.py CACHE.json      # the first run downloads for about 20 minutes

GitHub never starts a run at an exact minute, and a single start time can look good by luck (5.4 hours made
+6.6c, its neighbours +4.3 to +5.4c). So each schedule is scored as the average over nearby start times.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/research"]
from archive import row, ts
from brain import kalshi as K

SIX_PM = np.arange(5.0, 5.85, 0.1)                            # hours before close
LATE = [(2.0, 1.0), (2.15, 1.1), (2.3, 1.2)]                  # the 02:07 and 03:07 UTC runs, as GitHub really starts them


def download(cache):
    """{ticker: [event, settled yes, close, [[time, bid, ask], ...]]} for the last 8 hours of each contract."""
    done = json.load(open(cache)) if os.path.exists(cache) else {}
    live = {m["ticker"] for m in K.markets("KXDIESELD", "settled")}
    old = K.paged("/historical/markets", "markets", {"series_ticker": "KXDIESELD", "limit": 1000})
    todo = {m["ticker"]: m for m in [*old, *K.markets("KXDIESELD", "settled")] if m.get("result") in ("yes", "no")}
    for i, (t, m) in enumerate(todo.items()):
        if t in done:
            continue
        close = ts(m["close_time"])
        path = f"/series/KXDIESELD/markets/{t}/candlesticks" if t in live else f"/historical/markets/{t}/candlesticks"
        d = K.get(path, {"start_ts": close - 8 * 3600, "end_ts": close, "period_interval": 1}, missing_ok=True)
        q = [row(m, c, close) for c in (d or {}).get("candlesticks", [])]
        done[t] = [m["event_ticker"], int(m["result"] == "yes"), close, [[r["t"], r["bid"], r["ask"]] for r in q]]
        if i % 100 == 0:
            json.dump(done, open(cache, "w"))
    json.dump(done, open(cache, "w"))
    return done


def favourites(data, hours):
    """What one run would buy: the 70-98c side at the last quote before it, if the spread is 5c or less."""
    out = []
    for t, (event, yes, close, q) in data.items():
        i = np.searchsorted([x[0] for x in q], close - hours * 3600, side="right") - 1
        if i < 0 or not (q[i][1] > 0 and q[i][2] < 1 and q[i][2] - q[i][1] <= 0.0501):
            continue
        for price, win in ((q[i][2], yes), (1 - q[i][1], 1 - yes)):
            if 0.70 - 1e-6 <= price <= 0.98 + 1e-6:
                fee = 0.07 * price * (1 - price)
                out.append((t, event, price, win, win - price - fee, win / (price + fee) - 1))
    return pd.DataFrame(out, columns=["ticker", "event", "price", "win", "pnl", "per_dollar"])


def schedule(runs, once_per_evening):
    """Bets from several runs, given each run's favourites. Never the same contract twice."""
    held, bets = runs[0].iloc[:0], []
    key = "event" if once_per_evening else "ticker"
    for r in runs:
        r = r[~r[key].isin(held[key])]
        bets.append(r)
        held = pd.concat([held, r])
    return pd.concat(bets)


def main():
    data = download(sys.argv[1])
    date = lambda event: pd.to_datetime(event.split("-")[1], format="%y%b%d")
    days = sorted({v[0] for v in data.values()}, key=date)
    at = {h: favourites(data, h) for h in {*SIX_PM, *(h for pair in LATE for h in pair)}}
    late = [[at[a], at[b]] for a, b in LATE]
    plans = {"both late runs (before Dec 26)": [schedule(x, False) for x in late],
             "6 PM only": [at[h] for h in SIX_PM],
             "6 PM, late runs as backup": [schedule([at[h], *x], True) for h in SIX_PM for x in late],
             "6 PM and both late runs": [schedule([at[h], *x], False) for h in SIX_PM for x in late]}
    print(f"{len(data)} contracts, {len(days)} days, {days[0]} to {days[-1]}")
    tstat = lambda x: x.mean() / (x.std(ddof=1) / len(x) ** 0.5)
    first = None
    for name, many in plans.items():
        avg = lambda f: np.mean([f(b) for b in many])
        daily = np.mean([b.groupby("event").pnl.sum().reindex(days, fill_value=0) for b in many], axis=0)
        print(f"{name:32s} {avg(len):4.0f} bets, {avg(lambda b: (1 - b.win).sum()):4.1f} lost, {avg(lambda b: b.pnl.mean()) * 100:+.1f}c each, "
              f"{daily.mean() * 100:+.1f}c a day (t {tstat(daily):.1f}); $1 on each: {avg(lambda b: b.per_dollar.sum()):+.2f}")
        if first is None:
            first = daily
        else:
            print(f"    against the first schedule: {(daily - first).mean() * 100:+.1f}c a day (t {tstat(daily - first):.1f})")
        month = pd.DatetimeIndex([date(d) for d in days]).strftime("%b")
        print("    " + ", ".join(f"{m} ${daily[month == m].sum():+.2f}" for m in dict.fromkeys(month)))


if __name__ == "__main__":
    main()
