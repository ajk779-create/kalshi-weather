import os
import re
import pandas as pd

from brain import weather
from brain.fees import taker_fee as fee

# The corrected model is scored from the first day whose results were unknown when it was written.
# Earlier bets were made by the old model and stay in the file exactly as they were.
MODEL_START = "2026-12-23"
MIN_EDGE, MIN_PRICE, MAX_PRICE = 0.06, 0.05, 0.85
SNAP_CSV = "data/live_snapshots.csv"
SETTLED_CSV = "data/live_settled.csv"
TRADES_CSV = "data/live_paper_trades.csv"
DASH_HTML = "weather_brain.html"


def inject_dashboard(section_html):
    if not os.path.exists(DASH_HTML):
        return
    html = open(DASH_HTML).read()
    block = f"<!-- PAPER_PNL_START -->\n{section_html}\n<!-- PAPER_PNL_END -->"
    if "<!-- PAPER_PNL_START -->" in html:
        html = re.sub(r"<!-- PAPER_PNL_START -->.*?<!-- PAPER_PNL_END -->", block, html, flags=re.S)
    else:
        html = html.replace("</body>", f"{block}\n</body>")
    open(DASH_HTML, "w").write(html)

def old_trades():
    if not os.path.exists(TRADES_CSV) or os.path.getsize(TRADES_CSV) < 10:
        return pd.DataFrame()
    df = pd.read_csv(TRADES_CSV)
    df = df[df["target_date"] < MODEL_START].copy()
    df["model"] = "old"
    return df


def record(df):
    if df.empty:
        return "no settled bets yet"
    wins, pnl = int(df["won"].sum()), float(df["pnl"].sum())
    return f"{wins}W&ndash;{len(df) - wins}L, {'-' if pnl < 0 else '+'}${abs(pnl):.2f}"


def main():
    if not (os.path.exists(SNAP_CSV) and os.path.exists(SETTLED_CSV)):
        print("Waiting for live_snapshots.csv and live_settled.csv.")
        return

    snaps = pd.read_csv(SNAP_CSV)
    settled = pd.read_csv(SETTLED_CSV).drop_duplicates("ticker")
    snaps = weather.add_model(snaps, weather.past_errors(snaps, settled))

    snaps["ts_et"] = pd.to_datetime(snaps["snapshot_utc"], utc=True).dt.tz_convert("America/New_York")
    snaps["snap_date"] = snaps["ts_et"].dt.strftime("%Y-%m-%d")
    snaps["snap_hour"] = snaps["ts_et"].dt.hour

    # Fair entries only: day-before snapshot (prefer latest, e.g. 6 PM), else pre-10 AM morning snapshot
    pre_day = snaps[snaps["snap_date"] < snaps["target_date"]].sort_values("ts_et").groupby("ticker").tail(1)
    morning = snaps[(snaps["snap_date"] == snaps["target_date"]) & (snaps["snap_hour"] < 10)]
    morning = morning[~morning["ticker"].isin(pre_day["ticker"])].sort_values("ts_et").groupby("ticker").head(1)
    fair = pd.concat([pre_day, morning], ignore_index=True)

    m = fair.merge(settled[["ticker", "result", "actual_high"]], on="ticker", how="inner")
    if m.empty:
        print("No fair pre-day settled contracts yet.")
        inject_dashboard(
            '<div class="section"><h3 style="margin-top:0;">Paper-Trade Scorecard (Fair Pre-Day Picks)</h3>'
            '<p class="muted">No fair pre-day settled trades yet. Dec 9+ results appear after 10:35 AM EST settlement.</p></div>'
        )
        return

    m["win_yes"] = (m["result"] == "yes").astype(int)
    m = m[m["target_date"] >= MODEL_START].dropna(subset=["p_model"])

    brier = "no settled contracts yet"
    if len(m):
        brier = (f"model <b>{((m['p_model'] - m['win_yes']) ** 2).mean():.4f}</b> vs "
                 f"Kalshi <b>{((m['yes_mid'] - m['win_yes']) ** 2).mean():.4f}</b> on {len(m)} contracts")

    trades = []
    for r in m.itertuples():
        p = r.p_model
        if pd.isna(p):
            continue
        yes_ask = float(r.yes_ask)
        no_ask = round(1.0 - float(r.yes_bid), 4)
        yes_cost = yes_ask + fee(yes_ask)
        no_cost = no_ask + fee(no_ask)

        if MIN_PRICE <= yes_ask <= MAX_PRICE and (p - yes_cost) >= MIN_EDGE:
            won = int(r.win_yes)
            trades.append({
                "target_date": r.target_date, "entry_et": r.ts_et.strftime("%m-%d %H:%M"),
                "ticker": r.ticker, "side": "BUY YES", "price": yes_ask,
                "cost": round(yes_cost, 4), "p_model": round(p, 4),
                "edge": round(p - yes_cost, 4), "actual_high": r.actual_high,
                "won": won, "pnl": round((1.0 if won else 0.0) - yes_cost, 4),
            })
        elif MIN_PRICE <= no_ask <= MAX_PRICE and ((1.0 - p) - no_cost) >= MIN_EDGE:
            won = int(1 - r.win_yes)
            trades.append({
                "target_date": r.target_date, "entry_et": r.ts_et.strftime("%m-%d %H:%M"),
                "ticker": r.ticker, "side": "BUY NO", "price": no_ask,
                "cost": round(no_cost, 4), "p_model": round(1.0 - p, 4),
                "edge": round((1.0 - p) - no_cost, 4), "actual_high": r.actual_high,
                "won": won, "pnl": round((1.0 if won else 0.0) - no_cost, 4),
            })

    new = pd.DataFrame(trades)
    new["model"] = "corrected"
    old = old_trades()
    tdf = pd.concat([x for x in (old, new) if len(x)], ignore_index=True) if len(old) + len(new) else new
    tdf.to_csv(TRADES_CSV, index=False)

    if tdf.empty:
        summary = f"Fair settled contracts: {len(m)} | 0 trades met >=6% edge."
        print(summary)
        inject_dashboard(f'<div class="section"><h3 style="margin-top:0;">Paper-Trade Scorecard</h3><p class="muted">{summary}</p></div>')
        return

    wins = int(tdf["won"].sum())
    losses = len(tdf) - wins
    tot_pnl = float(tdf["pnl"].sum())
    avg_pnl = float(tdf["pnl"].mean())
    pnl_cls = "pos" if tot_pnl >= 0 else ""

    print(f"Corrected model: {record(new)} | Old model: {record(old)}".replace("&ndash;", "-"))
    print(f"Paper Trades: {wins}W-{losses}L ({wins/len(tdf):.1%}) | Net 1-Lot P&L: ${tot_pnl:+.2f} (${avg_pnl:+.4f}/contract)")

    rows_html = []
    for r in tdf.sort_values(["target_date", "ticker"], ascending=[False, True]).itertuples():
        badge = '<span class="badge buy-yes">WIN</span>' if r.won else '<span class="badge buy-no">LOSS</span>'
        rows_html.append(
            f"<tr><td>{r.target_date}</td><td>{r.entry_et}</td><td>{r.ticker}</td>"
            f"<td>{r.side}</td><td>{r.price:.2f}</td><td>{r.p_model:.1%}</td>"
            f"<td>{r.actual_high:.0f}&deg;F</td><td>{badge}</td>"
            f"<td class=\"{'pos' if r.pnl >= 0 else ''}\">${r.pnl:+.2f}</td></tr>"
        )

    section = f"""<div class="section clickable-screen" onclick="openScreen(this)" data-title="Paper-Trade Scorecard (Fair Pre-Day / Morning Picks &mdash; 1-Lot Net After Fees)">
  <h3 style="margin-top:0;">Paper-Trade Scorecard (Fair Pre-Day / Morning Picks &mdash; 1-Lot Net After Fees)</h3>
  <div class="meta" style="margin-bottom:12px;">
    Record: <b>{wins}W&ndash;{losses}L ({wins/len(tdf):.1%})</b> &bull;
    Net P&amp;L: <b class="{pnl_cls}">${tot_pnl:+.2f}</b> (${avg_pnl:+.4f}/contract) &bull;
    Old model, to Dec 22: <b>{record(old)}</b> &bull;
    Corrected model, from Dec 23: <b>{record(new)}</b> &bull;
    Error score since Dec 23 (lower is better): {brier}
  </div>
  <table>
    <thead><tr><th>Date</th><th>Entry (ET)</th><th>Ticker</th><th>Pick</th><th>Price</th><th>Model P</th><th>Actual</th><th>Result</th><th>Net P&amp;L</th></tr></thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>
</div>"""
    inject_dashboard(section)
    print(f"Updated {DASH_HTML} and saved {TRADES_CSV}")

if __name__ == "__main__":
    main()
