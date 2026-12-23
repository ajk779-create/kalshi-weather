"""Track 2: macro market log, plus the honest wind-down of the old wide-spread maker orders.

The original engine bought whichever side was cheaper on wide-spread contracts and booked an
instant fill. It had no forecast, so it opens nothing new. Its 25 orders are kept as resting
orders: each counts only if a public trade really went through its price.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT]
import pandas as pd

from brain import fees, ledger, page
from brain import kalshi as K

SERIES = ["KXFEDDECISION", "KXJOBLESSCLAIMS", "KXCPI"]
SNAPS, LEDGER, LEGACY = f"{HERE}/data/macro_snapshots.csv", f"{HERE}/data/ledger.csv", f"{HERE}/data/macro_paper_trades.csv"


def migrate():
    """One-time import of the old ledger, with every assumed fill reopened as an order still to be filled."""
    rows = []
    for r in pd.read_csv(LEGACY).itertuples():
        kind, mult = K.series_fee(r.series)
        rows.append(dict(opened_utc=r.opened_utc, strategy="old maker", series=r.series, event=r.ticker.rsplit("-", 1)[0], ticker=r.ticker,
                         title=r.title, side=r.side, kind="maker", price=r.entry_price, fee=fees.maker_fee(r.entry_price, kind, multiplier=mult),
                         fair=float("nan"), status="RESTING", filled_utc="", note=f"spread was {r.spread_at_entry:.2f}"))
    return ledger.add(ledger.load(LEDGER), rows)


def main():
    errors, rows, when = [], [], ledger.now()
    for s in SERIES:
        try:
            for m in K.markets(s):
                q = K.quote(m)
                rows.append(dict(snapshot_utc=when, series=s, event_ticker=m["event_ticker"], ticker=m["ticker"], title=m.get("title", ""),
                                 yes_bid=q["yes_bid"], yes_ask=q["yes_ask"], yes_mid=q["yes_mid"], spread=q["spread"],
                                 volume_24h=q["volume_24h"], open_interest=q["open_interest"], close_time=m["close_time"]))
        except K.KalshiError as e:
            errors.append(f"{s}: {e}")
    snap = pd.DataFrame(rows)
    if len(snap):
        snap.to_csv(SNAPS, mode="a", header=not os.path.exists(SNAPS), index=False)

    try:
        df = ledger.load(LEDGER) if os.path.exists(LEDGER) else migrate()
        df, e2 = ledger.update(df)
        errors += e2
        df.to_csv(LEDGER, index=False)
    except K.KalshiError as e:
        errors.append(str(e))
        df = ledger.load(LEDGER)

    st = ledger.stats(df)
    unfilled = int(df.status.isin(["RESTING", "UNFILLED"]).sum())
    page.summary(f"{HERE}/summary.json", id="macro", name="Macro & Econ", subtitle="Fed, CPI and claims log",
                 status="CHECK ERRORS" if errors else "WINDING DOWN", status_color="#ef4444" if errors else "#38bdf8",
                 metrics=[{"label": "Never filled", "value": str(unfilled)}] + [{"label": k, "value": v} for k, v in page.record(st)[:3]],
                 last_updated=when, detail_url="markets/macro.html")
    book = [(r.ticker, r.title[:68], f"{page.cents(r.yes_bid)} / {page.cents(r.yes_ask)}", page.cents(r.spread),
             f"{r.volume_24h:,.0f}", f"{r.open_interest:,.0f}") for r in
            (snap.sort_values("open_interest", ascending=False).head(45).itertuples() if len(snap) else [])]
    page.write(f"{ROOT}/markets/macro.html", "Macro & Econ", "#38bdf8", when,
               "The old engine quoted wide spreads with no forecast and assumed instant fills. It no longer opens trades. Its orders "
               "stay here and count only once a real trade goes through their price.",
               [("Orders never filled", unfilled)] + page.record(st),
               [("Orders and trades", page.ledger_table(df)),
                ("Live order book", page.table(["Ticker", "Contract", "Bid / ask", "Spread", "24h volume", "Open interest"], book, "No data."))], errors)
    print(f"Track 2: {len(snap)} contracts, {unfilled} unfilled orders, {st['open']} open, {st['settled']} settled, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
