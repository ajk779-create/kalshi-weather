"""Resting-order simulation. An order counts as filled only if a later trade printed strictly
through its price before the cutoff. A trade exactly at our price may have filled someone else."""
import glob

import numpy as np
import pandas as pd

from calibration import event_t


def load(folder, only=None):
    fs = glob.glob(f"{folder}/*.pkl")
    d = pd.concat([x for x in (pd.read_pickle(f) for f in fs) if len(x)], ignore_index=True)
    return d if only is None else d[d.series.isin(only)]


def orders(d, h0, max_spread=0.15):
    """One YES-seller and one YES-buyer order per market, placed h0 hours before the cutoff."""
    d = d.sort_values(["ticker", "t"])
    before = d[(d.cut - d.t >= h0 * 3600) & (d.cut - d.t < (h0 + 3) * 3600)].drop_duplicates("ticker", keep="last")
    q = before[(before.bid > 0) & (before.ask < 1) & (before.ask > before.bid) & (before.ask - before.bid <= max_spread)]
    later = d.merge(q[["ticker", "t"]].rename(columns={"t": "t0"}), on="ticker")
    later = later[later.t > later.t0].groupby("ticker").agg(hi=("hi", "max"), lo=("lo", "min"), later_vol=("vol", "sum"))
    q = q.drop(columns=["hi", "lo"]).merge(later, left_on="ticker", right_index=True, how="left")
    out = []
    for name, sell in (("sell YES", True), ("buy YES", False)):
        for improve in (0, 1):
            x = q[(q.ask - q.bid) >= (0.0199 if improve else 0)].copy()
            x["limit"] = (x.ask - improve * .01 if sell else x.bid + improve * .01).round(4)
            x["filled"] = (x.hi > x.limit + 1e-9) if sell else (x.lo < x.limit - 1e-9)
            rate = np.where(x.fee_type.str.contains("maker"), .0175, 0) * x.mult
            x["pnl"] = (x.limit - x.y if sell else x.y - x.limit) - rate * x.limit * (1 - x.limit)
            out.append(x.assign(order=name, improve=improve))
    return pd.concat(out, ignore_index=True)


def table(x, by, min_events=20):
    rows = []
    for k, g in x.groupby(by, observed=True):
        f = g[g.filled]
        if f.event.nunique() < min_events:
            continue
        m, t, n = event_t(f.pnl, f.event)
        rows.append((*(k if isinstance(k, tuple) else (k,)), len(g), round(len(f) / len(g), 2), n, f.limit.mean(), m, t))
    return pd.DataFrame(rows, columns=[*by, "orders", "fill", "events", "limit", "pnl", "t"])
