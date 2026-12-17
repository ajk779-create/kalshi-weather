import datetime as dt
import json
import os
import time
import numpy as np
import pandas as pd
import requests

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"
SERIES = ["KXFEDDECISION", "KXJOBLESSCLAIMS", "KXCPI"]
CSV_PATH = "strategies/macro/data/macro_snapshots.csv"

def fnum(v):
    try:
        return float(v) if v is not None and v != "" else np.nan
    except Exception:
        return np.nan

def main():
    os.makedirs("strategies/macro/data", exist_ok=True)
    os.makedirs("markets", exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []

    for s in SERIES:
        try:
            r = requests.get(f"{KALSHI_BASE}/markets", params={"series_ticker": s, "status": "open", "limit": 200}, timeout=20)
            if r.status_code != 200:
                continue
            for m in r.json().get("markets", []):
                yb = fnum(m.get("yes_bid_dollars"))
                ya = fnum(m.get("yes_ask_dollars"))
                mid = 0.5 * (yb + ya) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan
                spread = (ya - yb) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan
                rows.append({
                    "snapshot_utc": now_utc,
                    "series": s,
                    "event_ticker": m.get("event_ticker", ""),
                    "ticker": m.get("ticker", ""),
                    "title": m.get("title", ""),
                    "yes_bid": yb,
                    "yes_ask": ya,
                    "yes_mid": mid,
                    "spread": spread,
                    "volume_24h": fnum(m.get("volume_24h_fp") or m.get("volume_24h")) or 0.0,
                    "open_interest": fnum(m.get("open_interest_fp") or m.get("open_interest")) or 0.0,
                    "close_time": m.get("close_time", ""),
                })
        except Exception as e:
            print(f"  [Macro WARN] {s}: {e}")
        time.sleep(0.15)

    snap = pd.DataFrame(rows)
    if not snap.empty:
        if os.path.exists(CSV_PATH):
            old = pd.read_csv(CSV_PATH)
            full = pd.concat([old, snap], ignore_index=True).drop_duplicates(subset=["snapshot_utc", "ticker"])
        else:
            full = snap
        full.to_csv(CSV_PATH, index=False)
    else:
        full = pd.read_csv(CSV_PATH) if os.path.exists(CSV_PATH) else pd.DataFrame()

    latest = full[full["snapshot_utc"] == full["snapshot_utc"].max()].copy() if not full.empty else pd.DataFrame()
    med_spread = float(latest["spread"].median()) if not latest.empty and latest["spread"].notna().any() else 0.0
    total_oi = float(latest["open_interest"].sum()) if not latest.empty else 0.0
    runs = int(full["snapshot_utc"].nunique()) if not full.empty else 0

    summary = {
        "id": "macro",
        "name": "Macro & Econ",
        "subtitle": "Fed • Jobless Claims • CPI",
        "status": "COLLECTING",
        "status_color": "#38bdf8",
        "metrics": [
            {"label": "Open Contracts", "value": str(len(latest))},
            {"label": "Snapshots", "value": str(runs)},
            {"label": "Median Spread", "value": f"{med_spread*100:.1f}¢"},
            {"label": "Open Interest", "value": f"{total_oi:,.0f}"},
        ],
        "last_updated": now_utc,
        "detail_url": "markets/macro.html",
    }
    with open("strategies/macro/summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    # Build markets/macro.html
    top_rows = ""
    if not latest.empty:
        show = latest.sort_values(["open_interest", "volume_24h"], ascending=False).head(40)
        for r in show.itertuples():
            bid_s = f"{r.yes_bid*100:.0f}¢" if pd.notna(r.yes_bid) else "—"
            ask_s = f"{r.yes_ask*100:.0f}¢" if pd.notna(r.yes_ask) else "—"
            sp_s = f"{r.spread*100:.1f}¢" if pd.notna(r.spread) else "—"
            top_rows += f"<tr><td>{r.series}</td><td>{r.ticker}</td><td>{r.title[:70]}</td><td>{bid_s} / {ask_s}</td><td>{sp_s}</td><td>{r.volume_24h:,.0f}</td><td>{r.open_interest:,.0f}</td></tr>\n"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Macro & Econ — Brain Control Center</title>
<style>
  body {{ margin:0; background:#050b14; color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; padding:24px; }}
  a.back {{ color:#38bdf8; text-decoration:none; border:1px solid #38bdf8; padding:6px 12px; border-radius:6px; font-size:12px; font-weight:600; }}
  h1 {{ margin:18px 0 4px; font-size:24px; color:#f8fafc; }}
  .sub {{ color:#94a3b8; font-size:13px; margin-bottom:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin-bottom:24px; }}
  .card {{ background:#0f172a; border:1px solid #1e293b; border-radius:10px; padding:14px; }}
  .card .k {{ color:#94a3b8; font-size:11px; text-transform:uppercase; letter-spacing:.06em; }}
  .card .v {{ color:#38bdf8; font-size:22px; font-weight:700; margin-top:4px; }}
  table {{ width:100%; border-collapse:collapse; background:#0f172a; border-radius:10px; overflow:hidden; font-size:13px; }}
  th, td {{ padding:10px 12px; border-bottom:1px solid #1e293b; text-align:left; }}
  th {{ background:#111c33; color:#94a3b8; font-size:11px; text-transform:uppercase; }}
  tr:hover {{ background:#162238; }}
</style></head><body>
<a class="back" href="../index.html">← BRAIN CONTROL CENTER</a>
<h1>Track 2: Macro &amp; Econ Tracker</h1>
<div class="sub">Series: KXFEDDECISION, KXJOBLESSCLAIMS, KXCPI • Last Updated: {now_utc}</div>
<div class="grid">
  <div class="card"><div class="k">Open Contracts</div><div class="v">{len(latest)}</div></div>
  <div class="card"><div class="k">Snapshots Logged</div><div class="v">{runs}</div></div>
  <div class="card"><div class="k">Median Spread</div><div class="v">{med_spread*100:.1f}¢</div></div>
  <div class="card"><div class="k">Total Open Interest</div><div class="v">{total_oi:,.0f}</div></div>
</div>
<table>
  <thead><tr><th>Series</th><th>Ticker</th><th>Contract</th><th>Bid / Ask</th><th>Spread</th><th>24h Vol</th><th>Open Int</th></tr></thead>
  <tbody>{top_rows}</tbody>
</table></body></html>"""
    open("markets/macro.html", "w").write(html)
    print(f"Track 2 (Macro & Econ) logged {len(snap)} contracts.")

if __name__ == "__main__":
    main()
