"""Find-then-verify on Polymarket. Prices are midpoints, so every buy also pays half a spread.

An empty book has a midpoint of 50 cents that nobody can trade at, which makes every longshot prop
look like a gift. So a market needs real volume, and its price must have left 50 cents already.
"""
import sys

import numpy as np
import pandas as pd

from calibration import event_t, load

SPLIT = pd.Timestamp("2026-10-20").timestamp()
MIN_VOLUME = 2000
BANDS = [0, .05, .1, .2, .3, .4, .5, .6, .7, .8, .9, .95, 1]


def rate_of(fee):
    if fee in ("none", "zero_fees"):
        return 0.0
    return .01 if any(k in fee for k in ("politic", "econom", "cultur", "weather", "mention")) else .05


def entries(d, lead_h, half_spread=0.01):
    """One price per market: the last one at least lead_h hours before the game or scheduled end."""
    d = d.assign(cut=d.game.fillna(d.sched)).sort_values("t")
    d["awake"] = (abs(d.p - .5) > .02).groupby(d.id).cummax()
    d = d[d.awake & (d.vol >= MIN_VOLUME)]
    x = d[(d.t <= d.cut - lead_h * 3600) & (d.t < d.close)]
    x = x.sort_values("t").drop_duplicates("id", keep="last")
    x = x[(x.cut - x.t) < (lead_h + 14) * 3600]
    rate = x.fee.map(rate_of)
    out = []
    for side, p, w in (("YES", x.p, x.y), ("NO", 1 - x.p, 1 - x.y)):
        q = p + half_spread
        out.append(x.assign(side=side, price=q, pnl=w - q - rate * q * (1 - q)))
    e = pd.concat(out, ignore_index=True)
    return e[(e.price > .02) & (e.price < .98)]


def verify(e, by, min_events=20, min_t=1.5):
    rows = []
    for k, g in e.groupby(by, observed=True):
        a, b = g[g.close < SPLIT], g[g.close >= SPLIT]
        if a.event.nunique() < min_events or b.event.nunique() < min_events:
            continue
        ma, ta, na = event_t(a.pnl, a.event)
        mb, tb, nb = event_t(b.pnl, b.event)
        rows.append((*k, na, ma, ta, nb, mb, tb))
    r = pd.DataFrame(rows, columns=[*by, "n1", "pnl1", "t1", "n2", "pnl2", "t2"])
    f = r[(r.pnl1 > 0) & (r.t1 > min_t)]
    print(f"{by}: {len(r)} cells, {len(f)} pass the first half; on the second half they average "
          f"{f.pnl2.mean():+.3f} and {(f.pnl2 > 0).mean():.0%} make money")
    return f.sort_values("t2", ascending=False)


if __name__ == "__main__":
    pd.set_option("display.width", 200, "display.max_columns", 20, "display.max_rows", 60)
    d = load(sys.argv[1])
    print(d.groupby("tag").agg(markets=("id", "nunique"), events=("event", "nunique")).T.to_string())
    print(d.drop_duplicates("id").fee.value_counts().to_dict())
    for lead in (2, 24, 72):
        e = entries(d, lead)
        e["band"] = pd.cut(e.price, BANDS)
        print(f"\n=== at least {lead}h before")
        for by in (["tag", "side", "band"], ["tag", "smt", "side"], ["smt", "side", "band"]):
            print(verify(e, by).round(3).head(12).to_string())
