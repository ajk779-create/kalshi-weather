"""Choose the weather correction's memory on October-November, then test it on December.

    python research/weather_calibration.py
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from brain import weather as W

FIRST_LIVE = "2026-12-01"


def walk(errors, days, half_life):
    """Average log score and size of the misses, each day predicted from earlier days only."""
    z, ll = [], []
    for day in days:
        prev = (pd.Timestamp(day) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")  # bets are placed the day before
        bias, sd = W.fit(errors, prev, half_life)
        if bias:
            x = errors[errors.target_date == day]
            r = x.error - x.series.map(bias)
            z += list(r / sd)
            ll += list(-np.log(sd) - (r / sd) ** 2 / 2)
    return np.mean(ll), np.array(z)


def main():
    snaps, settled = pd.read_csv("data/live_snapshots.csv"), pd.read_csv("data/live_settled.csv")
    errors = W.past_errors(snaps, settled)
    days = sorted(errors.target_date.unique())
    print("October-November (used to choose)")
    for h in (5, 10, 20, 40, 1000):
        s, z = walk(errors, [d for d in days if "2026-10-15" <= d < FIRST_LIVE], h)
        print(f"  half-life {h:4d}: score {s:.4f}  misses {np.sqrt((z ** 2).mean()):.2f}x expected  n {len(z)}")
    print("December (not used to choose)")
    for h in (5, 10, 20, 40, 1000):
        s, z = walk(errors, [d for d in days if d >= FIRST_LIVE], h)
        print(f"  half-life {h:4d}: score {s:.4f}  misses {np.sqrt((z ** 2).mean()):.2f}x expected  n {len(z)}")


if __name__ == "__main__":
    main()
