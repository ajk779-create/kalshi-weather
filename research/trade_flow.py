"""What makers and takers really earned on Kalshi, from real trades.

    python3 research/trade_sample.py TRADES.pkl 900
    python3 research/trade_flow.py TRADES.pkl SERIES.json OUTCOMES.json

SERIES.json is the reply of Kalshi's /series endpoint. OUTCOMES.json caches how each market ended.
Every trade counts once, and trades on the same event are counted together.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pandas as pd

from brain import kalshi as K
from calibration import event_t

SPLIT = "2026-11-27T05"
BANDS = [0, .1, .3, .5, .7, .9, 1]


def outcomes(tickers, cache):
    have = json.load(open(cache)) if os.path.exists(cache) else {}
    todo = [t for t in tickers if t not in have]
    for i in range(0, len(todo), 100):
        part = todo[i:i + 100]
        got = {m["ticker"]: [m["event_ticker"], m.get("result") or "", m["open_time"], m["close_time"]]
               for m in K.get("/markets", {"tickers": ",".join(part), "limit": 1000})["markets"]}
        have.update({t: got.get(t, ["", "", "", ""]) for t in part})
        if i % 2000 == 0:
            json.dump(have, open(cache, "w"))
    json.dump(have, open(cache, "w"))
    return have


def score(d, info):
    """Profit of each side of every trade, after its own fee."""
    s = d.ticker.str.split("-").str[0]
    d = d.assign(series=s, category=s.map(lambda x: info.get(x, {}).get("category")), y=(d.res == "yes").astype(int))
    mult = s.map(lambda x: float(info.get(x, {}).get("fee_multiplier") or 1))
    maker_rate = s.map(lambda x: .0175 if "maker" in info.get(x, {}).get("fee_type", "") else 0.0)
    buy, var = d.taker == "yes", d.p * (1 - d.p) * mult
    d["taker_pnl"] = np.where(buy, d.y - d.p, d.p - d.y) - .07 * var
    d["maker_pnl"] = np.where(buy, d.p - d.y, d.y - d.p) - maker_rate * var
    d["maker_side"] = np.where(buy, "maker sells YES", "maker buys YES")
    d["band"] = pd.cut(np.where(buy, 1 - d.p, d.p), BANDS)
    d["late"] = d.close >= SPLIT
    return d


def line(name, g, col="maker_pnl"):
    if g.event.nunique() >= 40:
        m, t, e = event_t(g[col], g.event)
        print(f"{name:36s} {m:+.4f} t={t:+.2f} events {e:6d} halves {g[~g.late][col].mean():+.3f} {g[g.late][col].mean():+.3f}")


def cells(d, by, min_events):
    """Maker profit by cell: pick on the first half, report the second."""
    rows = []
    for k, g in d.groupby(by, observed=True):
        a, b = g[~g.late], g[g.late]
        if min(a.event.nunique(), b.event.nunique()) >= min_events:
            x, y = event_t(a.maker_pnl, a.event), event_t(b.maker_pnl, b.event)
            rows.append((" | ".join(map(str, k)), x[2], x[0], x[1], y[2], y[0], y[1]))
    r = pd.DataFrame(rows, columns=["cell", "ev1", "pnl1", "t1", "ev2", "pnl2", "t2"])
    f = r[(r.pnl1 > 0) & (r.t1 > 1.5)].sort_values("t2", ascending=False)
    print(f"\n{'+'.join(by)}: {len(r)} cells, {len(f)} pass the first half and then average {f.pnl2.mean():+.4f}")
    print(f.round(3).to_string(index=False))


def main():
    d = pd.read_pickle(sys.argv[1])
    d = d[~d.ticker.str.startswith("KXMVE")]
    keep = np.random.RandomState(0).choice(sorted(d.moment.unique()), min(400, d.moment.nunique()), replace=False)
    d = d[d.moment.isin(keep)].copy()
    o = outcomes(sorted(d.ticker.unique()), sys.argv[3])
    d["event"], d["res"], d["close"] = (d.ticker.map(lambda t, i=i: o[t][i]) for i in (0, 1, 3))
    d = score(d[d.res.isin(["yes", "no"])], {s["ticker"]: s for s in json.load(open(sys.argv[2]))["series"]})
    print(len(d), "trades")
    line("all makers", d)
    line("all takers", d, "taker_pnl")
    for c, g in d.groupby("category"):
        line(f"makers, {c}", g)
    cells(d, ["category", "maker_side", "band"], 25)
    cells(d, ["series"], 20)


if __name__ == "__main__":
    main()
