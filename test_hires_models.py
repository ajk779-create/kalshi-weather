import requests

MODELS = [
    "gfs_hrrr",
    "ncep_nbm_conus",
    "ncep_nam_conus",
    "gem_seamless",
    "icon_seamless",
]

for m in MODELS:
    r = requests.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": 40.7829,
            "longitude": -73.9654,
            "hourly": "temperature_2m,temperature_2m_previous_day1",
            "models": m,
            "temperature_unit": "fahrenheit",
            "start_date": "2026-10-15",
            "end_date": "2026-10-16",
            "timezone": "America/New_York",
        },
        timeout=15,
    )
    if r.status_code != 200:
        print(f"{m:18s} -> HTTP {r.status_code}")
    else:
        h = r.json().get("hourly", {})
        d0 = [x for x in h.get("temperature_2m", []) if x is not None]
        d1 = [x for x in h.get("temperature_2m_previous_day1", []) if x is not None]
        print(f"{m:18s} -> OK | day0={len(d0)} vals | prev_day1={len(d1)} vals")
