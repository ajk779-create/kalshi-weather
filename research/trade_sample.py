"""The last 1,000 public trades before random moments since November, across every Kalshi market.

Each trade names the taker's side, so the resting order opposite earned the mirror image. That is
what makers and takers really earned, adverse selection included, with no assumed fills.

    python3 research/trade_sample.py OUT.pkl N_MOMENTS
"""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K
from hourly import ts


def moment(t):
    d = K.get("/markets/trades", {"max_ts": t, "min_ts": t - 900, "limit": 1000})
    return [(t, x["ticker"], ts(x["created_time"]), K.num(x["yes_price_dollars"]), K.num(x["count_fp"]), x["taker_side"])
            for x in d["trades"] if not x.get("is_block_trade")]


def main():
    out, n = sys.argv[1], int(sys.argv[2])
    a, b = ts("2026-11-03T00:00:00Z"), ts("2026-12-21T00:00:00Z")
    rng = random.Random(11)
    times, rows = [rng.randrange(a, b) for _ in range(n)], []
    with ThreadPoolExecutor(3) as ex:
        for i, r in enumerate(ex.map(moment, times)):
            rows += r
            if i % 50 == 49 or i == n - 1:
                pd.DataFrame(rows, columns=["moment", "ticker", "t", "p", "count", "taker"]).to_pickle(out)
                print(i + 1, len(rows), flush=True)


if __name__ == "__main__":
    main()
