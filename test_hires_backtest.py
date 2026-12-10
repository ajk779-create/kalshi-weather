import time
import numpy as np
import pandas as pd
import requests
from scipy.stats import norm

HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
MODELS = ["gfs_hrrr", "ncep_nbm_conus", "ncep_nam_conus", "gem_seamless", "icon_seamless"]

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
actuals = pd.read_csv("data/actual_highs.csv")
df = df.merge(actuals, on="event_ticker", how="left")
df = df.dropna(subset=["actual", "entry_yes_bid", "entry_yes_ask"]).copy()

min_date, max_date = df.target_date.min(), df.target_date.max()
print(f"Fetching high-res prev_day1 forecasts ({min_date} to {max_date})...")

wx_rows = []
for series, cfg in CITIES.items():
    r = requests.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": cfg["lat"],
            "longitude": cfg["lon"],
            "hourly": "temperature_2m_previous_day1",
            "models": ",".join(MODELS),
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
    agg_dict = {f"{m}_d1": (f"temperature_2m_previous_day1_{m}", "max") for m in MODELS}
    daily = hdf.groupby("target_date", as_index=False).agg(**agg_dict)
    daily["series"] = series
    wx_rows.append(daily)
    time.sleep(0.2)

wx_hi = pd.concat(wx_rows, ignore_index=True)
wx_hi.to_csv("data/hires_forecasts.csv", index=False)
df = df.merge(wx_hi, on=["series", "target_date"], how="left")

# 1. Raw RMSE comparison across all 7 models
days = df.drop_duplicates("event_ticker").copy()
all_cols = ["gfs_d1", "ecmwf_d1"] + [f"{m}_d1" for m in MODELS]
print("\n=== 1. MODEL ACCURACY vs ACTUAL HIGH (281 city-days, pre-Nov 17) ===")
for c in all_cols:
    sub = days.dropna(subset=[c])
    err = sub.actual - sub[c]
    rmse = np.sqrt(np.mean(err ** 2))
    mae = np.mean(np.abs(err))
    print(f"  {c:20s} | n={len(sub):3d} | bias={err.mean():+5.2f} F | MAE={mae:4.2f} F | RMSE={rmse:4.2f} F")

# 2. Walk-forward Brier test (same strict rules as backtest_v2.py)
def bounds(d):
    kind = d.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [d.floor_strike + 0.5, d.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [d.cap_strike - 0.5, d.cap_strike + 0.5], np.inf)
    return lo, hi

def eval_signal(d, col_list, label):
    x = d.copy()
    x["sig"] = x[col_list].mean(axis=1)
    x = x.dropna(subset=["sig"]).copy()
    day_df = x.drop_duplicates("event_ticker")[["series", "target_date", "sig", "actual"]].copy()
    day_df["error"] = day_df.actual - day_df.sig
    out = []
    for date in sorted(x.target_date.unique()):
        cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        past = day_df[day_df.target_date <= cutoff]
        if past.target_date.nunique() < WARMUP_DAYS:
            continue
        bias = past.groupby("series").error.mean()
        sigma = (past.error - past.series.map(bias)).std()
        today = x[x.target_date == date].copy()
        mu = today.sig + today.series.map(bias)
        lo, hi = bounds(today)
        today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
        out.append(today)
    res = pd.concat(out)
    mid = (res.entry_yes_bid + res.entry_yes_ask) / 2
    b_mod = ((res.p - res.win) ** 2).mean()
    b_mkt = ((mid - res.win) ** 2).mean()
    print(f"  {label:30s} | Brier={b_mod:.4f} | Kalshi={b_mkt:.4f} | gap={b_mod - b_mkt:+.4f}")

print("\n=== 2. WALK-FORWARD BRIER SCORE vs KALSHI (lower is better) ===")
eval_signal(df, ["gfs_d1", "ecmwf_d1"], "Old: GFS + ECMWF")
eval_signal(df, ["ncep_nbm_conus_d1"], "NBM alone")
eval_signal(df, ["gfs_hrrr_d1"], "HRRR alone")
eval_signal(df, ["ncep_nbm_conus_d1", "gfs_hrrr_d1"], "NBM + HRRR")
eval_signal(df, ["ncep_nbm_conus_d1", "gfs_hrrr_d1", "ecmwf_d1", "icon_seamless_d1"], "NBM + HRRR + ECMWF + ICON")
