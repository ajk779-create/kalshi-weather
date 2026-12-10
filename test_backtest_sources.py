import requests
from datetime import datetime, timezone

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"

# 1. Test Kalshi hourly candlesticks for KXHIGHNY-26DEC07-B66.5
print("--- 1. Testing Kalshi Candlesticks ---")
start_ts = int(datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc).timestamp())
end_ts = int(datetime(2026, 12, 8, 5, 0, tzinfo=timezone.utc).timestamp())

r_c = requests.get(
    f"{KALSHI_BASE}/series/KXHIGHNY/markets/KXHIGHNY-26DEC07-B66.5/candlesticks",
    params={"start_ts": start_ts, "end_ts": end_ts, "period_interval": 60},
    timeout=15,
)
print("Status:", r_c.status_code)
candles = r_c.json().get("candlesticks", [])
print(f"Hourly candles returned: {len(candles)}")
if candles:
    print("Sample candle:", candles[0])

# 2. Test Open-Meteo Previous Runs API (1-day & 2-day lead forecasts for Dec 7)
print("\n--- 2. Testing Open-Meteo Previous Runs API ---")
r_wx = requests.get(
    "https://previous-runs-api.open-meteo.com/v1/forecast",
    params={
        "latitude": 40.7829,
        "longitude": -73.9654,
        "daily": "temperature_2m_max,temperature_2m_max_previous_day1,temperature_2m_max_previous_day2",
        "models": "gfs_seamless,ecmwf_ifs025",
        "temperature_unit": "fahrenheit",
        "start_date": "2026-12-06",
        "end_date": "2026-12-07",
        "timezone": "America/New_York",
    },
    timeout=15,
)
print("Status:", r_wx.status_code)
print(r_wx.json().get("daily", {}))
