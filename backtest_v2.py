"""Gate 1 backtest, corrected. Uses ONLY dates before the old holdout."""
import os
import time

import numpy as np
import pandas as pd
import requests
from scipy.stats import norm

BASE = "https://external-api.kalshi.com/trade-api/v2"
HOLDOUT_START = "2026-11-17"   # same split as the first test
WARMUP_DAYS = 14               # history needed before the model may trade
MIN_EDGE, MIN_PRICE, MAX_PRICE = 0.06, 0.05, 0.85   # unchanged from v1
CACHE = "data/actual_highs.csv"


def fetch_actual_highs(wanted):
    """Read the temperature Kalshi settled on (expiration_value) per day."""
    found = {}
    for series in sorted({e.split("-")[0] for e in wanted}):
        need = {e for e in wanted if e.startswith(series + "-")}
        for path, extra in (("/markets", {"status": "settled"}),
                            ("/historical/markets", {})):
            cursor, retries = None, 0
            while not need <= set(found):
                params = {"series_ticker": series, "limit": 1000, **extra}
                if cursor:
                    params["cursor"] = cursor
                r = requests.get(BASE + path, params=params, timeout=30)
                if r.status_code == 429 and retries < 10:
                    retries += 1
                    time.sleep(2)
                    continue
                r.raise_for_status()
                body = r.json()
                for m in body.get("markets", []):
                    try:
                        value = float(m.get("expiration_value"))
                    except (TypeError, ValueError):
                        continue
                    if m.get("event_ticker") in need:
                        found[m["event_ticker"]] = value
                cursor = body.get("cursor")
                time.sleep(0.2)
                if not cursor:
                    break
        print(f"  {series}: {len(need & set(found))}/{len(need)} days found")
    return pd.DataFrame(sorted(found.items()), columns=["event_ticker", "actual"])


def bounds(df):
    """Temperature range each contract covers, with half-degree edges.
    'greater than 73' means 74 or higher. 'less than 66' means 65 or lower."""
    kind = df.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [df.floor_strike + 0.5, df.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [df.cap_strike - 0.5, df.cap_strike + 0.5], np.inf)
    return lo, hi


def fee(price):
    # Taker fee for one contract, rounded up to the next cent (cautious)
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100


def walk_forward(df, lead):
    """For each day, fit bias and spread using only days at least 2 days older."""
    d = df.copy()
    d["blend"] = (d[f"gfs_{lead}"] + d[f"ecmwf_{lead}"]) / 2
    days = d.drop_duplicates("event_ticker")[
        ["series", "target_date", "blend", "actual"]].copy()
    days["error"] = days.actual - days.blend
    out = []
    for date in sorted(d.target_date.unique()):
        cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        past = days[days.target_date <= cutoff]
        if past.target_date.nunique() < WARMUP_DAYS:
            continue
        bias = past.groupby("series").error.mean()
        sigma = (past.error - past.series.map(bias)).std()
        today = d[d.target_date == date].copy()
        mu = today.blend + today.series.map(bias)
        lo, hi = bounds(today)
        today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
        out.append(today)
    return pd.concat(out)


def trades(d):
    rows = []
    for r in d.itertuples():
        p = min(max(r.p, 0.01), 0.99)
        options = [("YES", r.entry_yes_ask, p, r.win),
                   ("NO", round(1 - r.entry_yes_bid, 4), 1 - p, 1 - r.win)]
        for side, price, prob, won in options:
            if MIN_PRICE <= price <= MAX_PRICE:
                cost = price + fee(price)
                if prob - cost >= MIN_EDGE:
                    rows.append((r.target_date, side, won, won - cost))
                    break
    return pd.DataFrame(rows, columns=["date", "side", "win", "pnl"])


def likely_range(t, n=5000):
    """95% range for average profit, reshuffling whole days."""
    g = t.groupby("date").pnl.agg(["sum", "count"]).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(g), (n, len(g)))
    means = g[pick, 0].sum(1) / g[pick, 1].sum(1)
    return np.percentile(means, [2.5, 97.5])


def report(d, label):
    t = trades(d)
    mid = (d.entry_yes_bid + d.entry_yes_ask) / 2
    print(f"\n=== {label} ===")
    print(f"Days scored: {d.target_date.nunique()} | contracts: {len(d)}")
    print("Accuracy score (lower is better):")
    print(f"  our model          {((d.p - d.win) ** 2).mean():.4f}")
    print(f"  Kalshi's own price {((mid - d.win) ** 2).mean():.4f}")
    print(f"  guess 1-in-6       {((1 / 6 - d.win) ** 2).mean():.4f}")
    if t.empty:
        print("No trades.")
        return
    lo, hi = likely_range(t)
    print(f"Trades: {len(t)} | win rate {t.win.mean():.1%} | total ${t.pnl.sum():+.2f}")
    print(f"Average per contract: ${t.pnl.mean():+.4f} "
          f"(likely range ${lo:+.4f} to ${hi:+.4f})")
    for side, s in t.groupby("side"):
        print(f"  {side}: {len(s)} trades, ${s.pnl.sum():+.2f}")


def main():
    df = pd.read_csv("data/backtest_dataset.csv")
    df = df[df.target_date < HOLDOUT_START].copy()
    df["win"] = (df.result == "yes").astype(int)

    wanted = set(df.event_ticker)
    cache = pd.read_csv(CACHE) if os.path.exists(CACHE) else None
    if cache is None or not wanted <= set(cache.event_ticker):
        print("Fetching recorded temperatures from Kalshi...")
        cache = fetch_actual_highs(wanted)
        cache.to_csv(CACHE, index=False)
    df = df.merge(cache, on="event_ticker", how="left")

    print("\n=== DATA CHECKS ===")
    print(f"City-days: {len(wanted)} | missing temperature: "
          f"{df[df.actual.isna()].event_ticker.nunique()}")
    df = df.dropna(subset=["actual", "gfs_d1", "ecmwf_d1", "gfs_d2", "ecmwf_d2",
                           "entry_yes_bid", "entry_yes_ask"])
    if df.empty:
        print("STOPPING: no usable rows. Send this output back.")
        return
    lo, hi = bounds(df)
    bad = df[((df.actual > lo) & (df.actual < hi)).astype(int) != df.win]
    print(f"Contracts where our range rule disagrees with Kalshi's result: {len(bad)}")
    if len(bad):
        print(bad[["ticker", "strike_type", "floor_strike", "cap_strike",
                   "actual", "result"]].head(10).to_string(index=False))
        print("STOPPING: fix this before trusting any profit number.")
        return

    report(walk_forward(df, "d1"), "1-DAY-AHEAD FORECAST")
    report(walk_forward(df, "d2"), "2-DAY-AHEAD FORECAST (stricter timing)")
    print(f"\nDates from {HOLDOUT_START} onward were not used.")


if __name__ == "__main__":
    main()
