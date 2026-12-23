import os
import sys
import time
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import requests

from brain import kalshi as K

SNAPSHOT_CSV = "data/live_snapshots.csv"
SETTLED_CSV = "data/live_settled.csv"

CITIES = {
    "KXHIGHNY":  {"lat": 40.7829, "lon": -73.9654, "tz": "America/New_York"},
    "KXHIGHCHI": {"lat": 41.7868, "lon": -87.7522, "tz": "America/Chicago"},
    "KXHIGHMIA": {"lat": 25.7959, "lon": -80.2870, "tz": "America/New_York"},
    "KXHIGHAUS": {"lat": 30.1975, "lon": -97.6664, "tz": "America/Chicago"},
    "KXHIGHLAX": {"lat": 33.9416, "lon": -118.4085, "tz": "America/Los_Angeles"},
    "KXHIGHDEN": {"lat": 39.8561, "lon": -104.6737, "tz": "America/Denver"},
}

DET_MODELS = ["gem_seamless", "icon_seamless", "gfs_seamless", "ecmwf_ifs025", "ncep_nbm_conus"]


def parse_event_date(event_ticker):
    # e.g. KXHIGHNY-26DEC09 -> 2026-12-09
    part = event_ticker.split("-")[-1]
    return datetime.strptime(part, "%y%b%d").strftime("%Y-%m-%d")


def fetch_live_weather(cfg):
    # 1. Deterministic models (next 3 days)
    r_det = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": cfg["lat"],
            "longitude": cfg["lon"],
            "hourly": "temperature_2m",
            "models": ",".join(DET_MODELS),
            "temperature_unit": "fahrenheit",
            "forecast_days": 3,
            "timezone": cfg["tz"],
        },
        timeout=20,
    )
    r_det.raise_for_status()
    hdf = pd.DataFrame(r_det.json().get("hourly", {}))
    hdf["date"] = hdf["time"].str.slice(0, 10)
    det_by_date = {}
    for dt, grp in hdf.groupby("date"):
        det_by_date[dt] = {
            m: float(grp[f"temperature_2m_{m}"].max())
            for m in DET_MODELS
            if f"temperature_2m_{m}" in grp and grp[f"temperature_2m_{m}"].notna().any()
        }

    # 2. 82-member Ensemble (GFS + ECMWF)
    r_ens = requests.get(
        "https://ensemble-api.open-meteo.com/v1/ensemble",
        params={
            "latitude": cfg["lat"],
            "longitude": cfg["lon"],
            "hourly": "temperature_2m",
            "models": "gfs_seamless,ecmwf_ifs025",
            "temperature_unit": "fahrenheit",
            "forecast_days": 3,
            "timezone": cfg["tz"],
        },
        timeout=20,
    )
    r_ens.raise_for_status()
    edf = pd.DataFrame(r_ens.json().get("hourly", {}))
    edf["date"] = edf["time"].str.slice(0, 10)
    member_cols = [c for c in edf.columns if c.startswith("temperature_2m")]
    ens_by_date = {}
    for dt, grp in edf.groupby("date"):
        maxes = grp[member_cols].max(axis=0).dropna().to_numpy(dtype=float)
        if len(maxes) > 0:
            ens_by_date[dt] = maxes

    return det_by_date, ens_by_date


def empirical_prob(members, strike_type, floor_s, cap_s):
    if members is None or len(members) == 0:
        return np.nan
    if strike_type == "greater" and pd.notna(floor_s):
        return float(np.mean(members > float(floor_s) + 0.5))
    if strike_type == "less" and pd.notna(cap_s):
        return float(np.mean(members < float(cap_s) - 0.5))
    if strike_type == "between" and pd.notna(floor_s) and pd.notna(cap_s):
        return float(np.mean((members > float(floor_s) - 0.5) & (members < float(cap_s) + 0.5)))
    return np.nan


def log_snapshot():
    os.makedirs("data", exist_ok=True)
    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, failed = [], []

    print(f"=== LIVE SNAPSHOT @ {ts_utc} ===")
    for series, cfg in CITIES.items():
        try:  # one city's outage must not cost us the other five
            det_by_date, ens_by_date = fetch_live_weather(cfg)
            markets = K.markets(series)
        except (K.KalshiError, requests.RequestException, ValueError) as e:
            print(f"  ERROR {series}: {e}")
            failed.append(series)
            continue
        count = 0

        for m in markets:
            ev = m.get("event_ticker", "")
            try:
                tdate = parse_event_date(ev)
            except Exception:
                continue

            ya = m.get("yes_ask_dollars")
            yb = m.get("yes_bid_dollars")
            if ya is None or yb is None:
                continue

            det = det_by_date.get(tdate, {})
            ens = ens_by_date.get(tdate)
            st = m.get("strike_type")
            fl = m.get("floor_strike")
            ca = m.get("cap_strike")

            p_ens = empirical_prob(ens, st, fl, ca)
            yes_ask = float(ya)
            yes_bid = float(yb)
            yes_mid = 0.5 * (yes_ask + yes_bid)

            rows.append({
                "snapshot_utc": ts_utc,
                "series": series,
                "event_ticker": ev,
                "ticker": m.get("ticker"),
                "target_date": tdate,
                "strike_type": st,
                "floor_strike": fl,
                "cap_strike": ca,
                "yes_bid": yes_bid,
                "yes_ask": yes_ask,
                "yes_mid": yes_mid,
                "volume": K.num(m.get("volume_fp")),
                "open_interest": K.num(m.get("open_interest_fp")),
                "gem_f": det.get("gem_seamless"),
                "icon_f": det.get("icon_seamless"),
                "gfs_f": det.get("gfs_seamless"),
                "ecmwf_f": det.get("ecmwf_ifs025"),
                "nbm_f": det.get("ncep_nbm_conus"),
                "ens_mean": float(np.mean(ens)) if ens is not None else np.nan,
                "ens_std": float(np.std(ens, ddof=1)) if ens is not None and len(ens) > 1 else np.nan,
                "ens_n": len(ens) if ens is not None else 0,
                "p_ens": round(p_ens, 4) if pd.notna(p_ens) else np.nan,
            })
            count += 1

        print(f"  {series}: logged {count} open contracts")
        time.sleep(0.15)

    new_df = pd.DataFrame(rows)
    if new_df.empty:
        print("No open contracts found.")
        return failed or ["all cities"]

    header = not os.path.exists(SNAPSHOT_CSV)
    new_df.to_csv(SNAPSHOT_CSV, mode="a", header=header, index=False)
    print(f"\nSaved {len(new_df)} rows to {SNAPSHOT_CSV}")
    print("\nTop 8 gaps between the raw, uncorrected ensemble and the market:")
    new_df["diff"] = (new_df["p_ens"] - new_df["yes_mid"]).abs()
    cols = ["ticker", "target_date", "yes_bid", "yes_ask", "p_ens", "ens_mean", "gem_f", "icon_f"]
    print(new_df.sort_values("diff", ascending=False)[cols].head(8).to_string(index=False))
    return failed


def settle_logged():
    if not os.path.exists(SNAPSHOT_CSV):
        print("No live_snapshots.csv found yet.")
        return []
    snaps = pd.read_csv(SNAPSHOT_CSV)
    events = sorted(snaps["event_ticker"].unique())
    existing = pd.read_csv(SETTLED_CSV) if os.path.exists(SETTLED_CSV) else pd.DataFrame()
    done_tickers = set(existing["ticker"]) if not existing.empty else set()

    new_rows, failed = [], []
    for series in sorted(snaps["series"].unique()):
        try:
            settled = K.markets(series, "settled")
        except K.KalshiError as e:
            print(f"  ERROR settling {series}: {e}")
            failed.append(series)
            continue
        for m in settled:
            if m.get("event_ticker") in events and m.get("ticker") not in done_tickers and m.get("result") in ("yes", "no"):
                new_rows.append({
                    "event_ticker": m.get("event_ticker"),
                    "ticker": m.get("ticker"),
                    "result": m.get("result"),
                    "actual_high": m.get("expiration_value"),
                })

    if not new_rows:
        print("No newly settled contracts to record.")
        return failed
    out = pd.concat([existing, pd.DataFrame(new_rows)], ignore_index=True)
    out.to_csv(SETTLED_CSV, index=False)
    print(f"Updated {SETTLED_CSV}: +{len(new_rows)} newly settled contracts (total {len(out)}).")
    return failed


if __name__ == "__main__":
    sys.exit(1 if (settle_logged() if "--settle" in sys.argv else log_snapshot()) else 0)
