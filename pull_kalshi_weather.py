import time
import requests
import pandas as pd

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = [
    "KXHIGHNY",
    "KXHIGHCHI",
    "KXHIGHMIA",
    "KXHIGHAUS",
    "KXHIGHLAX",
    "KXHIGHDEN",
]

rows = []

for series in SERIES:
    print(f"Fetching settled markets for {series}...")
    cursor = None
    series_count = 0

    while True:
        params = {
            "series_ticker": series,
            "status": "settled",
            "limit": 1000,
        }
        if cursor:
            params["cursor"] = cursor

        r = requests.get(f"{KALSHI_BASE}/markets", params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
        markets = data.get("markets", [])

        for m in markets:
            rows.append({
                "series": series,
                "ticker": m.get("ticker"),
                "event_ticker": m.get("event_ticker"),
                "title": m.get("title"),
                "subtitle": m.get("subtitle"),
                "strike_type": m.get("strike_type"),
                "floor_strike": m.get("floor_strike"),
                "cap_strike": m.get("cap_strike"),
                "close_time": m.get("close_time"),
                "result": m.get("result"),
                "last_price": m.get("last_price_dollars"),
                "volume": m.get("volume"),
                "open_interest": m.get("open_interest"),
            })
            series_count += 1

        cursor = data.get("cursor")
        if not cursor or not markets:
            break
        time.sleep(0.15)

    print(f"  -> {series_count} settled contracts")

df = pd.DataFrame(rows)
df.to_csv("data/kalshi_weather_settled.csv", index=False)

print("\n=== SUMMARY ===")
print(f"Total settled contracts saved: {len(df)}")
if not df.empty:
    print(f"Date range (close_time): {df['close_time'].min()} to {df['close_time'].max()}")
    print("\nContracts per series:")
    print(df["series"].value_counts().to_string())
    print("\nSample rows:")
    print(df[["ticker", "strike_type", "floor_strike", "cap_strike", "result", "volume"]].head(8).to_string(index=False))
