"""Who really makes money on Kalshi? Uses every public trade, so fills are real, not assumed.

Each trade names the taker's side. The resting order on the other side earned the mirror image,
adverse selection included, which is the honest estimate of what quoting that market pays.

    python3 research/maker_flow.py OUT_DIR SERIES [SERIES ...]
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K

MAX_CALLS = 60


def ts(s):
    return int(pd.Timestamp(s).timestamp())


def collect(series):
    ms = K.get("/markets", {"series_ticker": series, "status": "settled", "limit": 1000})["markets"]
    ms = [m for m in ms if m.get("result") in ("yes", "no") and K.num(m.get("volume_fp")) > 0]
    events = sorted({m["event_ticker"] for m in ms})
    random.Random(1).shuffle(events)
    rows, calls = [], 0
    for e in events:
        for m in (m for m in ms if m["event_ticker"] == e):
            d = K.get("/markets/trades", {"ticker": m["ticker"], "limit": 1000})
            calls += 1
            truncated = bool(d.get("cursor"))
            for x in d["trades"]:
                if x.get("is_block_trade"):
                    continue
                rows.append((series, e, m["ticker"], ts(x["created_time"]), K.num(x["yes_price_dollars"]), K.num(x["count_fp"]),
                             x["taker_side"], int(m["result"] == "yes"), ts(m["open_time"]), ts(m["close_time"]), truncated))
        if calls >= MAX_CALLS:
            break
    return rows


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for s in sys.argv[2:]:
        path = f"{out}/{s}.json"
        if os.path.exists(path):
            continue
        r = collect(s)
        json.dump(r, open(path, "w"))
        print(s, len(r), flush=True)


if __name__ == "__main__":
    main()
