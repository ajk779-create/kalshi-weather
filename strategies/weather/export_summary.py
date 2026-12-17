import json
import os
import shutil
import pandas as pd

def main():
    os.makedirs("markets", exist_ok=True)
    snaps = pd.read_csv("data/live_snapshots.csv") if os.path.exists("data/live_snapshots.csv") else pd.DataFrame()
    settled = pd.read_csv("data/live_settled.csv") if os.path.exists("data/live_settled.csv") else pd.DataFrame()
    trades = pd.read_csv("data/live_paper_trades.csv") if os.path.exists("data/live_paper_trades.csv") else pd.DataFrame()

    days = int(snaps["target_date"].nunique()) if not snaps.empty and "target_date" in snaps.columns else 0
    settled_n = int(settled["ticker"].nunique()) if not settled.empty and "ticker" in settled.columns else 0
    wins = int(trades["won"].sum()) if not trades.empty and "won" in trades.columns else 0
    total_t = len(trades)
    pnl = float(trades["pnl"].sum()) if not trades.empty and "pnl" in trades.columns else 0.0
    last_utc = str(snaps["snapshot_utc"].max()) if not snaps.empty and "snapshot_utc" in snaps.columns else "N/A"

    summary = {
        "id": "weather",
        "name": "Weather Lab",
        "subtitle": "6-City Daily Highs • Shadow Research",
        "status": "SHADOW LAB",
        "status_color": "#f59e0b",
        "metrics": [
            {"label": "Days Logged", "value": str(days)},
            {"label": "Settled", "value": str(settled_n)},
            {"label": "Paper Record", "value": f"{wins}W-{total_t - wins}L"},
            {"label": "1-Lot Net P&L", "value": f"${pnl:+.2f}"},
        ],
        "last_updated": last_utc,
        "detail_url": "markets/weather.html",
    }
    with open("strategies/weather/summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    if os.path.exists("weather_brain.html"):
        html = open("weather_brain.html").read()
        back_bar = '<div style="position:fixed;top:12px;left:14px;z-index:9999;"><a href="../index.html" style="background:rgba(15,23,42,0.9);color:#38bdf8;border:1px solid #38bdf8;padding:6px 12px;border-radius:6px;text-decoration:none;font:600 12px/1 system-ui,sans-serif;letter-spacing:.05em;">← BRAIN CONTROL CENTER</a></div>'
        if "BRAIN CONTROL CENTER" not in html:
            html = html.replace("<body>", f"<body>\n{back_bar}", 1)
        open("markets/weather.html", "w").write(html)
    print("Track 1 (Weather Lab) exported.")

if __name__ == "__main__":
    main()
