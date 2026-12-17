import datetime as dt
import json
import os
import time
import numpy as np
import pandas as pd
import requests

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"
POLY_GAMMA = "https://gamma-api.polymarket.com/markets"
KALSHI_SERIES = ["KXFEDDECISION", "KXNBAGAME", "KXBTC"]
CSV_PATH = "strategies/cross_venue/data/cross_venue_snapshots.csv"

def fnum(v):
    try:
        return float(v) if v is not None and v != "" else np.nan
    except Exception:
        return np.nan

def main():
    os.makedirs("strategies/cross_venue/data", exist_ok=True)
    os.makedirs("markets", exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []

    # 1. Kalshi side
    for s in KALSHI_SERIES:
        try:
            r = requests.get(f"{KALSHI_BASE}/markets", params={"series_ticker": s, "status": "open", "limit": 100}, timeout=20)
            if r.status_code != 200:
                continue
            for m in r.json().get("markets", []):
                yb = fnum(m.get("yes_bid_dollars"))
                ya = fnum(m.get("yes_ask_dollars"))
                mid = 0.5 * (yb + ya) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan
                rows.append({
                    "snapshot_utc": now_utc, "venue": "Kalshi", "category": s,
                    "id": m.get("ticker", ""), "title": m.get("title", ""),
                    "yes_mid": mid,
                    "spread": (ya - yb) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan,
                    "volume_24h": fnum(m.get("volume_24h_fp") or m.get("volume_24h")) or 0.0,
                })
        except Exception as e:
            print(f"  [Cross-Venue Kalshi WARN] {s}: {e}")
        time.sleep(0.12)

    # 2. Polymarket side (top active markets)
    try:
        r = requests.get(POLY_GAMMA, params={"active": "true", "closed": "false", "limit": 100, "order": "volume24hr", "ascending": "false"}, timeout=20)
        if r.status_code == 200:
            for m in r.json():
                q = m.get("question", "")
                if any(k in q.lower() for k in ("fed", "fomc", "bitcoin", "btc", "nba", "vs.")):
                    prices = m.get("outcomePrices")
                    mid = np.nan
                    try:
                        arr = json.loads(prices) if isinstance(prices, str) else prices
                        if arr:
                            mid = float(arr[0])
                    except Exception:
                        pass
                    rows.append({
                        "snapshot_utc": now_utc, "venue": "Polymarket", "category": "POLY_OVERLAP",
                        "id": m.get("slug", "")[:40], "title": q,
                        "yes_mid": mid,
                        "spread": fnum(m.get("spread")),
                        "volume_24h": fnum(m.get("volume24hr")) or 0.0,
                    })
    except Exception as e:
        print(f"  [Cross-Venue Poly WARN] {e}")

    snap = pd.DataFrame(rows)
    if not snap.empty:
        if os.path.exists(CSV_PATH):
            old = pd.read_csv(CSV_PATH)
            full = pd.concat([old, snap], ignore_index=True).drop_duplicates(subset=["snapshot_utc", "venue", "id"])
        else:
            full = snap
        full.to_csv(CSV_PATH, index=False)
    else:
        full = pd.read_csv(CSV_PATH) if os.path.exists(CSV_PATH) else pd.DataFrame()

    latest = full[full["snapshot_utc"] == full["snapshot_utc"].max()].copy() if not full.empty else pd.DataFrame()
    k_n = int((latest["venue"] == "Kalshi").sum()) if not latest.empty else 0
    p_n = int((latest["venue"] == "Polymarket").sum()) if not latest.empty else 0
    runs = int(full["snapshot_utc"].nunique()) if not full.empty else 0

    summary = {
        "id": "cross_venue",
        "name": "Cross-Venue Oracle",
        "subtitle": "Kalshi vs. Polymarket • Fed / NBA / BTC",
        "status": "COLLECTING",
        "status_color": "#a855f7",
        "metrics": [
            {"label": "Kalshi Tracked", "value": str(k_n)},
            {"label": "Poly Tracked", "value": str(p_n)},
            {"label": "Snapshots", "value": str(runs)},
            {"label": "Venues", "value": "2 Live"},
        ],
        "last_updated": now_utc,
        "detail_url": "markets/cross_venue.html",
    }
    with open("strategies/cross_venue/summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    table_rows = ""
    if not latest.empty:
        show = latest.sort_values("volume_24h", ascending=False).head(45)
        for r in show.itertuples():
            mid_s = f"{r.yes_mid*100:.1f}¢" if pd.notna(r.yes_mid) else "—"
            sp_s = f"{r.spread*100:.1f}¢" if pd.notna(r.spread) else "—"
            badge = "#38bdf8" if r.venue == "Kalshi" else "#a855f7"
            table_rows += f"<tr><td><span style='color:{badge};font-weight:700'>{r.venue}</span></td><td>{r.category}</td><td>{r.title[:72]}</td><td>{mid_s}</td><td>{sp_s}</td><td>{r.volume_24h:,.0f}</td></tr>\n"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cross-Venue Oracle — Brain Control Center</title>
<style>
  body {{ margin:0; background:#050b14; color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; padding:24px; }}
  a.back {{ color:#38bdf8; text-decoration:none; border:1px solid #38bdf8; padding:6px 12px; border-radius:6px; font-size:12px; font-weight:600; }}
  h1 {{ margin:18px 0 4px; font-size:24px; color:#f8fafc; }}
  .sub {{ color:#94a3b8; font-size:13px; margin-bottom:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin-bottom:24px; }}
  .card {{ background:#0f172a; border:1px solid #1e293b; border-radius:10px; padding:14px; }}
  .card .k {{ color:#94a3b8; font-size:11px; text-transform:uppercase; letter-spacing:.06em; }}
  .card .v {{ color:#a855f7; font-size:22px; font-weight:700; margin-top:4px; }}
  table {{ width:100%; border-collapse:collapse; background:#0f172a; border-radius:10px; overflow:hidden; font-size:13px; }}
  th, td {{ padding:10px 12px; border-bottom:1px solid #1e293b; text-align:left; }}
  th {{ background:#111c33; color:#94a3b8; font-size:11px; text-transform:uppercase; }}
  tr:hover {{ background:#162238; }}
</style></head><body>
<a class="back" href="../index.html">← BRAIN CONTROL CENTER</a>
<h1>Track 3: Cross-Venue Oracle (Kalshi vs. Polymarket)</h1>
<div class="sub">Tracking overlapping Fed, NBA, and BTC markets • Last Updated: {now_utc}</div>
<div class="grid">
  <div class="card"><div class="k">Kalshi Contracts</div><div class="v">{k_n}</div></div>
  <div class="card"><div class="k">Polymarket Markets</div><div class="v">{p_n}</div></div>
  <div class="card"><div class="k">Snapshots Logged</div><div class="v">{runs}</div></div>
</div>
<table>
  <thead><tr><th>Venue</th><th>Group</th><th>Market</th><th>YES Mid</th><th>Spread</th><th>24h Vol</th></tr></thead>
  <tbody>{table_rows}</tbody>
</table></body></html>"""
    open("markets/cross_venue.html", "w").write(html)
    print(f"Track 3 (Cross-Venue) logged {len(snap)} rows.")

if __name__ == "__main__":
    main()
