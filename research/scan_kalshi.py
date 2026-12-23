"""Download daily bid/ask history for recently settled markets across Kalshi's series.

One row per market per day: the quote standing at midnight ET, a clock time chosen without
reference to how or when the market later resolved. Only quotes from before the market closed
are kept, so nothing in a row knows the outcome except the `y` column.

    python3 research/scan_kalshi.py OUT_DIR [N_SERIES]
"""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K

MAX_MARKETS = 300
SKIP = {"fifteen_min", "hourly"}  # open for under a day, so they have no midnight quote


def ts(s):
    return int(pd.Timestamp(s).timestamp())


def rows_for(series: dict) -> list:
    t = series["ticker"]
    d = K.get("/markets", {"series_ticker": t, "status": "settled", "limit": 1000})
    ms = [m for m in d["markets"] if m.get("result") in ("yes", "no") and ts(m["close_time"]) - ts(m["open_time"]) > 6 * 3600]
    events = sorted({m["event_ticker"] for m in ms})
    random.Random(0).shuffle(events)
    pick = []
    for e in events:  # whole events, so a ladder is never half sampled
        pick += [m for m in ms if m["event_ticker"] == e]
        if len(pick) >= MAX_MARKETS:
            break
    out, now = [], int(time.time())
    for i in range(0, min(len(pick), MAX_MARKETS), 100):
        chunk = {m["ticker"]: m for m in pick[i:i + 100]}
        c = K.get("/markets/candlesticks", {"market_tickers": ",".join(chunk), "start_ts": now - 55 * 86400,
                                            "end_ts": now, "period_interval": 1440})
        for mk in c["markets"]:
            m = chunk.get(mk["market_ticker"])
            if not m:
                continue
            close, vol = ts(m["close_time"]), 0.0
            for k in mk["candlesticks"]:
                vol += K.num(k.get("volume_fp")) or 0
                if k["end_period_ts"] >= close - 60:
                    continue
                out.append(dict(series=t, category=series["category"], fee_type=series["fee_type"], mult=series["fee_multiplier"],
                                event=m["event_ticker"], ticker=m["ticker"], t=k["end_period_ts"], close=close,
                                bid=K.num(k["yes_bid"]["close_dollars"]), ask=K.num(k["yes_ask"]["close_dollars"]),
                                vol=vol, oi=K.num(k.get("open_interest_fp")), y=int(m["result"] == "yes"),
                                title=(m.get("title") or "")[:90], sub=(m.get("yes_sub_title") or "")[:50]))
    return out


def main():
    out_dir, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 300
    os.makedirs(out_dir, exist_ok=True)
    s = K.get("/series", {"include_volume": "true"}, timeout=90)["series"]
    s = [x for x in s if x.get("frequency") not in SKIP and x["category"] != "Exotics"]
    s.sort(key=lambda x: -K.num(x.get("volume_fp")))
    for i, x in enumerate(s[:n]):
        path = f"{out_dir}/{x['ticker'].replace('/', '_')}.json"
        if os.path.exists(path):
            continue
        try:
            r = rows_for(x)
        except K.KalshiError as e:
            print("FAILED", x["ticker"], e, flush=True)
            continue
        json.dump(r, open(path, "w"))
        print(i, x["ticker"], len(r), flush=True)


if __name__ == "__main__":
    main()
