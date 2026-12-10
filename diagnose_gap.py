import time
import numpy as np
import pandas as pd
import requests
from scipy.stats import norm

HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
CITIES = {
    "KXHIGHNY":  {"lat": 40.7829, "lon": -73.9654, "tz": "America/New_York"},
    "KXHIGHCHI": {"lat": 41.7868, "lon": -87.7522, "tz": "America/Chicago"},
    "KXHIGHMIA": {"lat": 25.7959, "lon": -80.2870, "tz": "America/New_York"},
    "KXHIGHAUS": {"lat": 30.1975, "lon": -97.6664, "tz": "America/Chicago"},
    "KXHIGHLAX": {"lat": 33.9416, "lon": -118.4085, "tz": "America/Los_Angeles"},
    "KXHIGHDEN": {"lat": 39.8561, "lon": -104.6737, "tz": "America/Denver"},
}

df = pd.read_csv("data/backtest_dataset.csv")
df = df[df.target_date < HOLDOUT_START].copy()
df["win"] = (df.result == "yes").astype(int)
df = df.merge(pd.read_csv("data/actual_highs.csv"), on="event_ticker", how="left")
df = df.merge(pd.read_csv("data/hires_forecasts.csv"), on=["series", "target_date"], how="left")
df = df.dropna(subset=["actual", "entry_yes_bid", "entry_yes_ask"]).copy()

# Fetch day-0 (freshest) GEM + ICON strictly as a timing diagnostic
min_date, max_date = df.target_date.min(), df.target_date.max()
wx_rows = []
for series, cfg in CITIES.items():
    r = requests.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": cfg["lat"],
            "longitude": cfg["lon"],
            "hourly": "temperature_2m",
            "models": "gem_seamless,icon_seamless",
            "temperature_unit": "fahrenheit",
            "start_date": min_date,
            "end_date": max_date,
            "timezone": cfg["tz"],
        },
        timeout=30,
    )
    r.raise_for_status()
    hdf = pd.DataFrame(r.json().get("hourly", {}))
    hdf["target_date"] = hdf["time"].str.slice(0, 10)
    daily = hdf.groupby("target_date", as_index=False).agg(
        gem_d0=("temperature_2m_gem_seamless", "max"),
        icon_d0=("temperature_2m_icon_seamless", "max"),
    )
    daily["series"] = series
    wx_rows.append(daily)
    time.sleep(0.15)

df = df.merge(pd.concat(wx_rows, ignore_index=True), on=["series", "target_date"], how="left")

def bounds(d):
    kind = d.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [d.floor_strike + 0.5, d.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [d.cap_strike - 0.5, d.cap_strike + 0.5], np.inf)
    return lo, hi

def eval_wf(cols, label, sigma_mult=1.0):
    x = df.copy()
    x["sig"] = x[cols].mean(axis=1)
    days = x.drop_duplicates("event_ticker")[["series", "target_date", "sig", "actual"]].copy()
    days["error"] = days.actual - days.sig
    out = []
    for date in sorted(x.target_date.unique()):
        cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        past = days[days.target_date <= cutoff]
        if past.target_date.nunique() < WARMUP_DAYS:
            continue
        bias = past.groupby("series").error.mean()
        sigma = (past.error - past.series.map(bias)).std() * sigma_mult
        today = x[x.target_date == date].copy()
        mu = today.sig + today.series.map(bias)
        lo, hi = bounds(today)
        today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
        out.append(today)
    res = pd.concat(out)
    mid = (res.entry_yes_bid + res.entry_yes_ask) / 2
    b_mod = ((res.p - res.win) ** 2).mean()
    b_mkt = ((mid - res.win) ** 2).mean()
    print(f"  {label:38s} | Brier={b_mod:.4f} | Kalshi={b_mkt:.4f} | gap={b_mod - b_mkt:+.4f}")

print("=== 1. SIGMA CALIBRATION CHECK (GEM + ICON prev_day1) ===")
for mult in [0.85, 1.0, 1.15, 1.30]:
    eval_wf(["gem_seamless_d1", "icon_seamless_d1"], f"prev_day1 (sigma x {mult:.2f})", mult)

print("\n=== 2. TIMING CEILING CHECK (day0 vs prev_day1) ===")
eval_wf(["gem_d0", "icon_d0"], "GEM + ICON day0 (fresh run ceiling)", 1.0)
