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
TRADES_PATH = "strategies/macro/data/macro_paper_trades.csv"

MIN_SPREAD = 0.04
MIN_OI = 500.0
MIN_MID, MAX_MID = 0.12, 0.88


def fnum(v):
    try:
        return float(v) if v is not None and v != "" else np.nan
    except Exception:
        return np.nan


def settle_open_trades(trades: pd.DataFrame, latest_map: dict) -> pd.DataFrame:
    if trades.empty:
        return trades
    for idx, r in trades.iterrows():
        tkr = r["ticker"]
        if r["status"] == "OPEN":
            if tkr in latest_map and pd.notna(latest_map[tkr]):
                mid = latest_map[tkr]
                cur_val = mid if r["side"] == "YES" else (1.0 - mid)
                trades.at[idx, "current_mid"] = round(cur_val, 4)
                trades.at[idx, "mtm_pnl"] = round(cur_val - float(r["entry_price"]), 4)
            try:
                res = requests.get(f"{KALSHI_BASE}/markets/{tkr}", timeout=10)
                if res.status_code == 200:
                    m = res.json().get("market", {})
                    result = m.get("result")
                    if result in ("yes", "no"):
                        won = int((result == "yes" and r["side"] == "YES") or (result == "no" and r["side"] == "NO"))
                        trades.at[idx, "status"] = "SETTLED"
                        trades.at[idx, "won"] = won
                        trades.at[idx, "pnl"] = round(won - float(r["entry_price"]), 4)
                        trades.at[idx, "mtm_pnl"] = trades.at[idx, "pnl"]
                time.sleep(0.08)
            except Exception:
                pass
    return trades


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
    latest_map = dict(zip(latest["ticker"], latest["yes_mid"])) if not latest.empty else {}

    cols = ["opened_utc", "series", "ticker", "title", "side", "entry_price", "spread_at_entry", "current_mid", "mtm_pnl", "status", "won", "pnl"]
    trades = pd.read_csv(TRADES_PATH) if os.path.exists(TRADES_PATH) else pd.DataFrame(columns=cols)
    trades = settle_open_trades(trades, latest_map)

    existing_tickers = set(trades["ticker"].astype(str)) if not trades.empty else set()
    new_trades = []
    if not latest.empty:
        claims_cands = latest[
            (latest["series"] == "KXJOBLESSCLAIMS")
            & (latest["spread"] >= 0.02)
            & (latest["open_interest"] >= 100.0)
            & (latest["yes_mid"] >= MIN_MID)
            & (latest["yes_mid"] <= MAX_MID)
        ].sort_values(["spread", "open_interest"], ascending=False).head(4)
        other_cands = latest[
            (latest["series"] != "KXJOBLESSCLAIMS")
            & (latest["spread"] >= MIN_SPREAD)
            & (latest["open_interest"] >= MIN_OI)
            & (latest["yes_mid"] >= MIN_MID)
            & (latest["yes_mid"] <= MAX_MID)
        ].sort_values(["spread", "open_interest"], ascending=False).head(10)
        cands = pd.concat([claims_cands, other_cands], ignore_index=True)
        for r in cands.itertuples():
            if r.ticker in existing_tickers:
                continue
            if r.yes_mid <= 0.50:
                side = "YES"
                entry = round(min(r.yes_bid + 0.01, r.yes_mid), 4)
                cur_val = r.yes_mid
            else:
                side = "NO"
                entry = round(min((1.0 - r.yes_ask) + 0.01, 1.0 - r.yes_mid), 4)
                cur_val = 1.0 - r.yes_mid
            new_trades.append({
                "opened_utc": now_utc, "series": r.series, "ticker": r.ticker, "title": r.title[:65],
                "side": side, "entry_price": entry, "spread_at_entry": round(r.spread, 4),
                "current_mid": round(cur_val, 4), "mtm_pnl": round(cur_val - entry, 4),
                "status": "OPEN", "won": np.nan, "pnl": np.nan,
            })
            existing_tickers.add(r.ticker)

    if new_trades:
        trades = pd.concat([trades, pd.DataFrame(new_trades)], ignore_index=True)
    trades.to_csv(TRADES_PATH, index=False)

    med_spread = float(latest["spread"].median()) if not latest.empty and latest["spread"].notna().any() else 0.0
    runs = int(full["snapshot_utc"].nunique()) if not full.empty else 0
    open_n = int((trades["status"] == "OPEN").sum()) if not trades.empty else 0
    settled_df = trades[trades["status"] == "SETTLED"] if not trades.empty else pd.DataFrame()
    wins = int(settled_df["won"].sum()) if not settled_df.empty else 0
    settled_n = len(settled_df)
    mtm_total = float(trades["mtm_pnl"].fillna(0).sum()) if not trades.empty else 0.0
    realized = float(settled_df["pnl"].fillna(0).sum()) if not settled_df.empty else 0.0

    summary = {
        "id": "macro",
        "name": "Macro & Econ",
        "subtitle": "Fed • Jobless Claims • CPI • Maker Engine",
        "status": "PAPER LIVE",
        "status_color": "#38bdf8",
        "metrics": [
            {"label": "Open / Settled", "value": f"{open_n} / {settled_n}"},
            {"label": "Record", "value": f"{wins}W-{settled_n - wins}L"},
            {"label": "MTM / Realized", "value": f"${mtm_total:+.2f} / ${realized:+.2f}"},
            {"label": "Snapshots", "value": str(runs)},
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

    trade_rows = ""
    if not trades.empty:
        for r in trades.sort_values("opened_utc", ascending=False).head(30).itertuples():
            pcol = "#22c55e" if (pd.notna(r.mtm_pnl) and r.mtm_pnl >= 0) else "#ef4444"
            st_col = "#38bdf8" if r.status == "OPEN" else "#22c55e"
            trade_rows += (
                f"<tr><td>{r.series}</td><td>{r.title[:52]}</td><td><b>{r.side}</b></td>"
                f"<td>{r.entry_price*100:.1f}¢</td><td>{r.current_mid*100:.1f}¢</td>"
                f"<td style='color:{pcol};font-weight:700'>${r.mtm_pnl:+.3f}</td>"
                f"<td style='color:{st_col};font-weight:700'>{r.status}</td></tr>\n"
            )
    else:
        trade_rows = "<tr><td colspan='7' style='color:#64748b'>No maker signals triggered yet (requires spread &ge;4¢ &amp; OI &ge;500).</td></tr>"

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
  .kpi .v {{ font-size:22px; font-weight:800; color:#38bdf8; margin-top:4px; }}
  .panels {{ display:grid; grid-template-columns:1fr 1.4fr; gap:18px; margin-bottom:18px; }}
  .panel {{ background:rgba(10,18,36,0.86); border:1px solid rgba(56,189,248,0.28); border-radius:14px; padding:16px; cursor:pointer; transition:border-color .18s, box-shadow .18s; overflow:auto; max-height:390px; }}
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
  <div class="kpi"><div class="k">Open / Settled Trades</div><div class="v">{open_n} / {settled_n}</div></div>
  <div class="kpi"><div class="k">Paper Record</div><div class="v">{wins}W-{settled_n - wins}L</div></div>
  <div class="kpi"><div class="k">MTM / Realized P&amp;L</div><div class="v">${mtm_total:+.2f} / ${realized:+.2f}</div></div>
  <div class="kpi"><div class="k">Median Spread</div><div class="v">{med_spread*100:.1f}¢</div></div>
</div>
<div class="panels">
  <div class="panel" onclick="openScreen(this)" data-title="Series Telemetry Breakdown">
    <div class="phead"><h3>Series Telemetry</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Series</th><th>Contracts</th><th>Med Spread</th><th>24h Vol</th><th>Open Int</th></tr></thead><tbody>{series_rows}</tbody></table>
  </div>
  <div class="panel" onclick="openScreen(this)" data-title="Macro Maker Paper-Trade Ledger (1-Lot, Spread &ge;4¢)">
    <div class="phead"><h3>Maker Paper-Trade Ledger</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Series</th><th>Contract</th><th>Side</th><th>Entry</th><th>Mid</th><th>MTM P&amp;L</th><th>Status</th></tr></thead><tbody>{trade_rows}</tbody></table>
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
    print(f"Track 2 (Macro): {len(snap)} contracts | {len(new_trades)} new trades | Total trades: {len(trades)}")


if __name__ == "__main__":
    main()
