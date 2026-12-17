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

def classify_topic(title: str, cat: str) -> str:
    t = f"{title} {cat}".lower()
    if any(k in t for k in ("fed", "fomc", "rate")):
        return "Fed / Rates"
    if any(k in t for k in ("btc", "bitcoin")):
        return "Bitcoin / Crypto"
    return "NBA / Sports"

def main():
    os.makedirs("strategies/cross_venue/data", exist_ok=True)
    os.makedirs("markets", exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []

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
    if not latest.empty:
        latest["topic"] = [classify_topic(r.title, r.category) for r in latest.itertuples()]

    k_n = int((latest["venue"] == "Kalshi").sum()) if not latest.empty else 0
    p_n = int((latest["venue"] == "Polymarket").sum()) if not latest.empty else 0
    runs = int(full["snapshot_utc"].nunique()) if not full.empty else 0
    k_sp = float(latest.loc[latest["venue"] == "Kalshi", "spread"].median()) if k_n else 0.0
    p_sp = float(latest.loc[latest["venue"] == "Polymarket", "spread"].median()) if p_n else 0.0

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
            {"label": "Med Spread K/P", "value": f"{k_sp*100:.1f}¢ / {p_sp*100:.1f}¢"},
        ],
        "last_updated": now_utc,
        "detail_url": "markets/cross_venue.html",
    }
    with open("strategies/cross_venue/summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    venue_rows = ""
    if not latest.empty:
        vgrp = latest.groupby("venue", as_index=False).agg(n=("id", "count"), med_sp=("spread", "median"), vol=("volume_24h", "sum"))
        for r in vgrp.itertuples():
            col = "#38bdf8" if r.venue == "Kalshi" else "#a855f7"
            sp = f"{r.med_sp*100:.1f}¢" if pd.notna(r.med_sp) else "—"
            venue_rows += f"<tr><td><b style='color:{col}'>{r.venue}</b></td><td>{r.n}</td><td>{sp}</td><td>{r.vol:,.0f}</td></tr>\n"

    topic_rows = ""
    if not latest.empty:
        for topic, grp in latest.groupby("topic"):
            kn = int((grp["venue"] == "Kalshi").sum())
            pn = int((grp["venue"] == "Polymarket").sum())
            kv = float(grp.loc[grp["venue"] == "Kalshi", "volume_24h"].sum())
            pv = float(grp.loc[grp["venue"] == "Polymarket", "volume_24h"].sum())
            topic_rows += f"<tr><td><b>{topic}</b></td><td>{kn}</td><td>{pn}</td><td>{kv:,.0f}</td><td>{pv:,.0f}</td></tr>\n"

    tape_rows = ""
    if not latest.empty:
        for r in latest.sort_values("volume_24h", ascending=False).head(50).itertuples():
            mid_s = f"{r.yes_mid*100:.1f}¢" if pd.notna(r.yes_mid) else "—"
            sp_s = f"{r.spread*100:.1f}¢" if pd.notna(r.spread) else "—"
            badge = "#38bdf8" if r.venue == "Kalshi" else "#a855f7"
            tape_rows += f"<tr><td><span style='color:{badge};font-weight:700'>{r.venue}</span></td><td>{r.topic}</td><td>{r.title[:70]}</td><td>{mid_s}</td><td>{sp_s}</td><td>{r.volume_24h:,.0f}</td></tr>\n"

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CROSS-VENUE ORACLE — Control Room</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:radial-gradient(circle at 50% 0%, #24103a 0%, #030712 65%); color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; padding:20px 28px 48px; }}
  .topbar {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:20px; border-bottom:1px solid rgba(168,85,247,0.28); padding-bottom:14px; }}
  a.back {{ color:#a855f7; text-decoration:none; border:1px solid #a855f7; padding:6px 12px; border-radius:6px; font-size:12px; font-weight:700; letter-spacing:.05em; }}
  a.back:hover {{ background:rgba(168,85,247,0.15); }}
  .title {{ font-size:20px; font-weight:800; letter-spacing:.14em; color:#c084fc; }}
  .sub {{ font-size:12px; color:#94a3b8; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:20px; }}
  .kpi {{ background:rgba(15,23,42,0.82); border:1px solid rgba(168,85,247,0.32); border-radius:12px; padding:14px; }}
  .kpi .k {{ font-size:10px; text-transform:uppercase; letter-spacing:.08em; color:#94a3b8; }}
  .kpi .v {{ font-size:24px; font-weight:800; color:#c084fc; margin-top:4px; }}
  .panels {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; margin-bottom:18px; }}
  .panel {{ background:rgba(10,18,36,0.86); border:1px solid rgba(168,85,247,0.3); border-radius:14px; padding:16px; cursor:pointer; transition:border-color .18s, box-shadow .18s; overflow:auto; max-height:380px; }}
  .panel:hover {{ border-color:#c084fc; box-shadow:0 0 24px rgba(168,85,247,0.24); }}
  .panel.full {{ grid-column:1 / -1; max-height:460px; }}
  .phead {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }}
  .phead h3 {{ margin:0; font-size:13px; letter-spacing:.1em; text-transform:uppercase; color:#f8fafc; }}
  .phead span {{ font-size:10px; color:#c084fc; border:1px solid rgba(168,85,247,0.45); padding:2px 7px; border-radius:999px; }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; }}
  th, td {{ padding:8px 10px; border-bottom:1px solid #1e293b; text-align:left; }}
  th {{ color:#94a3b8; font-size:10px; text-transform:uppercase; letter-spacing:.06em; position:sticky; top:0; background:#0b152b; }}
  tr:hover {{ background:rgba(168,85,247,0.08); }}
  #screenModal {{ display:none; position:fixed; inset:0; background:rgba(2,6,23,0.88); z-index:999; padding:32px; overflow:auto; backdrop-filter:blur(6px); }}
  .modal-box {{ max-width:1200px; margin:0 auto; background:#0a1224; border:1px solid #a855f7; border-radius:16px; padding:22px; box-shadow:0 0 40px rgba(168,85,247,0.3); }}
  .modal-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; border-bottom:1px solid #1e293b; padding-bottom:10px; }}
  .close-btn {{ background:#1e293b; color:#f8fafc; border:1px solid #a855f7; padding:6px 14px; border-radius:8px; cursor:pointer; font-weight:700; }}
  @media (max-width: 900px) {{ .panels {{ grid-template-columns:1fr; }} }}
</style></head><body>
<div class="topbar">
  <a class="back" href="../index.html">← BRAIN CONTROL CENTER</a>
  <div class="title">CROSS-VENUE ORACLE // CONTROL ROOM</div>
  <div class="sub">UPDATED {now_utc}</div>
</div>
<div class="kpis">
  <div class="kpi"><div class="k">Kalshi Tracked</div><div class="v">{k_n}</div></div>
  <div class="kpi"><div class="k">Polymarket Tracked</div><div class="v">{p_n}</div></div>
  <div class="kpi"><div class="k">Snapshots Logged</div><div class="v">{runs}</div></div>
  <div class="kpi"><div class="k">Median Spread (K / P)</div><div class="v">{k_sp*100:.1f}¢ / {p_sp*100:.1f}¢</div></div>
</div>
<div class="panels">
  <div class="panel" onclick="openScreen(this)" data-title="Venue Comparison Telemetry">
    <div class="phead"><h3>Venue Telemetry</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Venue</th><th>Markets</th><th>Med Spread</th><th>24h Vol</th></tr></thead><tbody>{venue_rows}</tbody></table>
  </div>
  <div class="panel" onclick="openScreen(this)" data-title="Topic Overlap Matrix (Kalshi vs. Polymarket)">
    <div class="phead"><h3>Topic Overlap Matrix</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Topic</th><th>Kalshi #</th><th>Poly #</th><th>Kalshi 24h Vol</th><th>Poly 24h Vol</th></tr></thead><tbody>{topic_rows}</tbody></table>
  </div>
  <div class="panel full" onclick="openScreen(this)" data-title="Live Cross-Venue Tape (Top 50 by 24h Volume)">
    <div class="phead"><h3>Live Cross-Venue Tape</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Venue</th><th>Topic</th><th>Market</th><th>YES Mid</th><th>Spread</th><th>24h Vol</th></tr></thead><tbody>{tape_rows}</tbody></table>
  </div>
</div>
<div id="screenModal" onclick="if(event.target===this) closeScreen()">
  <div class="modal-box">
    <div class="modal-head"><h2 id="modalTitle" style="margin:0;color:#c084fc;font-size:16px;letter-spacing:.08em;text-transform:uppercase;"></h2><button class="close-btn" onclick="closeScreen()">ESC / CLOSE</button></div>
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
    open("markets/cross_venue.html", "w").write(html)
    print(f"Track 3 (Cross-Venue) upgraded with {len(snap)} rows.")

if __name__ == "__main__":
    main()
