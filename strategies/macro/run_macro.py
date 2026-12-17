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
                    "snapshot_utc": now_utc, "series": s, "event_ticker": m.get("event_ticker", ""),
                    "ticker": m.get("ticker", ""), "title": m.get("title", ""),
                    "yes_bid": yb, "yes_ask": ya, "yes_mid": mid, "spread": spread,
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

    series_rows = ""
    if not latest.empty:
        sgrp = latest.groupby("series", as_index=False).agg(
            n=("ticker", "count"), med_sp=("spread", "median"), vol=("volume_24h", "sum"), oi=("open_interest", "sum")
        )
        for r in sgrp.itertuples():
            sp = f"{r.med_sp*100:.1f}¢" if pd.notna(r.med_sp) else "—"
            series_rows += f"<tr><td><b style='color:#38bdf8'>{r.series}</b></td><td>{r.n}</td><td>{sp}</td><td>{r.vol:,.0f}</td><td>{r.oi:,.0f}</td></tr>\n"

    radar_rows = ""
    if not latest.empty:
        wide = latest[(latest["spread"] >= 0.03) & (latest["open_interest"] > 0)].sort_values(["spread", "open_interest"], ascending=False).head(15)
        for r in wide.itertuples():
            radar_rows += f"<tr><td>{r.series}</td><td>{r.title[:60]}</td><td>{r.yes_bid*100:.0f}¢ / {r.yes_ask*100:.0f}¢</td><td style='color:#f59e0b;font-weight:700'>{r.spread*100:.1f}¢</td><td>{r.open_interest:,.0f}</td></tr>\n"
    if not radar_rows:
        radar_rows = "<tr><td colspan='5' style='color:#64748b'>No wide-spread (&ge;3¢) contracts with active OI right now.</td></tr>"

    book_rows = ""
    if not latest.empty:
        for r in latest.sort_values(["open_interest", "volume_24h"], ascending=False).head(45).itertuples():
            bid_s = f"{r.yes_bid*100:.0f}¢" if pd.notna(r.yes_bid) else "—"
            ask_s = f"{r.yes_ask*100:.0f}¢" if pd.notna(r.yes_ask) else "—"
            sp_s = f"{r.spread*100:.1f}¢" if pd.notna(r.spread) else "—"
            book_rows += f"<tr><td>{r.series}</td><td>{r.ticker}</td><td>{r.title[:68]}</td><td>{bid_s} / {ask_s}</td><td>{sp_s}</td><td>{r.volume_24h:,.0f}</td><td>{r.open_interest:,.0f}</td></tr>\n"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MACRO & ECON — Control Room</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:radial-gradient(circle at 50% 0%, #0d2240 0%, #030712 65%); color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; padding:20px 28px 48px; }}
  .topbar {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:20px; border-bottom:1px solid rgba(56,189,248,0.2); padding-bottom:14px; }}
  a.back {{ color:#38bdf8; text-decoration:none; border:1px solid #38bdf8; padding:6px 12px; border-radius:6px; font-size:12px; font-weight:700; letter-spacing:.05em; }}
  a.back:hover {{ background:rgba(56,189,248,0.15); }}
  .title {{ font-size:20px; font-weight:800; letter-spacing:.14em; color:#38bdf8; }}
  .sub {{ font-size:12px; color:#94a3b8; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:20px; }}
  .kpi {{ background:rgba(15,23,42,0.82); border:1px solid rgba(56,189,248,0.28); border-radius:12px; padding:14px; }}
  .kpi .k {{ font-size:10px; text-transform:uppercase; letter-spacing:.08em; color:#94a3b8; }}
  .kpi .v {{ font-size:24px; font-weight:800; color:#38bdf8; margin-top:4px; }}
  .panels {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; margin-bottom:18px; }}
  .panel {{ background:rgba(10,18,36,0.86); border:1px solid rgba(56,189,248,0.28); border-radius:14px; padding:16px; cursor:pointer; transition:border-color .18s, box-shadow .18s; overflow:auto; max-height:380px; }}
  .panel:hover {{ border-color:#38bdf8; box-shadow:0 0 24px rgba(56,189,248,0.2); }}
  .panel.full {{ grid-column:1 / -1; max-height:460px; }}
  .phead {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }}
  .phead h3 {{ margin:0; font-size:13px; letter-spacing:.1em; text-transform:uppercase; color:#f8fafc; }}
  .phead span {{ font-size:10px; color:#38bdf8; border:1px solid rgba(56,189,248,0.4); padding:2px 7px; border-radius:999px; }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; }}
  th, td {{ padding:8px 10px; border-bottom:1px solid #1e293b; text-align:left; }}
  th {{ color:#94a3b8; font-size:10px; text-transform:uppercase; letter-spacing:.06em; position:sticky; top:0; background:#0b152b; }}
  tr:hover {{ background:rgba(56,189,248,0.08); }}
  #screenModal {{ display:none; position:fixed; inset:0; background:rgba(2,6,23,0.88); z-index:999; padding:32px; overflow:auto; backdrop-filter:blur(6px); }}
  .modal-box {{ max-width:1200px; margin:0 auto; background:#0a1224; border:1px solid #38bdf8; border-radius:16px; padding:22px; box-shadow:0 0 40px rgba(56,189,248,0.3); }}
  .modal-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; border-bottom:1px solid #1e293b; padding-bottom:10px; }}
  .close-btn {{ background:#1e293b; color:#f8fafc; border:1px solid #38bdf8; padding:6px 14px; border-radius:8px; cursor:pointer; font-weight:700; }}
  @media (max-width: 900px) {{ .panels {{ grid-template-columns:1fr; }} }}
</style></head><body>
<div class="topbar">
  <a class="back" href="../index.html">← BRAIN CONTROL CENTER</a>
  <div class="title">MACRO &amp; ECON // CONTROL ROOM</div>
  <div class="sub">UPDATED {now_utc}</div>
</div>
<div class="kpis">
  <div class="kpi"><div class="k">Open Contracts</div><div class="v">{len(latest)}</div></div>
  <div class="kpi"><div class="k">Snapshots Logged</div><div class="v">{runs}</div></div>
  <div class="kpi"><div class="k">Median Spread</div><div class="v">{med_spread*100:.1f}¢</div></div>
  <div class="kpi"><div class="k">Total Open Interest</div><div class="v">{total_oi:,.0f}</div></div>
</div>
<div class="panels">
  <div class="panel" onclick="openScreen(this)" data-title="Series Telemetry Breakdown">
    <div class="phead"><h3>Series Telemetry</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Series</th><th>Contracts</th><th>Med Spread</th><th>24h Vol</th><th>Open Int</th></tr></thead><tbody>{series_rows}</tbody></table>
  </div>
  <div class="panel" onclick="openScreen(this)" data-title="Wide-Spread Opportunity Radar (&ge;3¢ Spread)">
    <div class="phead"><h3>Wide-Spread Radar (&ge;3¢)</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Series</th><th>Contract</th><th>Bid / Ask</th><th>Spread</th><th>Open Int</th></tr></thead><tbody>{radar_rows}</tbody></table>
  </div>
  <div class="panel full" onclick="openScreen(this)" data-title="Live Macro Orderbook (Top 45 by Open Interest)">
    <div class="phead"><h3>Live Macro Orderbook</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Series</th><th>Ticker</th><th>Contract</th><th>Bid / Ask</th><th>Spread</th><th>24h Vol</th><th>Open Int</th></tr></thead><tbody>{book_rows}</tbody></table>
  </div>
</div>
<div id="screenModal" onclick="if(event.target===this) closeScreen()">
  <div class="modal-box">
    <div class="modal-head"><h2 id="modalTitle" style="margin:0;color:#38bdf8;font-size:16px;letter-spacing:.08em;text-transform:uppercase;"></h2><button class="close-btn" onclick="closeScreen()">ESC / CLOSE</button></div>
    <div id="modalBody"></div>
  </div>
</div>
<script>
function openScreen(el) {{
  document.getElementById("modalTitle").textContent = el.dataset.title || "Panel View";
  document.getElementById("modalBody").innerHTML = el.querySelector("table").outerHTML;
  document.getElementById("screenModal").style.display = "block";
}}
function closeScreen() {{ document.getElementById("screenModal").style.display = "none"; }}
document.addEventListener("keydown", e => {{ if (e.key === "Escape") closeScreen(); }});
</script>
</body></html>"""
    open("markets/macro.html", "w").write(html)
    print(f"Track 2 (Macro & Econ) upgraded with {len(snap)} contracts.")

if __name__ == "__main__":
    main()
