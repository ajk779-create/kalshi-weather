import time
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
from scipy.stats import norm

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"
HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
MIN_EDGE, MIN_PRICE, MAX_PRICE = 0.06, 0.05, 0.85

df = pd.read_csv("data/backtest_dataset.csv")
df = df[df.target_date < HOLDOUT_START].copy()
df["win"] = (df.result == "yes").astype(int)
df = df.merge(pd.read_csv("data/actual_highs.csv"), on="event_ticker", how="left")
df = df.merge(pd.read_csv("data/hires_forecasts.csv"), on=["series", "target_date"], how="left")
df = df.dropna(subset=["actual", "gem_seamless_d1", "icon_seamless_d1"]).copy()

def bounds(d):
    kind = d.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [d.floor_strike + 0.5, d.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [d.cap_strike - 0.5, d.cap_strike + 0.5], np.inf)
    return lo, hi

def fee(price):
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100

def likely_range(t, n=5000):
    g = t.groupby("date").pnl.agg(["sum", "count"]).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(g), (n, len(g)))
    means = g[pick, 0].sum(1) / g[pick, 1].sum(1)
    return np.percentile(means, [2.5, 97.5])

# 1. Walk-forward GEM + ICON probabilities (identical to test_gem_icon.py)
df["sig"] = 0.5 * (df["gem_seamless_d1"] + df["icon_seamless_d1"])
days = df.drop_duplicates("event_ticker")[["series", "target_date", "sig", "actual"]].copy()
days["error"] = days.actual - days.sig

out = []
for date in sorted(df.target_date.unique()):
    cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
    past = days[days.target_date <= cutoff]
    if past.target_date.nunique() < WARMUP_DAYS:
        continue
    bias = past.groupby("series").error.mean()
    sigma = (past.error - past.series.map(bias)).std()
    today = df[df.target_date == date].copy()
    mu = today.sig + today.series.map(bias)
    lo, hi = bounds(today)
    today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
    out.append(today)

res = pd.concat(out, ignore_index=True)
print(f"Fetching morning (06:00-16:00 UTC day-before) quotes for {len(res)} scored contracts (~90s)...")

# 2. Fetch earliest valid morning quote on day-before
session = requests.Session()
m_bids, m_asks = [], []

for i, r in enumerate(res.itertuples(), 1):
    tdate = datetime.strptime(r.target_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    day_before = tdate - timedelta(days=1)
    start_ts = int(day_before.replace(hour=6, minute=0).timestamp())
    end_ts = int(day_before.replace(hour=16, minute=0).timestamp())
    url = f"{KALSHI_BASE}/series/{r.series}/markets/{r.ticker}/candlesticks"

    bid_val, ask_val = None, None
    for _ in range(3):
        try:
            resp = session.get(url, params={"start_ts": start_ts, "end_ts": end_ts, "period_interval": 60}, timeout=15)
            if resp.status_code == 429:
                time.sleep(1.5)
                continue
            if resp.status_code == 200:
                for c in resp.json().get("candlesticks", []):
                    ya = c.get("yes_ask", {}).get("close_dollars")
                    yb = c.get("yes_bid", {}).get("close_dollars")
                    if ya is not None and yb is not None:
                        ask_val, bid_val = float(ya), float(yb)
                        break
            break
        except Exception:
            time.sleep(0.5)

    m_bids.append(bid_val)
    m_asks.append(ask_val)
    if i % 250 == 0 or i == len(res):
        print(f"  Progress: {i}/{len(res)} | valid morning quotes: {sum(x is not None for x in m_asks)}")
    time.sleep(0.06)

res["m_bid"] = m_bids
res["m_ask"] = m_asks
sub = res.dropna(subset=["m_bid", "m_ask"]).copy()

sub["m_mid"] = 0.5 * (sub.m_bid + sub.m_ask)
sub["e_mid"] = 0.5 * (sub.entry_yes_bid + sub.entry_yes_ask)

print("\n=== MORNING vs EVENING COMPARISON (same contracts) ===")
print(f"Contracts with morning quotes: {len(sub)}/{len(res)}")
print(f"Avg spread -> Morning: {(sub.m_ask - sub.m_bid).mean():.4f} | Evening: {(sub.entry_yes_ask - sub.entry_yes_bid).mean():.4f}")
print("Brier score (lower is better):")
print(f"  GEM + ICON (prev_day1) : {((sub.p - sub.win) ** 2).mean():.4f}")
print(f"  Kalshi MORNING mid     : {((sub.m_mid - sub.win) ** 2).mean():.4f}")
print(f"  Kalshi EVENING mid     : {((sub.e_mid - sub.win) ** 2).mean():.4f}")

rows = []
for r in sub.itertuples():
    p = min(max(r.p, 0.01), 0.99)
    for side, price, prob, won in [
        ("YES", r.m_ask, p, r.win),
        ("NO", round(1 - r.m_bid, 4), 1 - p, 1 - r.win),
    ]:
        if MIN_PRICE <= price <= MAX_PRICE:
            cost = price + fee(price)
            if prob - cost >= MIN_EDGE:
                rows.append((r.target_date, side, won, won - cost))
                break

if not rows:
    print("\nMorning trades: 0")
else:
    t = pd.DataFrame(rows, columns=["date", "side", "win", "pnl"])
    lo_ci, hi_ci = likely_range(t)
    print(f"\nMorning Trades (min_edge=6%): {len(t)} | win={t.win.mean():.1%} | "
          f"total=${t.pnl.sum():+.2f} | avg=${t.pnl.mean():+.4f} [{lo_ci:+.4f}, {hi_ci:+.4f}]")
