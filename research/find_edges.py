"""Find-then-verify across all of Kalshi: every category and series, taker and resting orders.

A pattern counts only if it makes money after fees on events that closed before SPLIT and again on
events that closed after it. The share of finds that survive is printed next to them, because with
hundreds of patterns a few pass both halves by luck.

    python3 research/find_edges.py ALL_KALSHI_DIR [LEAD_HOURS ...]
"""
import glob
import sys

import numpy as np
import pandas as pd

import maker_sim
from calibration import event_t, long_form

SPLIT = pd.Timestamp("2026-11-27T05:00:00Z").timestamp()
BANDS = [0, .05, .12, .3, .5, .7, .88, .95, 1]


def load(folder, fix_timing=True):
    d = pd.concat([pd.read_pickle(f) for f in sorted(glob.glob(f"{folder}/quotes_*.pkl"))], ignore_index=True)
    return scheduled(d) if fix_timing else d


def scheduled(d):
    """Time every non-sports bet from the event's scheduled end, not from when its own market closed.

    Many markets close the moment the answer is known: a big earthquake closes its YES markets at once
    and leaves the NO markets open until midnight. "One hour before close" then gives the answer away
    (it showed +30 cents on earthquakes, where the real edge is zero). An event's end counts as
    scheduled only if at least 3 events, and 20% of its series, end at the same time of day.
    """
    sport = d.category == "Sports"
    o = d[~sport].copy()
    o["own"], o["cut"] = o.cut, o.groupby("event").cut.transform("max")
    end = o.drop_duplicates("event")[["series", "event", "cut"]].copy()
    end["clock"] = pd.to_datetime(end.cut, unit="s", utc=True).dt.tz_convert("US/Eastern").dt.strftime("%H:%M")
    n = end.groupby(["series", "clock"]).event.transform("size")
    good = end[(n >= 3) & (n >= .2 * end.groupby("series").event.transform("size"))].event
    o = o[o.event.isin(set(good)) & (o.t < o.own)]
    return pd.concat([d[sport], o.drop(columns="own")], ignore_index=True)


def snapshot(d, lead, max_spread=.06):
    """The quote standing `lead` hours before the cutoff."""
    q = d[(d.cut - d.t >= lead * 3600) & (d.cut - d.t < (lead + 2) * 3600)].sort_values("t").drop_duplicates("ticker", keep="last")
    return q[(q.bid > 0) & (q.ask < 1) & (q.ask - q.bid <= max_spread + 1e-9)]


def halves(x, by, min_events):
    x = x.assign(late=x.cut >= SPLIT)
    rows = []
    for k, g in x.groupby(by, observed=True):
        a, b = g[~g.late], g[g.late]
        if a.event.nunique() < min_events or b.event.nunique() < min_events:
            continue
        (m1, t1, n1), (m2, t2, n2) = event_t(a.pnl, a.event), event_t(b.pnl, b.event)
        rows.append((" | ".join(map(str, k)), n1, m1, t1, n2, m2, t2, g.price.mean()))
    return pd.DataFrame(rows, columns=["cell", "ev1", "pnl1", "t1", "ev2", "pnl2", "t2", "price"])


def report(name, r, min_t=2.0):
    if r.empty:
        print(f"{name}: too little data")
        return r
    f = r[(r.pnl1 > 0) & (r.t1 > min_t)]
    print(f"{name}: {len(r)} cells, average {r.pnl2.mean():+.4f}. {len(f)} pass the first half and then average {f.pnl2.mean():+.4f}, "
          f"{(f.pnl2 > 0).mean() if len(f) else 0:.0%} still positive, {int((f.t2 > 1.65).sum())} clearly so (about {len(f) * .05:.1f} expected by luck)")
    return f[f.t2 > 1].sort_values("t2", ascending=False)


def run(d, leads):
    keep = []
    for lead in leads:
        q = snapshot(d, lead)
        x = long_form(q)
        x["band"] = pd.cut(x.price, BANDS)
        print(f"\n##### TAKER, {lead}h before the cutoff: {q.ticker.nunique()} markets, {q.event.nunique()} events, {q.series.nunique()} series")
        for by, n in ((["category", "side", "band"], 30), (["series", "side"], 15), (["series", "side", "band"], 12)):
            keep.append(report("+".join(by), halves(x, by, n)).assign(test=f"taker {lead}h"))
        o = maker_sim.orders(d, lead, .15)
        o = o[o.filled].assign(price=lambda z: np.where(z.order == "sell YES", 1 - z.limit, z.limit))
        o["band"] = pd.cut(o.price, BANDS)
        print(f"##### RESTING ORDERS placed {lead}h before: {len(o)} fills")
        for by, n in ((["category", "order", "improve", "band"], 30), (["series", "order", "improve"], 15)):
            keep.append(report("+".join(by), halves(o, by, n)).assign(test=f"resting {lead}h"))
    return pd.concat(keep, ignore_index=True)


if __name__ == "__main__":
    pd.set_option("display.width", 220, "display.max_columns", 20, "display.max_rows", 200, "display.max_colwidth", 70)
    data = load(sys.argv[1])
    print(f"{data.ticker.nunique()} markets, {data.series.nunique()} series, {data.event.nunique()} events")
    out = run(data, [int(v) for v in sys.argv[2:]] or [1, 6])
    print("\nPassed both halves (second half t > 1):")
    print(out[["test", "cell", "price", "ev1", "pnl1", "t1", "ev2", "pnl2", "t2"]].round(3).to_string())
