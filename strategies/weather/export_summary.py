"""Weather Lab summary. The model loses to the market, and the page says so."""
import json
import os

import pandas as pd

BACK = ('<div style="position:fixed;top:12px;left:14px;z-index:9999;"><a href="../index.html" style="background:rgba(15,23,42,0.9);'
        'color:#38bdf8;border:1px solid #38bdf8;padding:6px 12px;border-radius:6px;text-decoration:none;font:600 12px/1 system-ui,'
        'sans-serif;letter-spacing:.05em;">← BRAIN CONTROL CENTER</a></div>')


def read(path):
    return pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()


def main():
    os.makedirs("markets", exist_ok=True)
    snaps, trades = read("data/live_snapshots.csv"), read("data/live_paper_trades.csv")
    wins, n = (int(trades.won.sum()), len(trades)) if len(trades) else (0, 0)
    pnl = float(trades.pnl.sum()) if n else 0.0
    with open("strategies/weather/summary.json", "w") as f:
        json.dump({
            "id": "weather", "name": "Weather Lab", "subtitle": "6-city daily highs, logging only",
            "status": "NO EDGE", "status_color": "#f59e0b",
            "metrics": [
                {"label": "Days Logged", "value": str(snaps.target_date.nunique() if len(snaps) else 0)},
                {"label": "Paper Record", "value": f"{wins}W-{n - wins}L"},
                {"label": "1-Lot Net P&L", "value": f"{'-' if pnl < 0 else '+'}${abs(pnl):.2f}"},
                {"label": "Verdict", "value": "Market wins"},
            ],
            "last_updated": str(snaps.snapshot_utc.max()) if len(snaps) else "N/A",
            "detail_url": "markets/weather.html"}, f, indent=2)
    if os.path.exists("weather_brain.html"):
        html = open("weather_brain.html").read()
        if "BRAIN CONTROL CENTER" not in html:
            html = html.replace("<body>", f"<body>\n{BACK}", 1)
        with open("markets/weather.html", "w") as f:
            f.write(html)
    print("Weather Lab exported.")


if __name__ == "__main__":
    main()
