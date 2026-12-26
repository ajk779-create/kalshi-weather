"""Diesel favourites: buy the likely side of tomorrow's AAA diesel price markets in the evening before close.

People overpay for unlikely price moves, so the 70-98 cent side is slightly cheap. The rule was fixed
before the August and September 2026 data was downloaded, and it passed on that data. Evidence, and why
national and state gas are left out, is in research/README.md. Paper trades only.

The 23:07 UTC run (6 PM Eastern) places the evening's bets. The 02:07 and 03:07 runs are a backup: they
bet only if that evening has no bets yet.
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
HOURS = (0.5, 6)  # GitHub starts the 23:07 run about 25 minutes late, some 5.4 hours before close
EDGE = 0.05       # per contract after fees over 146 days, averaged over start times 5.0 to 5.8 hours before close
MIN_SIZE = 1


def picks(markets, now, held=()):
    """Every qualifying contract, as (market, side, price, size, hours to close).

    `held` is the set of events (evenings) already bet. Adding to them later made nothing in the backtest.
    """
    out = []
    for m in markets:
        hours = (pd.Timestamp(m["close_time"]).timestamp() - now) / 3600
        q = K.quote(m)
        if m["event_ticker"] in held or not HOURS[0] <= hours <= HOURS[1] or not q["spread"] <= MAX_SPREAD + 1e-9:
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
        for m, side, price, size, h in picks(K.markets(SERIES), time.time(), set(df.event)):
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
               "Buys the 70-98¢ side of tomorrow's AAA diesel price markets at about 6 PM Eastern, one contract each. In backtests "
               "this made about 5¢ per contract after fees over 146 days, but only about 2¢ in December. A loss costs far more than "
               "a win pays, so judge this on months, not days.",
               page.record(st),
               [("Trades", page.ledger_table(df, 200))], errors)
    print(f"Diesel: {len(new)} new trades, {st['open']} open, {st['settled']} settled, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
