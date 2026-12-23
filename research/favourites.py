"""Do heavy favourites in sports win more often than Kalshi's price says?

Rule, fixed on 2026-12-23 before most of the data was downloaded: one hour before the start of
play, buy whichever side costs 88 to 98 cents if the spread is 5 cents or less, pay the taker fee
and hold to the end. Series listed in SEEN_FILE suggested the rule, so they are reported apart.

    python3 research/favourites.py ALL_KALSHI_DIR SEEN_FILE
"""
import sys

import numpy as np
import pandas as pd

from calibration import event_t, long_form
from find_edges import load

LO, HI, MAX_SPREAD = .88, .98, .05


def entries(h, lead=1):
    q = h[(h.cut - h.t >= lead * 3600) & (h.cut - h.t < (lead + 3) * 3600)].sort_values("t").drop_duplicates("ticker", keep="last")
    q = q[(q.ask - q.bid <= MAX_SPREAD + 1e-9) & (q.bid > 0) & (q.ask < 1)]
    x = long_form(q)
    return x[x.price.between(LO - 1e-9, HI + 1e-9)]


def one_per_event(x, seed=0):
    """Rungs of one ladder win and lose together, so also score a single random contract per event."""
    return x.sample(frac=1, random_state=seed).drop_duplicates("event")


def line(name, g):
    if g.event.nunique() < 10:
        return
    m, t, e = event_t(g.pnl, g.event)
    s = np.array([one_per_event(g, i).pnl.mean() for i in range(20)])
    need = (g.price + .07 * g.price * (1 - g.price)).sum()
    print(f"{name:34s} contracts {len(g):5d} events {e:5d} price {g.price.mean():.3f} won {g.win.mean():.3f} "
          f"pnl {m:+.4f} t={t:+.2f} | one per event {s.mean():+.4f} | losses {int((1 - g.win).sum())} vs {len(g) - need:.0f} to break even")


if __name__ == "__main__":
    h = load(sys.argv[1])
    h["seen"] = h.series.isin(open(sys.argv[2]).read().split())
    x = entries(h)
    sp = x[x.category == "Sports"]
    line("sports, series that suggested it", sp[sp.seen])
    line("SPORTS, NEW SERIES", sp[~sp.seen])
    for a, b in ((.88, .91), (.91, .94), (.94, .96), (.96, .981)):
        line(f"  new, {a:.2f}-{b:.2f}", sp[~sp.seen & sp.price.between(a, b, inclusive="left")])
    new = sp[~sp.seen]
    for d, g in new.groupby(pd.to_datetime(new.cut, unit="s").dt.strftime("%Y-%m")):
        line(f"  new, {d}", g)
    for lead in (3, 6, 12):
        y = entries(h[(h.category == "Sports") & ~h.seen], lead)
        line(f"  new, {lead}h before instead", y)
    print("Not sports, same rule:")
    for k, g in x[x.category != "Sports"].groupby("category"):
        line("  " + k, g)
