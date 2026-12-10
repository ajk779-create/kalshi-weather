import requests

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"

print("--- 1. Testing Kalshi Historical Cutoff ---")
r_cutoff = requests.get(f"{KALSHI_BASE}/historical/cutoff", timeout=15)
print("Status:", r_cutoff.status_code)
print(r_cutoff.json())

print("\n--- 2. Testing Kalshi KXHIGHNY Markets ---")
r_mkts = requests.get(
    f"{KALSHI_BASE}/markets",
    params={"series_ticker": "KXHIGHNY", "limit": 5},
    timeout=15,
)
print("Status:", r_mkts.status_code)
markets = r_mkts.json().get("markets", [])
print(f"Found {len(markets)} markets:")
for m in markets:
    print(
        f"  {m.get('ticker')} | status={m.get('status')} | "
        f"yes_bid={m.get('yes_bid_dollars')} | yes_ask={m.get('yes_ask_dollars')} | "
        f"result={m.get('result')}"
    )

print("\n--- 3. Testing Open-Meteo Ensemble API (NYC Central Park) ---")
r_wx = requests.get(
    "https://ensemble-api.open-meteo.com/v1/ensemble",
    params={
        "latitude": 40.7829,
        "longitude": -73.9654,
        "hourly": "temperature_2m",
        "models": "gfs_seamless,ecmwf_ifs025",
        "temperature_unit": "fahrenheit",
        "forecast_days": 2,
    },
    timeout=15,
)
print("Status:", r_wx.status_code)
hourly_keys = [k for k in r_wx.json().get("hourly", {}).keys() if "temperature_2m" in k]
print(f"Ensemble members returned: {len(hourly_keys)}")
