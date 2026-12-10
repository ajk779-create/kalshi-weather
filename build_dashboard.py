import os
import sys
import webbrowser
import numpy as np
import pandas as pd
from scipy.stats import norm

SNAP_CSV = "data/live_snapshots.csv"
SETTLED_CSV = "data/live_settled.csv"
HIST_SETTLED_CSV = "data/kalshi_weather_settled.csv"
HIRES_WX_CSV = "data/hires_forecasts.csv"
ACTUALS_CSV = "data/actual_highs.csv"
HOLDOUT_START = "2026-11-17"
MIN_EDGE = 0.06
MIN_PRICE = 0.05
MAX_PRICE = 0.85
OUT_HTML = "weather_brain.html"

CITY_META = {
    "KXHIGHNY": ("New York", "NYC"),
    "KXHIGHCHI": ("Chicago", "CHI"),
    "KXHIGHMIA": ("Miami", "MIA"),
    "KXHIGHAUS": ("Austin", "AUS"),
    "KXHIGHLAX": ("Los Angeles", "LAX"),
    "KXHIGHDEN": ("Denver", "DEN"),
}


def fee_per_contract(price: float) -> float:
    return float(np.ceil(np.round(7.0 * price * (1.0 - price), 6)) / 100.0)


def fit_model_params():
    df = pd.read_csv(HIST_SETTLED_CSV)
    df["target_date"] = df["event_ticker"].str.extract(r"-(\d{2}[A-Z]{3}\d{2})$")[0]
    df["target_date"] = pd.to_datetime(df["target_date"], format="%y%b%d").dt.strftime("%Y-%m-%d")
    df = df[df["target_date"] < HOLDOUT_START].copy()

    actuals = pd.read_csv(ACTUALS_CSV)
    hires = pd.read_csv(HIRES_WX_CSV)
    df = df.merge(actuals, on="event_ticker", how="left")
    df = df.merge(
        hires[["series", "target_date", "gem_seamless_d1", "icon_seamless_d1"]],
        on=["series", "target_date"],
        how="left",
    )
    days = df.drop_duplicates("event_ticker").dropna(
        subset=["actual", "gem_seamless_d1", "icon_seamless_d1"]
    ).copy()
    days["sig"] = 0.5 * (days["gem_seamless_d1"] + days["icon_seamless_d1"])
    days["error"] = days["actual"] - days["sig"]
    bias = days.groupby("series")["error"].mean().to_dict()
    sigma = float((days["error"] - days["series"].map(bias)).std())
    return bias, sigma


def contract_prob(row, bias_map: dict, sigma: float) -> float:
    if pd.isna(row.gem_f) or pd.isna(row.icon_f):
        return float("nan")
    mu = 0.5 * (float(row.gem_f) + float(row.icon_f)) + float(bias_map.get(row.series, 0.0))
    st = row.strike_type
    if st == "greater" and pd.notna(row.floor_strike):
        p = 1.0 - norm.cdf(float(row.floor_strike) - 0.5, loc=mu, scale=sigma)
    elif st == "less" and pd.notna(row.cap_strike):
        p = norm.cdf(float(row.cap_strike) + 0.5, loc=mu, scale=sigma)
    elif st == "between" and pd.notna(row.floor_strike) and pd.notna(row.cap_strike):
        p = norm.cdf(float(row.cap_strike) + 0.5, loc=mu, scale=sigma) - norm.cdf(
            float(row.floor_strike) - 0.5, loc=mu, scale=sigma
        )
    else:
        return float("nan")
    return float(np.clip(p, 0.01, 0.99))


def strike_label(row) -> str:
    st = row.strike_type
    if st == "greater":
        return f"&ge; {int(float(row.floor_strike) + 1)}&deg;F"
    if st == "less":
        return f"&le; {int(float(row.cap_strike) - 1)}&deg;F"
    if st == "between":
        lo = int(np.floor(float(row.floor_strike) + 0.5))
        hi = int(np.ceil(float(row.cap_strike) - 0.5))
        return f"{lo}&ndash;{hi}&deg;F"
    return str(row.ticker)


def signal_for_row(r):
    p = r.p_model
    if pd.isna(p):
        return ("PASS", "", 0.0)
    yes_ask = float(r.yes_ask)
    no_ask = round(1.0 - float(r.yes_bid), 4)
    yes_cost = yes_ask + fee_per_contract(yes_ask)
    no_cost = no_ask + fee_per_contract(no_ask)
    yes_edge = p - yes_cost
    no_edge = (1.0 - p) - no_cost

    if MIN_PRICE <= yes_ask <= MAX_PRICE and yes_edge >= MIN_EDGE:
        return ("BUY YES", f"{yes_edge:+.1%}", yes_edge)
    if MIN_PRICE <= no_ask <= MAX_PRICE and no_edge >= MIN_EDGE:
        return ("BUY NO", f"{no_edge:+.1%}", no_edge)
    return ("PASS", "", max(yes_edge, no_edge))


def main():
    if not os.path.exists(SNAP_CSV):
        print(f"Missing {SNAP_CSV}")
        return

    bias_map, sigma = fit_model_params()
    snaps = pd.read_csv(SNAP_CSV)
    latest_ts = str(snaps["snapshot_utc"].max())
    latest_df = snaps[snaps["snapshot_utc"] == latest_ts].copy()
    latest_df["p_model"] = [contract_prob(r, bias_map, sigma) for r in latest_df.itertuples()]

    sig_info = [signal_for_row(r) for r in latest_df.itertuples()]
    latest_df["action"] = [x[0] for x in sig_info]
    latest_df["edge_str"] = [x[1] for x in sig_info]
    latest_df["edge_val"] = [x[2] for x in sig_info]
    signals_n = int((latest_df["action"] != "PASS").sum())

    # Live Brier evaluation on settled contracts matched to earliest snapshot per ticker
    settled_n_str = "0"
    brier_mod_str = "&mdash;"
    brier_mkt_str = "&mdash;"
    settled_html = '<p class="muted">No settled contracts recorded yet.</p>'

    if os.path.exists(SETTLED_CSV):
        settled = pd.read_csv(SETTLED_CSV).drop_duplicates("ticker")
        first_snaps = snaps.sort_values("snapshot_utc").groupby("ticker", as_index=False).first()
        first_snaps["p_model"] = [contract_prob(r, bias_map, sigma) for r in first_snaps.itertuples()]
        ev = first_snaps.merge(settled[["ticker", "result", "actual_high"]], on="ticker", how="inner")
        ev = ev.dropna(subset=["p_model", "yes_mid", "result"]).copy()
        if not ev.empty:
            ev["win"] = (ev["result"] == "yes").astype(int)
            b_mod = float(((ev["p_model"] - ev["win"]) ** 2).mean())
            b_mkt = float(((ev["yes_mid"] - ev["win"]) ** 2).mean())
            settled_n_str = str(len(ev))
            brier_mod_str = f"{b_mod:.4f}"
            brier_mkt_str = f"{b_mkt:.4f}"

            winners = ev[ev["win"] == 1].sort_values(["target_date", "series"], ascending=[False, True])
            w_rows = []
            for r in winners.itertuples():
                city_name, _ = CITY_META.get(r.series, (r.series, r.series))
                w_rows.append(
                    f"<tr><td>{r.target_date}</td><td>{city_name}</td><td>{r.ticker}</td>"
                    f"<td>{strike_label(r)}</td><td><b>{float(r.actual_high):.0f}&deg;F</b></td>"
                    f"<td>{r.p_model:.1%}</td><td>{r.yes_mid:.1%}</td></tr>"
                )
            settled_html = (
                "<table><thead><tr><th>Target Date</th><th>City</th><th>Winning Ticker</th>"
                "<th>Bracket</th><th>Actual High</th><th>Model P</th><th>Mkt Mid</th></tr></thead>"
                f"<tbody>{''.join(w_rows)}</tbody></table>"
            )

    cards_html = []
    for series, (city_name, code) in CITY_META.items():
        cdf = latest_df[latest_df["series"] == series].copy()
        if cdf.empty:
            continue
        tdate = str(cdf["target_date"].iloc[0])
        gem_v = cdf["gem_f"].iloc[0]
        icon_v = cdf["icon_f"].iloc[0]
        mu_v = (0.5 * float(gem_v) + 0.5 * float(icon_v) + float(bias_map.get(series, 0.0))) if (pd.notna(gem_v) and pd.notna(icon_v)) else float("nan")
        mu_str = f"{mu_v:.1f}&deg;F" if pd.notna(mu_v) else "&mdash;"
        wx_sub = f"GEM {gem_v:.1f}&deg; &bull; ICON {icon_v:.1f}&deg;" if (pd.notna(gem_v) and pd.notna(icon_v)) else "Forecasts pending"

        cdf = cdf.sort_values("edge_val", ascending=False)
        tr_list = []
        for r in cdf.itertuples():
            if r.action == "BUY YES":
                badge = '<span class="badge buy-yes">BUY YES</span>'
            elif r.action == "BUY NO":
                badge = '<span class="badge buy-no">BUY NO</span>'
            else:
                badge = '<span class="badge pass">PASS</span>'
            p_str = f"{r.p_model:.1%}" if pd.notna(r.p_model) else "&mdash;"
            tr_list.append(
                f"<tr><td>{strike_label(r)}</td><td>{r.yes_bid:.2f}/{r.yes_ask:.2f}</td>"
                f"<td>{p_str}</td><td>{badge}</td><td class=\"pos\">{r.edge_str}</td></tr>"
            )

        cards_html.append(f"""<article class="card">
  <div class="card-head">
    <div><h3>{city_name} <span class="code-tag">{code}</span></h3><div class="sub">{series} &bull; {tdate}</div></div>
    <div class="temp-pill"><div class="temp-main">{mu_str}</div><div class="temp-sub">{wx_sub}</div></div>
  </div>
  <table>
    <thead><tr><th>Contract</th><th>Bid/Ask</th><th>Model P</th><th>Signal</th><th>Edge</th></tr></thead>
    <tbody>{''.join(tr_list)}</tbody>
  </table>
</article>""")

    paper_block = ""
    if os.path.exists(OUT_HTML):
        old_html = open(OUT_HTML).read()
        if "<!-- PAPER_PNL_START -->" in old_html:
            start = old_html.index("<!-- PAPER_PNL_START -->")
            end = old_html.index("<!-- PAPER_PNL_END -->") + len("<!-- PAPER_PNL_END -->")
            paper_block = "\n" + old_html[start:end]

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="300">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>WEATHERBOT &mdash; Kalshi Quantitative Telemetry</title>
<style>
  :root {{
    --bg: #050811;
    --panel: rgba(9, 16, 32, 0.88);
    --panel-2: rgba(13, 24, 48, 0.72);
    --border: rgba(56, 189, 248, 0.24);
    --border-bright: rgba(56, 189, 248, 0.55);
    --cyan: #38bdf8;
    --cyan-soft: rgba(56, 189, 248, 0.14);
    --amber: #f59e0b;
    --green: #22c55e;
    --red: #f43f5e;
    --text: #e2e8f0;
    --muted: #7dd3fc;
    --dim: #64748b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    min-height: 100vh;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    color: var(--text);
    background:
      radial-gradient(circle at 50% 18%, rgba(56, 189, 248, 0.14), transparent 42%),
      radial-gradient(circle at 12% 85%, rgba(14, 165, 233, 0.08), transparent 38%),
      linear-gradient(180deg, #040710 0%, #070d1c 100%);
    padding: 20px 24px 48px;
  }}
  .hud-wrap {{ max-width: 1380px; margin: 0 auto; }}
  .topbar {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
    padding: 12px 18px; border: 1px solid var(--border); border-radius: 12px;
    background: var(--panel); backdrop-filter: blur(8px);
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; font-size: 18px; font-weight: 800; letter-spacing: 0.14em; color: var(--cyan); }}
  .status-dot {{ width: 9px; height: 9px; border-radius: 50%; background: var(--green); box-shadow: 0 0 10px var(--green); animation: pulse 2s infinite; }}
  .topbar-meta {{ font-size: 12px; color: var(--dim); }}
  .topbar-meta b {{ color: var(--text); }}

  .core-stage {{
    margin-top: 22px; padding: 24px 18px; border: 1px solid var(--border); border-radius: 16px;
    background: linear-gradient(180deg, rgba(10, 20, 42, 0.92) 0%, rgba(6, 11, 24, 0.95) 100%);
    display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 20px;
    box-shadow: inset 0 0 40px rgba(56, 189, 248, 0.06);
  }}
  .side-stat {{ display: flex; flex-direction: column; gap: 12px; }}
  .side-stat.right {{ text-align: right; }}
  .mini-box {{
    padding: 12px 14px; border: 1px solid rgba(56, 189, 248, 0.18); border-radius: 10px;
    background: var(--panel-2);
  }}
  .mini-label {{ font-size: 10px; letter-spacing: 0.12em; color: var(--muted); text-transform: uppercase; }}
  .mini-val {{ font-size: 24px; font-weight: 800; margin-top: 4px; color: #f8fafc; }}
  .mini-sub {{ font-size: 11px; color: var(--dim); margin-top: 2px; }}

  .core-center {{ position: relative; width: 230px; height: 230px; display: flex; align-items: center; justify-content: center; }}
  .bot-svg {{ width: 230px; height: 230px; overflow: visible; }}
  .ring-outer {{ transform-origin: 115px 115px; animation: spinCw 24s linear infinite; }}
  .ring-mid {{ transform-origin: 115px 115px; animation: spinCcw 14s linear infinite; }}
  .ring-inner {{ transform-origin: 115px 115px; animation: spinCw 7s linear infinite; }}
  .core-glow {{ animation: corePulse 3s ease-in-out infinite; }}
  .orbit-node {{ transform-origin: 115px 115px; animation: spinCw 9s linear infinite; }}

  .kpi-row {{ display: grid; grid-template-columns: repeat(4, minmax(170px, 1fr)); gap: 14px; margin-top: 18px; }}
  .kpi {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    position: relative; overflow: hidden;
  }}
  .kpi::before {{
    content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
    background: linear-gradient(90deg, transparent, var(--cyan), transparent); opacity: 0.7;
  }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }}
  .kpi-val {{ font-size: 25px; font-weight: 800; margin-top: 6px; color: #f8fafc; }}

  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; margin-top: 18px; }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
    transition: border-color 0.2s ease;
  }}
  .card:hover {{ border-color: var(--border-bright); }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }}
  .card-head h3 {{ margin: 0; font-size: 16px; color: #f8fafc; display: flex; align-items: center; gap: 8px; }}
  .code-tag {{
    font-size: 10px; padding: 2px 6px; border-radius: 4px; color: var(--cyan);
    background: var(--cyan-soft); border: 1px solid rgba(56, 189, 248, 0.35);
  }}
  .sub {{ color: var(--dim); font-size: 11px; margin-top: 3px; }}
  .temp-pill {{ text-align: right; }}
  .temp-main {{ font-size: 21px; font-weight: 800; color: var(--cyan); }}
  .temp-sub {{ font-size: 11px; color: var(--dim); }}

  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th {{
    text-align: left; color: var(--muted); font-weight: 700; font-size: 10px;
    text-transform: uppercase; letter-spacing: 0.08em;
    border-bottom: 1px solid rgba(56, 189, 248, 0.22); padding: 7px 6px;
  }}
  td {{ padding: 7px 6px; border-bottom: 1px solid rgba(30, 58, 95, 0.45); }}
  .badge {{ padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 800; letter-spacing: 0.05em; }}
  .buy-yes {{ background: rgba(34, 197, 94, 0.16); color: var(--green); border: 1px solid rgba(34, 197, 94, 0.4); }}
  .buy-no {{ background: rgba(244, 63, 94, 0.16); color: var(--red); border: 1px solid rgba(244, 63, 94, 0.4); }}
  .pass {{ background: rgba(100, 116, 139, 0.14); color: #94a3b8; border: 1px solid rgba(100, 116, 139, 0.25); }}
  .pos {{ color: var(--green); font-weight: 700; }}
  .muted {{ color: var(--dim); }}
  .section {{
    margin-top: 22px; background: var(--panel); border: 1px solid var(--border);
    border-radius: 14px; padding: 18px;
  }}
  .section h3 {{ margin-top: 0; color: var(--cyan); letter-spacing: 0.06em; font-size: 14px; text-transform: uppercase; }}
  .meta {{ font-size: 12px; color: var(--dim); }}

  @keyframes spinCw {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
  @keyframes spinCcw {{ from {{ transform: rotate(360deg); }} to {{ transform: rotate(0deg); }} }}
  @keyframes corePulse {{
    0%, 100% {{ opacity: 0.72; filter: drop-shadow(0 0 6px rgba(56, 189, 248, 0.55)); }}
    50% {{ opacity: 1; filter: drop-shadow(0 0 16px rgba(56, 189, 248, 0.95)); }}
  }}
  @keyframes pulse {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.4; }} }}
  @media (max-width: 860px) {{
    .core-stage {{ grid-template-columns: 1fr; justify-items: center; }}
    .side-stat, .side-stat.right {{ width: 100%; text-align: left; }}
    .kpi-row {{ grid-template-columns: repeat(2, 1fr); }}
  }}
</style>
</head>
<body>
  <div class="hud-wrap">
    <header class="topbar">
      <div class="brand"><span class="status-dot"></span>WEATHERBOT</div>
      <div class="topbar-meta">
        GEM + ICON Bias-Corrected (&sigma;={sigma:.2f}&deg;F) &bull;
        Snapshot: <b>{latest_ts}</b> &bull;
        Rows: <b>{len(snaps)}</b>
      </div>
    </header>

    <section class="core-stage">
      <div class="side-stat">
        <div class="mini-box">
          <div class="mini-label">Active Signals (&ge;6% Edge)</div>
          <div class="mini-val">{signals_n}</div>
          <div class="mini-sub">6 Monitored Cities</div>
        </div>
        <div class="mini-box">
          <div class="mini-label">Model Dispersion (&sigma;)</div>
          <div class="mini-val">{sigma:.2f}&deg;F</div>
          <div class="mini-sub">Gaussian Strike CDF</div>
        </div>
      </div>

      <div class="core-center" aria-label="WEATHERBOT animated core">
        <svg class="bot-svg" viewBox="0 0 230 230">
          <defs>
            <radialGradient id="wbGrad" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.45"/>
              <stop offset="70%" stop-color="#0284c7" stop-opacity="0.14"/>
              <stop offset="100%" stop-color="#0284c7" stop-opacity="0"/>
            </radialGradient>
          </defs>
          <circle cx="115" cy="115" r="102" fill="url(#wbGrad)"/>
          <g class="ring-outer">
            <circle cx="115" cy="115" r="96" fill="none" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="14 8 4 8" opacity="0.7"/>
            <line x1="115" y1="12" x2="115" y2="24" stroke="#38bdf8" stroke-width="2"/>
            <line x1="115" y1="206" x2="115" y2="218" stroke="#38bdf8" stroke-width="2"/>
            <line x1="12" y1="115" x2="24" y2="115" stroke="#38bdf8" stroke-width="2"/>
            <line x1="206" y1="115" x2="218" y2="115" stroke="#38bdf8" stroke-width="2"/>
          </g>
          <g class="ring-mid">
            <circle cx="115" cy="115" r="76" fill="none" stroke="#7dd3fc" stroke-width="1.5" stroke-dasharray="36 14" opacity="0.8"/>
          </g>
          <g class="ring-inner">
            <circle cx="115" cy="115" r="56" fill="none" stroke="#38bdf8" stroke-width="2" stroke-dasharray="18 10" opacity="0.9"/>
          </g>
          <g class="orbit-node">
            <circle cx="115" cy="24" r="4.5" fill="#f59e0b"/>
            <circle cx="196" cy="115" r="3.5" fill="#22c55e"/>
          </g>
          <g class="core-glow">
            <circle cx="115" cy="115" r="38" fill="#071329" stroke="#38bdf8" stroke-width="2"/>
            <path d="M95 112 C95 97, 114 94, 115 106 C116 94, 135 97, 135 112 C135 123, 124 128, 115 126 C106 128, 95 123, 95 112 Z"
                  fill="none" stroke="#7dd3fc" stroke-width="1.8"/>
            <line x1="115" y1="98" x2="115" y2="126" stroke="#38bdf8" stroke-width="1.3" stroke-dasharray="2 2"/>
            <text x="115" y="142" text-anchor="middle" fill="#e0f2fe" font-size="8.5" font-weight="700" letter-spacing="1.6">WEATHERBOT</text>
          </g>
        </svg>
      </div>

      <div class="side-stat right">
        <div class="mini-box">
          <div class="mini-label">Settled Live Contracts</div>
          <div class="mini-val">{settled_n_str}</div>
          <div class="mini-sub">Kalshi Daily Highs</div>
        </div>
        <div class="mini-box">
          <div class="mini-label">Brier Delta (Model &minus; Mkt)</div>
          <div class="mini-val">{f"{float(brier_mod_str) - float(brier_mkt_str):+.4f}" if brier_mod_str != "&mdash;" and brier_mkt_str != "&mdash;" else "&mdash;"}</div>
          <div class="mini-sub">Lower Brier = Better</div>
        </div>
      </div>
    </section>

    <div class="kpi-row">
      <div class="kpi"><div class="kpi-label">Signals (&ge;6% Edge)</div><div class="kpi-val">{signals_n}</div></div>
      <div class="kpi"><div class="kpi-label">Live Settled Contracts</div><div class="kpi-val">{settled_n_str}</div></div>
      <div class="kpi"><div class="kpi-label">Live Model Brier</div><div class="kpi-val">{brier_mod_str}</div></div>
      <div class="kpi"><div class="kpi-label">Live Kalshi Brier</div><div class="kpi-val">{brier_mkt_str}</div></div>
    </div>

    <div class="grid">
      {''.join(cards_html)}
    </div>

    <div class="section">
      <h3>Live Verification Log (Unseen Data)</h3>
      {settled_html}
    </div>{paper_block}
  </div>
</body>
</html>
"""

    with open(OUT_HTML, "w") as f:
        f.write(html)
    full_path = os.path.abspath(OUT_HTML)
    print(f"Built {full_path}")
    if "--no-open" not in sys.argv:
        webbrowser.open(f"file://{full_path}")


if __name__ == "__main__":
    main()
