import sys
import os
import webbrowser
import numpy as np
import pandas as pd
from scipy.stats import norm

SNAPSHOT_CSV = "data/live_snapshots.csv"
SETTLED_CSV = "data/live_settled.csv"
ACTUALS_CSV = "data/actual_highs.csv"
HIRES_CSV = "data/hires_forecasts.csv"
BACKTEST_CSV = "data/backtest_dataset.csv"
OUT_HTML = "weather_brain.html"

CITY_NAMES = {
    "KXHIGHNY": "New York (Central Park)",
    "KXHIGHCHI": "Chicago (Midway)",
    "KXHIGHMIA": "Miami (MIA)",
    "KXHIGHAUS": "Austin (AUS)",
    "KXHIGHLAX": "Los Angeles (LAX)",
    "KXHIGHDEN": "Denver (DEN)",
}


def fee(price):
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100


def fit_historical_bias():
    """Fit GEM+ICON bias and global sigma strictly on pre-Nov 17 history."""
    try:
        bt = pd.read_csv(BACKTEST_CSV)
        bt = bt[bt.target_date < "2026-11-17"].drop_duplicates("event_ticker")
        act = pd.read_csv(ACTUALS_CSV)
        hi = pd.read_csv(HIRES_CSV)
        m = bt.merge(act, on="event_ticker").merge(hi, on=["series", "target_date"])
        m["sig"] = 0.5 * (m["gem_seamless_d1"] + m["icon_seamless_d1"])
        m["err"] = m["actual"] - m["sig"]
        bias = m.groupby("series")["err"].mean().to_dict()
        sigma = float((m["err"] - m["series"].map(bias)).std())
        return bias, sigma
    except Exception:
        return {}, 2.3


def contract_prob(mu, sigma, st, fl, ca):
    if pd.isna(mu):
        return np.nan
    if st == "greater" and pd.notna(fl):
        p = 1.0 - norm.cdf(float(fl) + 0.5, loc=mu, scale=sigma)
    elif st == "less" and pd.notna(ca):
        p = norm.cdf(float(ca) - 0.5, loc=mu, scale=sigma)
    elif st == "between" and pd.notna(fl) and pd.notna(ca):
        p = norm.cdf(float(ca) + 0.5, loc=mu, scale=sigma) - norm.cdf(float(fl) - 0.5, loc=mu, scale=sigma)
    else:
        return np.nan
    return float(np.clip(p, 0.01, 0.99))


def strike_label(row):
    st, fl, ca = row["strike_type"], row["floor_strike"], row["cap_strike"]
    if st == "greater":
        return f"&ge; {int(fl) + 1}&deg;F"
    if st == "less":
        return f"&le; {int(ca) - 1}&deg;F"
    if st == "between":
        return f"{int(fl)}&ndash;{int(ca)}&deg;F"
    return row["ticker"]


def main():
    if not os.path.exists(SNAPSHOT_CSV):
        print("Run live_logger.py first.")
        return

    snaps = pd.read_csv(SNAPSHOT_CSV)
    bias_map, sigma = fit_historical_bias()

    # Latest snapshot timestamp
    latest_ts = snaps["snapshot_utc"].max()
    latest = snaps[snaps["snapshot_utc"] == latest_ts].copy()

    # Compute bias-corrected GEM+ICON model probability and net edges
    latest["gi_raw"] = 0.5 * (latest["gem_f"] + latest["icon_f"])
    latest["bias"] = latest["series"].map(bias_map).fillna(0.0)
    latest["gi_adj"] = latest["gi_raw"] + latest["bias"]
    latest["p_model"] = latest.apply(
        lambda r: contract_prob(r["gi_adj"], sigma, r["strike_type"], r["floor_strike"], r["cap_strike"]),
        axis=1,
    )

    latest["yes_cost"] = latest["yes_ask"] + latest["yes_ask"].apply(fee)
    latest["no_ask"] = (1.0 - latest["yes_bid"]).clip(0.01, 0.99)
    latest["no_cost"] = latest["no_ask"] + latest["no_ask"].apply(fee)
    latest["yes_edge"] = latest["p_model"] - latest["yes_cost"]
    latest["no_edge"] = (1.0 - latest["p_model"]) - latest["no_cost"]

    def best_signal(r):
        if r["yes_edge"] >= r["no_edge"] and r["yes_edge"] >= 0.06 and 0.05 <= r["yes_ask"] <= 0.85:
            return "BUY YES", r["yes_edge"], r["yes_ask"]
        if r["no_edge"] > r["yes_edge"] and r["no_edge"] >= 0.06 and 0.05 <= r["no_ask"] <= 0.85:
            return "BUY NO", r["no_edge"], r["no_ask"]
        return "PASS", max(r["yes_edge"], r["no_edge"]), r["yes_mid"]

    sig_info = latest.apply(best_signal, axis=1)
    latest["action"] = [x[0] for x in sig_info]
    latest["best_edge"] = [x[1] for x in sig_info]

    # Split Today vs Tomorrow (tradeable)
    dates = sorted(latest["target_date"].unique())
    tomorrow_date = dates[-1] if len(dates) > 1 else dates[0]
    tmrw = latest[latest["target_date"] == tomorrow_date].copy()

    # Settled accuracy tracker
    settled_html = "<p class='muted'>No logged snapshots have settled yet. Run <code>python3 live_logger.py --settle</code> tomorrow after markets resolve.</p>"
    brier_mod_str, brier_mkt_str, settled_n_str = "—", "—", "0"
    if os.path.exists(SETTLED_CSV):
        stl = pd.read_csv(SETTLED_CSV)
        if not stl.empty:
            # Score earliest snapshot per ticker
            first_snaps = snaps.sort_values("snapshot_utc").drop_duplicates("ticker")
            m = first_snaps.merge(stl, on=["event_ticker", "ticker"], how="inner")
            if not m.empty:
                m["win"] = (m["result"].str.lower() == "yes").astype(int)
                m["gi_adj"] = 0.5 * (m["gem_f"] + m["icon_f"]) + m["series"].map(bias_map).fillna(0.0)
                m["p_model"] = m.apply(
                    lambda r: contract_prob(r["gi_adj"], sigma, r["strike_type"], r["floor_strike"], r["cap_strike"]),
                    axis=1,
                )
                b_mod = ((m["p_model"] - m["win"]) ** 2).mean()
                b_mkt = ((m["yes_mid"] - m["win"]) ** 2).mean()
                brier_mod_str = f"{b_mod:.4f}"
                brier_mkt_str = f"{b_mkt:.4f}"
                settled_n_str = str(len(m))
                settled_html = f"<p>Scored <b>{len(m)}</b> live-logged contracts. Model Brier: <b>{b_mod:.4f}</b> vs Kalshi Brier: <b>{b_mkt:.4f}</b>.</p>"

    # Build city cards for Tomorrow's board
    cards_html = []
    for series in sorted(tmrw["series"].unique()):
        sub = tmrw[tmrw["series"] == series].copy()
        city_label = CITY_NAMES.get(series, series)
        r0 = sub.iloc[0]
        rows_html = []
        for _, r in sub.iterrows():
            badge_cls = "buy-yes" if r["action"] == "BUY YES" else ("buy-no" if r["action"] == "BUY NO" else "pass")
            edge_str = f"{r['best_edge']:+.1%}" if pd.notna(r["best_edge"]) else "—"
            rows_html.append(f"""
            <tr>
              <td><b>{strike_label(r)}</b></td>
              <td>{r['yes_bid']:.2f} / {r['yes_ask']:.2f}</td>
              <td>{r['p_model']:.1%}</td>
              <td>{r['p_ens']:.1%}</td>
              <td class="{ 'pos' if r['best_edge'] >= 0.06 else 'muted' }">{edge_str}</td>
              <td><span class="badge {badge_cls}">{r['action']}</span></td>
            </tr>""")

        cards_html.append(f"""
        <div class="card">
          <div class="card-head">
            <div>
              <h3>{city_label}</h3>
              <span class="sub">{series} &bull; Target: {tomorrow_date}</span>
            </div>
            <div class="temp-pill">
              <div class="temp-main">{r0['gi_adj']:.1f}&deg;F</div>
              <div class="temp-sub">GEM {r0['gem_f']:.1f} | ICON {r0['icon_f']:.1f} | Bias {r0['bias']:+.1f}</div>
            </div>
          </div>
          <table>
            <thead>
              <tr>
                <th>Bucket</th><th>Bid / Ask</th><th>Model P</th><th>Raw Ens</th><th>Net Edge</th><th>Signal</th>
              </tr>
            </thead>
            <tbody>{''.join(rows_html)}</tbody>
          </table>
        </div>""")

    signals_n = int((tmrw["action"] != "PASS").sum())
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="300">
<title>Weather Brain — Kalshi Quantitative Dashboard</title>
<style>
  :root {{ --bg:#0b1020; --card:#131a2e; --border:#232d4b; --text:#e6edf7; --muted:#8c9bb8; --green:#22c55e; --red:#ef4444; --blue:#38bdf8; }}
  * {{ box-sizing:border-box; font-family:-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); }}
  header {{ display:flex; justify-content:space-between; align-items:flex-end; border-bottom:1px solid var(--border); padding-bottom:16px; margin-bottom:24px; }}
  h1 {{ margin:0; font-size:24px; letter-spacing:-0.3px; }}
  .meta {{ color:var(--muted); font-size:13px; }}
  .kpi-row {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:16px; margin-bottom:24px; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; }}
  .kpi-label {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:0.6px; }}
  .kpi-val {{ font-size:24px; font-weight:700; margin-top:6px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(460px, 1fr)); gap:18px; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
  .card-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:12px; }}
  .card-head h3 {{ margin:0; font-size:16px; }}
  .sub {{ color:var(--muted); font-size:12px; }}
  .temp-pill {{ text-align:right; }}
  .temp-main {{ font-size:20px; font-weight:700; color:var(--blue); }}
  .temp-sub {{ font-size:11px; color:var(--muted); }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th {{ text-align:left; color:var(--muted); font-weight:600; border-bottom:1px solid var(--border); padding:6px 4px; }}
  td {{ padding:7px 4px; border-bottom:1px solid rgba(35,45,75,0.5); }}
  .badge {{ padding:3px 8px; border-radius:999px; font-size:11px; font-weight:700; }}
  .buy-yes {{ background:rgba(34,197,94,0.18); color:var(--green); }}
  .buy-no {{ background:rgba(239,68,68,0.18); color:var(--red); }}
  .pass {{ background:rgba(140,155,184,0.12); color:var(--muted); }}
  .pos {{ color:var(--green); font-weight:600; }}
  .muted {{ color:var(--muted); }}
  .section {{ margin-top:26px; background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>Weather Brain</h1>
      <div class="meta">Kalshi Temperature Quantitative Monitor &bull; Model: Bias-Corrected GEM + ICON (&sigma;={sigma:.2f}&deg;F)</div>
    </div>
    <div class="meta">Latest Snapshot: <b>{latest_ts}</b> &bull; Total Logged Rows: <b>{len(snaps)}</b></div>
  </header>

  <div class="kpi-row">
    <div class="kpi"><div class="kpi-label">Tomorrow's Signals (&ge;6% Edge)</div><div class="kpi-val">{signals_n}</div></div>
    <div class="kpi"><div class="kpi-label">Live Settled Contracts</div><div class="kpi-val">{settled_n_str}</div></div>
    <div class="kpi"><div class="kpi-label">Live Model Brier</div><div class="kpi-val">{brier_mod_str}</div></div>
    <div class="kpi"><div class="kpi-label">Live Kalshi Brier</div><div class="kpi-val">{brier_mkt_str}</div></div>
  </div>

  <div class="grid">
    {''.join(cards_html)}
  </div>

  <div class="section">
    <h3 style="margin-top:0;">Live Verification Log (Unseen Data)</h3>
    {settled_html}
  </div>
</body>
</html>"""

    with open(OUT_HTML, "w") as f:
        f.write(html)
    full_path = os.path.abspath(OUT_HTML)
    print(f"Built {full_path}")
    if "--no-open" not in sys.argv:
        webbrowser.open(f"file://{full_path}")


if __name__ == "__main__":
    main()
