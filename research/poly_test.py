"""Find-then-verify on Polymarket. Prices are midpoints, so every buy also pays half a spread.

An empty book has a midpoint of 50 cents that nobody can trade at, which makes every longshot prop
look like a gift. So a market's price must have left 50 cents and changed a few times before the bet.
Total volume cannot be used for this: upsets attract late trading, so filtering on it picks losers.
"""
import sys

import numpy as np
import pandas as pd

from calibration import event_t, load

SPLIT = pd.Timestamp("2026-10-20").timestamp()
SPORTS = {"nba", "nfl", "nhl", "ncaa-basketball", "cfb", "epl", "soccer", "tennis", "esports", "mlb", "ufc", "golf", "cricket"}
MIN_PRICES = 4  # different prices seen before the bet
BANDS = [0, .05, .1, .2, .3, .4, .5, .6, .7, .8, .9, .95, 1]


def rate_of(fee):
    if fee in ("none", "zero_fees"):
        return 0.0
    return .01 if any(k in fee for k in ("politic", "econom", "cultur", "weather", "mention")) else .05


def entries(d, lead_h, half_spread=0.01):
    """One price per market: the last one at least lead_h hours before the game or scheduled end."""
    d = d.assign(cut=d.game.fillna(d.sched)).sort_values("t")
    d["awake"] = (abs(d.p - .5) > .02).groupby(d.id).cummax()
    d["moves"] = (~d.duplicated(["id", "p"])).groupby(d.id).cumsum()
    d = d[d.awake & (d.moves >= MIN_PRICES)]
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


def verify(e, by, min_events=20, min_t=1.5, quiet=False):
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
    if not quiet:
        print(f"{by}: {len(r)} cells, {len(f)} pass the first half; on the second half they average "
              f"{f.pnl2.mean():+.3f} and {(f.pnl2 > 0).mean():.0%} make money")
    return f.sort_values("t2", ascending=False)


def favourites(e, lo=.88, hi=.98):
    """The Kalshi favourites rule, asked of a second venue."""
    x = e[e.price.between(lo, hi)]
    for name, g in [("all", x), ("first half", x[x.close < SPLIT]), ("second half", x[x.close >= SPLIT]), *x.groupby("tag")]:
        if g.event.nunique() >= 15:
            m, t, n = event_t(g.pnl, g.event)
            win = np.where(g.side == "YES", g.y, 1 - g.y).mean()
            print(f"  favourites {name:18s} contracts {len(g):5d} events {n:4d} price {g.price.mean():.3f} won {win:.3f} pnl {m:+.4f} t={t:+.2f}")


def nothing_happens(d, leads=(24, 72, 168), min_volume=5000, half_spread=0.01):
    """Buying NO on 'will this happen by...' questions. Here the volume filter works against us:
    a YES surprise draws trading, so it keeps more losers for a NO buyer than a fair sample would."""
    news = d[~d.tag.isin(SPORTS) & (d.vol >= min_volume)]
    for lead in leads:
        e = entries(news, lead, half_spread)
        e = e[(e.side == "NO") & e.price.between(.5, .97)]
        for name, g in [("all", e), ("first half", e[e.close < SPLIT]), ("second half", e[e.close >= SPLIT]), *e.groupby("tag")]:
            if g.event.nunique() >= 15:
                m, t, n = event_t(g.pnl, g.event)
                print(f"  NO, {lead:3d}h, {name:14s} contracts {len(g):5d} events {n:4d} price {g.price.mean():.3f} "
                      f"won {(1 - g.y).mean():.3f} pnl {m:+.4f} t={t:+.2f}")

def survivors(d, leads=(2, 24, 72), traded=1000):
    """Cells that pass both halves, checked again on markets that really traded.

    The traded check alone is biased (upsets draw volume) and the full sample alone includes books
    nobody could trade against, so a real edge has to show in both.
    """
    rows = []
    for lead in leads:
        full, real = entries(d, lead), entries(d[d.vol >= traded], lead)
        for e in (full, real):
            e["band"] = pd.cut(e.price, BANDS)
        for by in (["tag", "side", "band"], ["tag", "smt", "side"], ["tag", "side"]):
            f = verify(full, by, quiet=True)
            for r in f[(f.t2 > 1.65)].itertuples():
                k = [getattr(r, c) for c in by]
                g = real[np.logical_and.reduce([real[c] == v for c, v in zip(by, k)])]
                m, t, n = event_t(g.pnl, g.event) if g.event.nunique() > 5 else (np.nan,) * 3
                rows.append((lead, " | ".join(map(str, k)), r.pnl1, r.pnl2, r.t2, g.event.nunique(), m, t))
    return pd.DataFrame(rows, columns=["lead", "cell", "pnl1", "pnl2", "t2", "traded_events", "traded_pnl", "traded_t"])


if __name__ == "__main__":
    pd.set_option("display.width", 200, "display.max_columns", 20, "display.max_rows", 80, "display.max_colwidth", 60)
    d = load(sys.argv[1])
    print(f"{d.tag.nunique()} categories, {d.id.nunique()} markets, {d.event.nunique()} events")
    for lead in (2, 24, 72):
        print(f"\n=== favourites, at least {lead}h before")
        favourites(entries(d, lead))
    print("\n=== nothing ever happens")
    nothing_happens(d)
    print("\n=== passed both halves, then checked where people really traded")
    print(survivors(d).round(3).to_string())
