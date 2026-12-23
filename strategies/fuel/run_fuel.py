"""Fuel favourites: buy the likely side of tomorrow's AAA price markets in the last hours before close.

People overpay for unlikely price moves, so the 70-98 cent side is slightly cheap. Evidence is in
research/README.md. The rule was fixed before the August and September 2026 data was downloaded, and
diesel passed on it. The state gas markets passed on 22 days only, so they are on probation. National
gas is left out because it showed no edge. Paper trades only.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT]
import pandas as pd

from brain import kalshi as K
from brain import ledger, page

LEDGER = f"{HERE}/data/ledger.csv"
DIESEL = ["KXDIESELD"]
STATES = [f"KXAAAGASD{s}" for s in ("CA", "FL", "IL", "MI", "NC", "NJ", "NY", "OH", "TX")]
LO, HI, MAX_SPREAD = 0.70, 0.98, 0.05
HOURS = (0.5, 7)          # profitable in every test period at each hour from 1 to 7
EDGE = {"diesel": 0.043, "state gas": 0.028}  # measured, per contract, after fees
MIN_SIZE = 1


def picks(markets, now, held=()):
    """Every qualifying contract not already held, as (market, side, price, size, hours to close)."""
    out = []
    for m in markets:
        hours = (pd.Timestamp(m["close_time"]).timestamp() - now) / 3600
        q = K.quote(m)
        if m["ticker"] in held or not HOURS[0] <= hours <= HOURS[1] or not q["spread"] <= MAX_SPREAD + 1e-9:
            continue
        for side, price, size in (("YES", q["yes_ask"], m.get("yes_ask_size_fp")), ("NO", 1 - q["yes_bid"], m.get("yes_bid_size_fp"))):
            if LO - 1e-9 <= price <= HI + 1e-9 and K.num(size) >= MIN_SIZE:
                out.append((m, side, round(price, 4), K.num(size), hours))
    return out


def main():
    errors, new, when = [], [], ledger.now()
    df, e2 = ledger.update(ledger.load(LEDGER))
    errors += e2
    for leg, series in (("diesel", DIESEL), ("state gas", STATES)):
        for s in series:
            try:
                _, mult = K.series_fee(s)
                for m, side, price, size, h in picks(K.markets(s), time.time(), set(df.ticker)):
                    new.append(ledger.taker_row(leg, m, side, price, min(price + EDGE[leg], 0.999), mult, f"{h:.1f}h before close, {size:,.0f} on offer"))
            except K.KalshiError as e:
                errors.append(f"{s}: {e}")
    df = ledger.add(df, new)
    df.to_csv(LEDGER, index=False)
    st, di, sg = ledger.stats(df), ledger.stats(df[df.strategy == "diesel"]), ledger.stats(df[df.strategy == "state gas"])
    page.summary(f"{HERE}/summary.json", id="fuel", name="Fuel Favourites", subtitle="Daily diesel and state gas prices",
                 status="CHECK ERRORS" if errors else "PAPER LIVE", status_color="#ef4444" if errors else "#22c55e",
                 metrics=[{"label": k, "value": v} for k, v in page.record(st)], last_updated=when, detail_url="markets/fuel.html")
    page.write(f"{ROOT}/markets/fuel.html", "Fuel Favourites", "#22c55e", when,
               "Buys the 70-98¢ side of tomorrow's AAA price markets in the last 7 hours before close, one contract each. In backtests diesel "
               "made about 4¢ per contract after fees over 117 days, including 36 days the rule had never seen. State gas made about 3¢ over "
               "only 22 days, so treat it as unproven. A loss costs far more than a win pays, so judge this on months.",
               page.record(st) + [("Diesel P&L", page.money(di["realized"])), ("State gas P&L", page.money(sg["realized"]))],
               [("Trades", page.ledger_table(df, 200))], errors)
    print(f"Fuel: {len(new)} new trades, {st['open']} open, {st['settled']} settled, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
