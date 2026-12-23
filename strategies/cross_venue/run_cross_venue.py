"""Track 3: buy on Kalshi when the identical Polymarket contract is priced clearly higher.

Both venues' live bid and ask are used. A trade needs Polymarket's *bid* to beat Kalshi's ask
plus the fee, so the edge has to survive crossing both spreads.
"""
import datetime as dt
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, ROOT]
import pandas as pd

import match
from brain import fees, ledger, page
from brain import kalshi as K

DATA = f"{HERE}/data"
LEDGER, PAIRS = f"{DATA}/ledger.csv", f"{DATA}/pairs.csv"
MIN_EDGE = 0.02
MIN_PRICE, MAX_PRICE = 0.05, 0.95
MAX_OPEN = 20
GAME_DAYS = 3


def collect(now):
    """All pairs quoted on both venues right now, plus anything that went wrong."""
    pairs, errors = [], []
    try:
        games = {}
        for m in K.markets("KXNBAGAME"):
            games.setdefault(m["event_ticker"], []).append(m)
        for ev, contracts in games.items():
            slug = match.game_slug(ev)
            if not slug or not 0 <= (dt.date.fromisoformat(slug[-10:]) - now.date()).days + 1 <= GAME_DAYS + 1:
                continue
            for pm in match.poly_get("/markets", {"slug": slug}):
                pairs += match.pair_game(contracts, pm, now)
    except (K.KalshiError, match.PolyError) as e:
        errors.append(f"NBA: {e}")
    try:
        found = match.poly_get("/public-search", {"q": "fed decision", "limit_per_type": 20, "events_status": "active"})
        poly = [m for e in found.get("events") or [] if e["slug"].startswith("fed-decision-in-") for m in e.get("markets") or []]
        pairs += match.pair_fed(K.markets("KXFEDDECISION"), poly)
    except (K.KalshiError, match.PolyError) as e:
        errors.append(f"Fed: {e}")
    return pairs, errors


def best_side(q, poly_bid, poly_ask, mult=1.0):
    """(edge, side, price, fair) for the better of buying YES or NO on Kalshi."""
    options = []
    for side, price, fair in (("YES", q["yes_ask"], poly_bid), ("NO", 1 - q["yes_bid"], 1 - poly_ask)):
        if MIN_PRICE <= price <= MAX_PRICE:
            options.append((round(fair - price - fees.taker_fee(price, multiplier=mult), 4), side, price, fair))
    return max(options, default=None)


def main():
    now = dt.datetime.now(dt.timezone.utc)
    os.makedirs(DATA, exist_ok=True)
    df, errors = ledger.update(ledger.load(LEDGER))
    pairs, e2 = collect(now)
    errors += e2

    rows, log, new = [], [], []
    for p in pairs:
        m, q = p["market"], K.quote(p["market"])
        best = best_side(q, p["poly_bid"], p["poly_ask"])
        edge = best[0] if best else float("nan")
        rows.append((edge, p, q))
        log.append(dict(snapshot_utc=ledger.now(), topic=p["topic"], ticker=m["ticker"], kalshi_bid=q["yes_bid"], kalshi_ask=q["yes_ask"],
                        poly_bid=p["poly_bid"], poly_ask=p["poly_ask"], net_edge=edge, starts=p["starts"]))
    for edge, p, q in sorted(rows, key=lambda r: -r[0] if r[0] == r[0] else 9):
        ev = p["market"]["event_ticker"]
        taken = ev in set(df.event) or ev in {n["event"] for n in new}
        if edge >= MIN_EDGE and not taken and ledger.exposure(df) + len(new) < MAX_OPEN:
            _, side, price, fair = best_side(q, p["poly_bid"], p["poly_ask"])
            new.append(ledger.taker_row("cross-venue", p["market"], side, price, fair, note=f"Polymarket {p['poly_bid']:.3f}/{p['poly_ask']:.3f}"))
    df = ledger.add(df, new)
    df.to_csv(LEDGER, index=False)
    if log:
        pd.DataFrame(log).to_csv(PAIRS, mode="a", header=not os.path.exists(PAIRS), index=False)

    st, when = ledger.stats(df), ledger.now()
    page.summary(f"{HERE}/summary.json", id="cross_venue", name="Cross-Venue Oracle", subtitle="Kalshi vs Polymarket, identical contracts",
                 status="CHECK ERRORS" if errors else "PAPER LIVE", status_color="#ef4444" if errors else "#a855f7",
                 metrics=[{"label": "Matched pairs", "value": str(len(pairs))}] + [{"label": k, "value": v} for k, v in page.record(st)[:3]],
                 last_updated=when, detail_url="markets/cross_venue.html")
    pair_rows = [(p["topic"], p["market"]["ticker"], p["poly_title"], f"{page.cents(q['yes_bid'])} / {page.cents(q['yes_ask'])}",
                  f"{page.cents(p['poly_bid'])} / {page.cents(p['poly_ask'])}", page.cents(edge)) for edge, p, q in
                 sorted(rows, key=lambda r: -r[0] if r[0] == r[0] else 9)]
    page.write(f"{ROOT}/markets/cross_venue.html", "Cross-Venue Oracle", "#c084fc", when,
               "Compares the same contract on Kalshi and Polymarket, matched by exact teams and date. It buys on Kalshi only when "
               "Polymarket's bid beats Kalshi's ask by 2¢ after fees. Games already under way are skipped.",
               [("Matched pairs", len(pairs))] + page.record(st),
               [("Identical contracts, best edge first", page.table(["Topic", "Kalshi", "Polymarket", "Kalshi bid / ask", "Polymarket bid / ask", "Net edge"], pair_rows, "No pairs right now.")),
                ("Trades", page.ledger_table(df))], errors)
    print(f"Track 3: {len(pairs)} pairs, {len(new)} new trades, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
