import requests

r = requests.get(
    "https://previous-runs-api.open-meteo.com/v1/forecast",
    params={
        "latitude": 40.7829,
        "longitude": -73.9654,
        "hourly": "temperature_2m,temperature_2m_previous_day1,temperature_2m_previous_day2",
        "models": "gfs_seamless,ecmwf_ifs025",
        "temperature_unit": "fahrenheit",
        "start_date": "2026-12-06",
        "end_date": "2026-12-07",
        "timezone": "America/New_York",
    },
    timeout=15,
)
print("Status:", r.status_code)
if r.status_code != 200:
    print(r.text)
else:
    data = r.json().get("hourly", {})
    print("Keys returned:", list(data.keys()))
    for k, v in data.items():
        if k != "time":
            vals = [x for x in v if x is not None]
            print(f"  {k}: {len(vals)} values, max={max(vals) if vals else None}")
