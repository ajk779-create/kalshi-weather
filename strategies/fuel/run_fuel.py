"""Diesel favourites: buy the likely side of tomorrow's AAA diesel price markets in the last hours before close.

People overpay for unlikely price moves, so the 70-98 cent side is slightly cheap. The rule was fixed
before the August and September 2026 data was downloaded, and it passed on that data. Evidence, and why
national and state gas are left out, is in research/README.md. Paper trades only.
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
SERIES = "KXDIESELD"
LO, HI, MAX_SPREAD = 0.70, 0.98, 0.05
HOURS = (0.5, 4)  # it paid at every hour from 1 to 7, and more in the last 4
EDGE = 0.043      # measured per contract after fees, on all test periods together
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
    try:
        _, mult = K.series_fee(SERIES)
        for m, side, price, size, h in picks(K.markets(SERIES), time.time(), set(df.ticker)):
            new.append(ledger.taker_row("diesel", m, side, price, min(price + EDGE, 0.999), mult, f"{h:.1f}h before close, {size:,.0f} on offer"))
    except K.KalshiError as e:
        errors.append(f"{SERIES}: {e}")
    df = ledger.add(df, new)
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    df.to_csv(LEDGER, index=False)
    st = ledger.stats(df)
    page.summary(f"{HERE}/summary.json", id="fuel", name="Diesel Favourites", subtitle="Daily AAA diesel price",
                 status="CHECK ERRORS" if errors else "PAPER LIVE", status_color="#ef4444" if errors else "#22c55e",
                 metrics=[{"label": k, "value": v} for k, v in page.record(st)], last_updated=when, detail_url="markets/fuel.html")
    page.write(f"{ROOT}/markets/fuel.html", "Diesel Favourites", "#22c55e", when,
               "Buys the 70-98¢ side of tomorrow's AAA diesel price markets in the last 4 hours before close, one contract each. In "
               "backtests the rule made about 4¢ per contract after fees over 117 days, including 36 days it had never seen. A loss "
               "costs far more than a win pays, so judge this on months, not days.",
               page.record(st),
               [("Trades", page.ledger_table(df, 200))], errors)
    print(f"Diesel: {len(new)} new trades, {st['open']} open, {st['settled']} settled, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
