import time
import re
from datetime import datetime, timedelta, timezone
import requests
import pandas as pd

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"

CITIES = {
    "KXHIGHNY":  {"lat": 40.7829, "lon": -73.9654, "tz": "America/New_York"},     # Central Park (KNYC)
    "KXHIGHCHI": {"lat": 41.7868, "lon": -87.7522, "tz": "America/Chicago"},      # Midway (KMDW)
    "KXHIGHMIA": {"lat": 25.7959, "lon": -80.2870, "tz": "America/New_York"},     # Miami Intl (KMIA)
    "KXHIGHAUS": {"lat": 30.1975, "lon": -97.6664, "tz": "America/Chicago"},      # Austin-Bergstrom (KAUS)
    "KXHIGHLAX": {"lat": 33.9416, "lon": -118.4085, "tz": "America/Los_Angeles"}, # LAX (KLAX)
    "KXHIGHDEN": {"lat": 39.8561, "lon": -104.6737, "tz": "America/Denver"},      # Denver Intl (KDEN)
}

df = pd.read_csv("data/kalshi_weather_settled.csv")

# Extract target date from ticker (e.g., KXHIGHNY-26DEC07-B66.5 -> 2026-12-07)
def parse_target_date(ticker):
    m = re.search(r"-(\d{2}[A-Z]{3}\d{2})-", str(ticker))
    if not m:
        return None
    return datetime.strptime(m.group(1), "%y%b%d").strftime("%Y-%m-%d")

df["target_date"] = df["ticker"].apply(parse_target_date)
df = df.dropna(subset=["target_date"]).copy()

min_date = df["target_date"].min()
max_date = df["target_date"].max()
print(f"Loaded {len(df)} contracts from {min_date} to {max_date}")

# 1. Fetch archived Open-Meteo Previous Runs forecasts for all 6 stations
print("\n--- 1. Fetching archived GFS + ECMWF forecasts ---")
wx_rows = []
for series, cfg in CITIES.items():
    print(f"  Fetching {series}...")
    r = requests.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": cfg["lat"],
            "longitude": cfg["lon"],
            "hourly": "temperature_2m_previous_day1,temperature_2m_previous_day2",
            "models": "gfs_seamless,ecmwf_ifs025",
            "temperature_unit": "fahrenheit",
            "start_date": min_date,
            "end_date": max_date,
            "timezone": cfg["tz"],
        },
        timeout=30,
    )
    r.raise_for_status()
    h = r.json().get("hourly", {})
    hdf = pd.DataFrame(h)
    hdf["target_date"] = hdf["time"].str.slice(0, 10)
    daily = hdf.groupby("target_date", as_index=False).agg(
        gfs_d1=("temperature_2m_previous_day1_gfs_seamless", "max"),
        gfs_d2=("temperature_2m_previous_day2_gfs_seamless", "max"),
        ecmwf_d1=("temperature_2m_previous_day1_ecmwf_ifs025", "max"),
        ecmwf_d2=("temperature_2m_previous_day2_ecmwf_ifs025", "max"),
    )
    daily["series"] = series
    wx_rows.append(daily)
    time.sleep(0.2)

wx_df = pd.concat(wx_rows, ignore_index=True)
wx_df.to_csv("data/weather_forecasts.csv", index=False)
print(f"Saved {len(wx_df)} city-day forecasts to data/weather_forecasts.csv")

# 2. Fetch Kalshi day-before entry prices (12:00 - 23:59 UTC the day before target_date)
print("\n--- 2. Fetching Kalshi day-before candlesticks (~3-4 mins) ---")
session = requests.Session()
bids, asks, vols = [], [], []

for idx, row in df.iterrows():
    tdate = datetime.strptime(row["target_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    day_before = tdate - timedelta(days=1)
    start_ts = int(day_before.replace(hour=12, minute=0).timestamp())
    end_ts = int(day_before.replace(hour=23, minute=59).timestamp())

    bid_val, ask_val, vol_val = None, None, 0.0
    url = f"{KALSHI_BASE}/series/{row['series']}/markets/{row['ticker']}/candlesticks"

    for attempt in range(3):
        try:
            r = session.get(
                url,
                params={"start_ts": start_ts, "end_ts": end_ts, "period_interval": 60},
                timeout=15,
            )
            if r.status_code == 429:
                time.sleep(1.5)
                continue
            if r.status_code == 200:
                candles = r.json().get("candlesticks", [])
                for c in reversed(candles):
                    ya = c.get("yes_ask", {}).get("close_dollars")
                    yb = c.get("yes_bid", {}).get("close_dollars")
                    if ya is not None and yb is not None:
                        ask_val = float(ya)
                        bid_val = float(yb)
                        vol_val = sum(float(x.get("volume_fp") or 0) for x in candles)
                        break
            break
        except Exception:
            time.sleep(0.5)

    bids.append(bid_val)
    asks.append(ask_val)
    vols.append(vol_val)

    if (len(bids)) % 250 == 0 or len(bids) == len(df):
        valid = sum(1 for x in asks if x is not None)
        print(f"  Progress: {len(bids)}/{len(df)} contracts | valid prices found: {valid}")
    time.sleep(0.06)

df["entry_yes_bid"] = bids
df["entry_yes_ask"] = asks
df["day_before_vol"] = vols

merged = df.merge(wx_df, on=["series", "target_date"], how="left")
merged.to_csv("data/backtest_dataset.csv", index=False)

print("\n=== DATASET READY ===")
print(f"Total rows: {len(merged)}")
print(f"Rows with valid day-before ask price: {merged['entry_yes_ask'].notna().sum()}")
print(f"Rows with valid GFS + ECMWF day-1 forecasts: {merged[['gfs_d1', 'ecmwf_d1']].notna().all(axis=1).sum()}")
print("\nSample merged rows:")
cols = ["ticker", "target_date", "result", "entry_yes_bid", "entry_yes_ask", "gfs_d1", "ecmwf_d1"]
print(merged[merged["entry_yes_ask"].notna()][cols].head(8).to_string(index=False))
