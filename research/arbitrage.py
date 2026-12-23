"""Riskless trades on Kalshi right now, after taker fees, at the prices and sizes really on offer.

  ladder    'above 50' must be worth at least 'above 60'. Buy YES on the wider one and NO on the narrower.
  one-of    in an event where exactly one market can win, buying NO on all of them pays n - 1 dollars.
            Buying YES on all of them is only safe if the list covers every outcome, which Kalshi's
            flag does not promise, so those are reported apart as unproven.

    python3 research/arbitrage.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from brain import kalshi as K
from brain.fees import taker_fee

NAMES = ("yes_bid_dollars", "yes_ask_dollars", "yes_bid_size_fp", "yes_ask_size_fp")


def book(m):
    bid, ask, nb, na = (K.num(m.get(k)) for k in NAMES)
    return bid, ask, nb, na


def ladders(ms):
    out = []
    for kind, key in (("greater", "floor_strike"), ("greater_or_equal", "floor_strike"), ("less", "cap_strike"), ("less_or_equal", "cap_strike")):
        groups = {}
        for m in ms:
            # Kalshi files 'exactly 7 launches' as 'less' with both strikes equal. That is not a ladder.
            if m.get("strike_type") == kind and m.get(key) is not None and m.get("floor_strike") != m.get("cap_strike"):
                # everything in the ticker before the strike must match, or two teams' totals get compared
                groups.setdefault(m["ticker"].rsplit("-", 1)[0] + "|" + "".join(c for c in (m.get("yes_sub_title") or "") if c.isalpha()), []).append(m)
        for g in groups.values():
            g.sort(key=lambda m: float(m[key]), reverse=kind.startswith("less"))  # widest claim first
            for i, wide in enumerate(g):
                _, ask, _, na = book(wide)
                for narrow in g[i + 1:]:
                    bid, _, nb, _ = book(narrow)
                    if float(wide[key]) == float(narrow[key]) or not (0 < ask < 1 and 0 < bid < 1):
                        continue
                    profit = 1 - ask - (1 - bid) - taker_fee(ask) - taker_fee(1 - bid)
                    if profit > 0:
                        out.append((round(profit, 4), min(na, nb), wide["ticker"], narrow["ticker"]))
    return out


def one_of(e):
    ms = [m for m in e.get("markets") or [] if m.get("status") == "active"]
    if not e.get("mutually_exclusive") or len(ms) < 2:
        return None, None
    bids, asks = [book(m) for m in ms], [book(m) for m in ms]
    sell = [b for b in bids if 0 < b[0] < 1]
    no = sum(b[0] for b in sell) - 1 - sum(taker_fee(1 - b[0]) for b in sell) if len(sell) > 1 else -1
    yes = 1 - sum(a[1] + taker_fee(a[1]) for a in asks) if all(0 < a[1] < 1 for a in asks) else -1
    return ((round(no, 4), min(b[2] for b in sell), e["event_ticker"], len(sell)) if no > 0 else None,
            (round(yes, 4), min(a[3] for a in asks), e["event_ticker"], len(ms)) if yes > 0 else None)


def main():
    events = K.paged("/events", "events", {"status": "open", "limit": 200, "with_nested_markets": "true"}, max_pages=400)
    lad, no, yes, n = [], [], [], 0
    for e in events:
        ms = [m for m in e.get("markets") or [] if m.get("status") == "active"]
        n += len(ms)
        lad += ladders(ms)
        a, b = one_of(e)
        no += [a] if a else []
        yes += [b] if b else []
    print(f"{len(events)} events, {n} markets")
    for name, r in (("ladder", lad), ("one-of, NO on all", no), ("one-of, YES on all (unproven)", yes)):
        dollars = sum(x[0] * x[1] for x in r)
        print(f"\n{name}: {len(r)} found, ${dollars:,.2f} in total at the size on offer")
        for x in sorted(r, key=lambda x: -x[0] * x[1])[:15]:
            print("  ", *x)


if __name__ == "__main__":
    main()
