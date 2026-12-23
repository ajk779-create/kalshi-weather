"""Is a price wrong on average? Tests every series and price band, after real fees.

Trades are simulated exactly as an account would make them: buy YES at the ask or NO at
1 - bid, pay the taker fee, hold to settlement, at most one entry per market. Results are
averaged per event first, because contracts on one event win and lose together.
"""
import glob
import json
import sys

import numpy as np
import pandas as pd

BANDS = [0, .03, .06, .10, .15, .25, .40, .60, .75, .85, .90, .94, .97, 1.0]


def load(folder):
    rows = []
    for f in glob.glob(f"{folder}/*.json"):
        rows += json.load(open(f))
    return pd.DataFrame(rows)


def event_t(pnl, event):
    """Mean P&L per contract with an event-clustered t statistic."""
    pnl = np.asarray(pnl, float)
    mean = pnl.mean()
    g = pd.Series(pnl - mean).groupby(np.asarray(event)).sum()
    n = len(g)
    se = np.sqrt((g**2).sum() * n / max(n - 1, 1)) / len(pnl)
    return mean, (mean / se if se > 0 else np.nan), n


def long_form(d, taker=0.07):
    """Both sides of every quote as separate candidate trades."""
    out = []
    for side in ("YES", "NO"):
        p = d.ask if side == "YES" else 1 - d.bid
        x = d.assign(side=side, price=p, win=d.y if side == "YES" else 1 - d.y)
        x = x[(x.price > 0.005) & (x.price < 0.995)]
        x["pnl"] = x.win - x.price - taker * x.get("mult", 1) * x.price * (1 - x.price)
        out.append(x)
    return pd.concat(out, ignore_index=True)


def table(x, by, min_events=25):
    r = []
    for k, g in x.groupby(by, observed=True):
        m, t, n = event_t(g.pnl, g.event)
        if n >= min_events:
            r.append((*(k if isinstance(k, tuple) else (k,)), len(g), n, g.price.mean(), g.win.mean(), m, t))
    return pd.DataFrame(r, columns=[*by, "n", "events", "price", "win", "pnl", "t"])


def first_entry(x, by):
    """The first time each market qualifies, since a real account would already hold it afterwards."""
    return x.sort_values("t").drop_duplicates(["ticker", "side", *by])
