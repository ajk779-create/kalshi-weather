"""Heavy favourites: buy the 88-98 cent side of a sports market shortly before the game starts.

People overpay for long shots, so the other side is slightly cheap. The rule and its test are in
research/favourites.py. One contract per game, so a ladder of related bets counts once.
Paper trades only.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, f"{ROOT}/research"]

from brain import kalshi as K
from brain import ledger, page
from hourly import cutoff

LEDGER = f"{HERE}/data/ledger.csv"
LO, HI, MAX_SPREAD = 0.88, 0.98, 0.05
HOURS_AHEAD = (0.25, 8)   # a run covers the games before the next run
MIN_SIZE = 10             # contracts really on offer at the price
EDGE = 0.0                # measured edge per contract, set from the unseen-data test


def candidates(markets, sports, now):
    """The tightest qualifying quote in each game that starts within the window."""
    best = {}
    for m in markets:
        if m["ticker"].split("-")[0] not in sports or not m.get("latest_expiration_time"):
            continue
        hours = (cutoff(m, True) - now) / 3600
        if not HOURS_AHEAD[0] <= hours <= HOURS_AHEAD[1]:
            continue
        q = K.quote(m)
        if not q["spread"] <= MAX_SPREAD + 1e-9:  # also rejects an empty side, which is NaN
            continue
        for side, price, size in (("YES", q["yes_ask"], m.get("yes_ask_size_fp")), ("NO", 1 - q["yes_bid"], m.get("yes_bid_size_fp"))):
            if LO - 1e-9 <= price <= HI + 1e-9 and K.num(size) >= MIN_SIZE:
                key = (round(q["spread"], 4), -price, m["ticker"])
                if m["event_ticker"] not in best or key < best[m["event_ticker"]][0]:
                    best[m["event_ticker"]] = (key, m, side, round(price, 4), hours)
    return [b[1:] for b in best.values()]


def main():
    errors, when = [], ledger.now()
    df, e2 = ledger.update(ledger.load(LEDGER))
    errors += e2
    try:
        now = int(time.time())
        sports = {s["ticker"]: s for s in K.get("/series", {"category": "Sports"}, timeout=90)["series"]}
        markets = K.paged("/markets", "markets", {"status": "open", "limit": 1000, "mve_filter": "exclude",
                                                  "min_close_ts": now, "max_close_ts": now + 15 * 86400})
        held = set(df.event)
        rows = [ledger.taker_row("favourites", m, side, price, min(price + EDGE, .999), float(sports[m["ticker"].split("-")[0]]["fee_multiplier"]),
                                 f"{h:.1f}h before start")
                for m, side, price, h in candidates(markets, sports, now) if m["event_ticker"] not in held]
        df = ledger.add(df, rows)
    except K.KalshiError as e:
        errors.append(str(e))
        rows = []
    df.to_csv(LEDGER, index=False)
    st = ledger.stats(df)
    page.summary(f"{HERE}/summary.json", id="favourites", name="Heavy Favourites", subtitle="Sports, 88-98¢, before the game",
                 status="CHECK ERRORS" if errors else "PAPER LIVE", status_color="#ef4444" if errors else "#22c55e",
                 metrics=[{"label": k, "value": v} for k, v in page.record(st)], last_updated=when, detail_url="markets/favourites.html")
    page.write(f"{ROOT}/markets/favourites.html", "Heavy Favourites", "#22c55e", when,
               "Buys the 88-98¢ side of a sports market in the hours before the game, one contract per game, held to the end. "
               "Wins are small and frequent and a loss costs about 94¢, so judge it on hundreds of games, not on a winning streak.",
               page.record(st), [("Trades", page.ledger_table(df, 200))], errors)
    print(f"Favourites: {len(rows)} new trades, {st['open']} open, {st['settled']} settled, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
