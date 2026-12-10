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

    settled_n_str = "0"
    brier_mod_str = "&mdash;"
    brier_mkt_str = "&mdash;"
    brier_delta_str = "&mdash;"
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
            brier_delta_str = f"{b_mod - b_mkt:+.4f}"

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
        mu_v = (
            0.5 * float(gem_v) + 0.5 * float(icon_v) + float(bias_map.get(series, 0.0))
            if (pd.notna(gem_v) and pd.notna(icon_v))
            else float("nan")
        )
        mu_str = f"{mu_v:.1f}&deg;F" if pd.notna(mu_v) else "&mdash;"
        wx_sub = (
            f"GEM {gem_v:.1f}&deg; &bull; ICON {icon_v:.1f}&deg;"
            if (pd.notna(gem_v) and pd.notna(icon_v))
            else "Forecasts pending"
        )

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
<title>WEATHERBOT &mdash; Neural Weather Command</title>
<style>
  :root {{
    --bg: #030712;
    --panel: rgba(7, 15, 32, 0.88);
    --panel-hi: rgba(11, 24, 52, 0.92);
    --line: rgba(56, 189, 248, 0.24);
    --line-hi: rgba(56, 189, 248, 0.62);
    --cyan: #38bdf8;
    --cyan-2: #7dd3fc;
    --indigo: #818cf8;
    --gold: #f59e0b;
    --green: #22c55e;
    --red: #f43f5e;
    --text: #f1f5f9;
    --muted: #93c5fd;
    --dim: #64748b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    min-height: 100vh;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    color: var(--text);
    background:
      radial-gradient(circle at 50% 44%, rgba(56, 189, 248, 0.18), transparent 36%),
      radial-gradient(circle at 50% 44%, rgba(129, 140, 248, 0.09), transparent 56%),
      linear-gradient(180deg, #02050d 0%, #050c1d 55%, #030712 100%);
    padding: 18px 22px 56px;
  }}
  .hud-shell {{ max-width: 1440px; margin: 0 auto; }}

  /* Top Command Strip */
  .top-strip {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
    padding: 11px 18px; border: 1px solid var(--line); border-radius: 12px;
    background: var(--panel);
  }}
  .brand-wrap {{ display: flex; align-items: center; gap: 10px; }}
  .pulse-dot {{
    width: 10px; height: 10px; border-radius: 50%;
    background: var(--green); box-shadow: 0 0 12px var(--green);
    animation: blink 2.2s ease-in-out infinite;
  }}
  .brand-title {{ font-size: 20px; font-weight: 900; letter-spacing: 0.18em; color: var(--cyan); }}
  .strip-info {{ font-size: 12px; color: var(--dim); }}
  .strip-info b {{ color: var(--text); }}

  /* Surrounding Top / Left / Center Brain / Right Stage */
  .surround-grid {{
    margin-top: 16px;
    display: grid;
    grid-template-columns: 280px minmax(360px, 1fr) 280px;
    grid-template-areas:
      "top-l top-c top-r"
      "left  brain right";
    gap: 16px;
    align-items: center;
  }}
  .area-top-l {{ grid-area: top-l; }}
  .area-top-c {{ grid-area: top-c; }}
  .area-top-r {{ grid-area: top-r; }}
  .area-left   {{ grid-area: left; display: flex; flex-direction: column; gap: 14px; }}
  .area-brain  {{ grid-area: brain; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 8px 0; }}
  .area-right  {{ grid-area: right; display: flex; flex-direction: column; gap: 14px; }}

  .hud-box {{
    background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 13px 15px; position: relative;
  }}
  .hud-box::after {{
    content: ""; position: absolute; inset: 0; border-radius: 12px; pointer-events: none;
    box-shadow: inset 0 0 24px rgba(56, 189, 248, 0.04);
  }}
  .hud-label {{ font-size: 10px; letter-spacing: 0.13em; text-transform: uppercase; color: var(--muted); }}
  .hud-val {{ font-size: 26px; font-weight: 900; margin-top: 5px; color: #ffffff; }}
  .hud-sub {{ font-size: 11px; color: var(--dim); margin-top: 3px; }}

  .top-banner-box {{
    text-align: center; padding: 11px 16px; border-radius: 12px;
    background: linear-gradient(90deg, rgba(56,189,248,0.06), rgba(56,189,248,0.18), rgba(56,189,248,0.06));
    border: 1px solid var(--line-hi);
  }}
  .top-banner-title {{ font-size: 12px; font-weight: 800; letter-spacing: 0.2em; color: var(--cyan-2); }}
  .top-banner-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}

  /* Big Central Weather Bot Brain */
  .brain-stage {{
    position: relative; width: 410px; max-width: 100%; aspect-ratio: 1 / 1;
    display: flex; align-items: center; justify-content: center;
  }}
  .brain-svg {{ width: 100%; height: 100%; overflow: visible; }}
  .halo-cw {{ transform-origin: 205px 205px; animation: rotCw 28s linear infinite; }}
  .halo-ccw {{ transform-origin: 205px 205px; animation: rotCcw 18s linear infinite; }}
  .synapse-ring {{ transform-origin: 205px 205px; animation: rotCw 11s linear infinite; }}
  .brain-core {{ animation: brainGlow 3.2s ease-in-out infinite; }}
  .impulse-a {{ animation: nodePing 2.4s ease-in-out infinite; }}
  .impulse-b {{ animation: nodePing 2.4s ease-in-out 1.2s infinite; }}

  /* Lower Scrollable Telemetry */
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; margin-top: 24px; }}
  .card {{
    background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 16px;
    transition: border-color 0.2s ease, transform 0.2s ease;
  }}
  .card:hover {{ border-color: var(--line-hi); transform: translateY(-2px); }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }}
  .card-head h3 {{ margin: 0; font-size: 16px; color: #f8fafc; display: flex; align-items: center; gap: 8px; }}
  .code-tag {{
    font-size: 10px; padding: 2px 6px; border-radius: 4px; color: var(--cyan);
    background: rgba(56, 189, 248, 0.14); border: 1px solid rgba(56, 189, 248, 0.35);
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
    margin-top: 22px; background: var(--panel); border: 1px solid var(--line);
    border-radius: 14px; padding: 18px;
  }}
  .section h3 {{ margin-top: 0; color: var(--cyan); letter-spacing: 0.08em; font-size: 14px; text-transform: uppercase; }}
  .meta {{ font-size: 12px; color: var(--dim); }}

  @keyframes rotCw {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
  @keyframes rotCcw {{ from {{ transform: rotate(360deg); }} to {{ transform: rotate(0deg); }} }}
  @keyframes brainGlow {{
    0%, 100% {{ filter: drop-shadow(0 0 10px rgba(56, 189, 248, 0.55)); }}
    50% {{ filter: drop-shadow(0 0 24px rgba(56, 189, 248, 0.95)); }}
  }}
  @keyframes nodePing {{
    0%, 100% {{ opacity: 0.35; r: 3.5; }}
    50% {{ opacity: 1; r: 6.5; }}
  }}
  @keyframes blink {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}

  @media (max-width: 1050px) {{
    .surround-grid {{
      grid-template-columns: 1fr 1fr;
      grid-template-areas:
        "top-c top-c"
        "top-l top-r"
        "brain brain"
        "left  right";
    }}
  }}
  @media (max-width: 640px) {{
    .surround-grid {{
      grid-template-columns: 1fr;
      grid-template-areas:
        "top-c"
        "top-l"
        "brain"
        "left"
        "top-r"
        "right";
    }}
  }}
</style>
</head>
<body>
  <div class="hud-shell">
    <header class="top-strip">
      <div class="brand-wrap"><span class="pulse-dot"></span><span class="brand-title">WEATHERBOT</span></div>
      <div class="strip-info">
        GEM + ICON Bias-Corrected (&sigma;={sigma:.2f}&deg;F) &bull;
        Snapshot: <b>{latest_ts}</b> &bull;
        Logged Rows: <b>{len(snaps)}</b>
      </div>
    </header>

    <section class="surround-grid">
      <div class="area-top-l hud-box">
        <div class="hud-label">Active Signals (&ge;6% Edge)</div>
        <div class="hud-val">{signals_n}</div>
        <div class="hud-sub">6 Monitored Cities</div>
      </div>

      <div class="area-top-c top-banner-box">
        <div class="top-banner-title">NEURAL ATMOSPHERIC CORE &bull; ONLINE</div>
        <div class="top-banner-sub">Kalshi Daily Temperature Quantitative Engine &bull; Scroll for Contracts, Log &amp; Scorecard</div>
      </div>

      <div class="area-top-r hud-box" style="text-align:right;">
        <div class="hud-label">Live Settled Contracts</div>
        <div class="hud-val">{settled_n_str}</div>
        <div class="hud-sub">Verified Settlements</div>
      </div>

      <aside class="area-left">
        <div class="hud-box">
          <div class="hud-label">Live Model Brier</div>
          <div class="hud-val">{brier_mod_str}</div>
          <div class="hud-sub">Lower Score = Sharper</div>
        </div>
        <div class="hud-box">
          <div class="hud-label">Forecast Dispersion (&sigma;)</div>
          <div class="hud-val">{sigma:.2f}&deg;F</div>
          <div class="hud-sub">Gaussian Strike CDF</div>
        </div>
      </aside>

      <div class="area-brain" aria-label="WEATHERBOT central brain graphic">
        <div class="brain-stage">
          <svg class="brain-svg" viewBox="0 0 410 410">
            <defs>
              <radialGradient id="wbAura" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.34"/>
                <stop offset="55%" stop-color="#0284c7" stop-opacity="0.10"/>
                <stop offset="100%" stop-color="#0284c7" stop-opacity="0"/>
              </radialGradient>
              <linearGradient id="lobeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.28"/>
                <stop offset="100%" stop-color="#818cf8" stop-opacity="0.12"/>
              </linearGradient>
            </defs>

            <circle cx="205" cy="205" r="196" fill="url(#wbAura)"/>

            <!-- Outer Telemetry Ring -->
            <g class="halo-cw">
              <circle cx="205" cy="205" r="184" fill="none" stroke="#38bdf8" stroke-width="1.3" stroke-dasharray="18 10 4 10" opacity="0.65"/>
              <circle cx="205" cy="205" r="172" fill="none" stroke="#7dd3fc" stroke-width="0.8" stroke-dasharray="4 12" opacity="0.45"/>
              <line x1="205" y1="12" x2="205" y2="30" stroke="#38bdf8" stroke-width="2.2"/>
              <line x1="205" y1="380" x2="205" y2="398" stroke="#38bdf8" stroke-width="2.2"/>
              <line x1="12" y1="205" x2="30" y2="205" stroke="#38bdf8" stroke-width="2.2"/>
              <line x1="380" y1="205" x2="398" y2="205" stroke="#38bdf8" stroke-width="2.2"/>
            </g>

            <!-- Counter-Rotating Ring -->
            <g class="halo-ccw">
              <circle cx="205" cy="205" r="152" fill="none" stroke="#818cf8" stroke-width="1.4" stroke-dasharray="64 22 24 22" opacity="0.7"/>
            </g>

            <!-- Orbiting Weather / Neural Nodes -->
            <g class="synapse-ring">
              <circle cx="205" cy="53" r="5" fill="#f59e0b"/>
              <circle cx="357" cy="205" r="4.5" fill="#22c55e"/>
              <circle cx="205" cy="357" r="4.5" fill="#38bdf8"/>
              <circle cx="53" cy="205" r="4" fill="#818cf8"/>
            </g>

            <!-- Central Weather Bot Brain -->
            <g class="brain-core">
              <circle cx="205" cy="205" r="118" fill="#061024" stroke="#38bdf8" stroke-width="1.8" opacity="0.95"/>

              <!-- Left Hemisphere -->
              <path d="M198 142 C172 134, 142 150, 140 176 C122 182, 118 208, 132 224 C126 246, 144 268, 168 266 C178 276, 192 276, 198 266 Z"
                    fill="url(#lobeGrad)" stroke="#38bdf8" stroke-width="2.4"/>
              <!-- Right Hemisphere -->
              <path d="M212 142 C238 134, 268 150, 270 176 C288 182, 292 208, 278 224 C284 246, 266 268, 242 266 C232 276, 218 276, 212 266 Z"
                    fill="url(#lobeGrad)" stroke="#7dd3fc" stroke-width="2.4"/>

              <!-- Cortical Folds & Neural Pathways -->
              <path d="M154 176 Q172 166 188 180 T160 206 T186 232 T156 250"
                    fill="none" stroke="#bae6fd" stroke-width="1.6" stroke-linecap="round" opacity="0.85"/>
              <path d="M256 176 Q238 166 222 180 T250 206 T224 232 T254 250"
                    fill="none" stroke="#bae6fd" stroke-width="1.6" stroke-linecap="round" opacity="0.85"/>
              <line x1="205" y1="136" x2="205" y2="278" stroke="#38bdf8" stroke-width="1.6" stroke-dasharray="4 4"/>

              <!-- Synaptic Impulse Nodes -->
              <circle class="impulse-a" cx="164" cy="184" r="4" fill="#38bdf8"/>
              <circle class="impulse-b" cx="246" cy="212" r="4" fill="#f59e0b"/>
              <circle class="impulse-a" cx="236" cy="176" r="4" fill="#22c55e"/>
              <circle class="impulse-b" cx="172" cy="236" r="4" fill="#818cf8"/>

              <!-- Brain Label Inside Core -->
              <text x="205" y="302" text-anchor="middle" fill="#38bdf8" font-size="13" font-weight="800" letter-spacing="3.5">WEATHERBOT</text>
              <text x="205" y="317" text-anchor="middle" fill="#93c5fd" font-size="8.5" font-weight="700" letter-spacing="2">BRAIN TELEMETRY</text>
            </g>
          </svg>
        </div>
      </div>

      <aside class="area-right">
        <div class="hud-box" style="text-align:right;">
          <div class="hud-label">Live Kalshi Brier</div>
          <div class="hud-val">{brier_mkt_str}</div>
          <div class="hud-sub">Market Mid Benchmark</div>
        </div>
        <div class="hud-box" style="text-align:right;">
          <div class="hud-label">Brier Delta (Model &minus; Mkt)</div>
          <div class="hud-val">{brier_delta_str}</div>
          <div class="hud-sub">Negative = Model Ahead</div>
        </div>
      </aside>
    </section>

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
