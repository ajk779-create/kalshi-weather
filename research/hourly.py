"""Hourly quotes and traded highs/lows before each market's cutoff, for simulating resting orders.

The cutoff is the start of play for sports (a resting order would be cancelled there) and the
market close for everything else.

    python3 research/hourly.py OUT_DIR HOURS MARKETS_PER_SERIES series.json [N_SERIES | SERIES ...]
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K

DAY = 86400


def ts(s):
    return int(pd.Timestamp(s).timestamp())


def cutoff(m, sport):
    """Start of play: latest_expiration_time carries the start's time of day, some whole days later."""
    close = ts(m["close_time"])
    if not sport:
        return close
    occ = m.get("occurrence_datetime")
    start, end = ts(m["latest_expiration_time"]), min(close, ts(occ)) if isinstance(occ, str) and occ else close  # may be None or NaN
    return start - DAY * -(-(start - end) // DAY) if start > end else start


def collect(s, hours, limit):
    sport = s["category"] == "Sports"
    ms = K.get("/markets", {"series_ticker": s["ticker"], "status": "settled", "limit": 1000})["markets"]
    ms = [dict(m, cut=cutoff(m, sport)) for m in ms if m.get("result") in ("yes", "no") and m.get("latest_expiration_time")]
    ms = [m for m in ms if ts(m["open_time"]) < m["cut"] - 2 * 3600]
    events = sorted({m["event_ticker"] for m in ms})
    random.Random(2).shuffle(events)
    pick = []
    for e in events:
        pick += [m for m in ms if m["event_ticker"] == e]
        if len(pick) >= limit:
            break
    days = {}
    for m in pick[:limit]:
        days.setdefault(m["cut"] // DAY, []).append(m)
    out = []
    for part in days.values():
        a, b = min(m["cut"] for m in part) - hours * 3600, max(m["cut"] for m in part)
        size = min(100, 9500 // ((b - a) // 3600 + 1))
        for i in range(0, len(part), size):
            chunk = {m["ticker"]: m for m in part[i:i + size]}
            d = K.get("/markets/candlesticks", {"market_tickers": ",".join(chunk), "start_ts": a, "end_ts": b, "period_interval": 60})
            for x in d["markets"]:
                m = chunk.get(x["market_ticker"])
                for c in x["candlesticks"] if m else []:
                    if c["end_period_ts"] > m["cut"]:
                        continue
                    p = c.get("price") or {}
                    out.append((s["ticker"], s["category"], s["fee_type"], float(s["fee_multiplier"]), m["event_ticker"], m["ticker"], m["cut"],
                                c["end_period_ts"], K.num(c["yes_bid"]["close_dollars"]), K.num(c["yes_ask"]["close_dollars"]),
                                K.num(p.get("high_dollars")), K.num(p.get("low_dollars")), K.num(c.get("volume_fp")),
                                int(m["result"] == "yes"), (m.get("title") or "")[:80], (m.get("yes_sub_title") or "")[:50]))
    return out


COLS = ["series", "category", "fee_type", "mult", "event", "ticker", "cut", "t", "bid", "ask", "hi", "lo", "vol", "y", "title", "sub"]


def main():
    out, hours, limit, listing, rest = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5:]
    os.makedirs(out, exist_ok=True)
    every = json.load(open(listing))["series"]
    if rest and not rest[0].isdigit():
        todo = [s for s in every if s["ticker"] in rest]
    else:
        todo = [s for s in every if s.get("frequency") not in ("fifteen_min", "hourly", "annual") and s["category"] not in ("Exotics", "Elections")]
        todo.sort(key=lambda s: -K.num(s.get("volume_fp")))
        todo = todo[:int(rest[0]) if rest else 200]
    for i, s in enumerate(todo):
        path = f"{out}/{s['ticker'].replace('/', '_')}.pkl"
        if os.path.exists(path):
            continue
        try:
            r = collect(s, hours, limit)
        except K.KalshiError as e:
            print("FAILED", s["ticker"], e, flush=True)
            continue
        pd.DataFrame(r, columns=COLS).to_pickle(path)
        print(i, s["ticker"], len({x[4] for x in r}), "events", len(r), "rows", flush=True)


if __name__ == "__main__":
    main()
