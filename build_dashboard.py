import json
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

    city_telemetry = []
    cards_html = []
    for series, (city_name, code) in CITY_META.items():
        cdf = latest_df[latest_df["series"] == series].copy()
        if cdf.empty:
            continue
        tdate = str(cdf["target_date"].iloc[0])
        gem_v = cdf["gem_f"].iloc[0]
        icon_v = cdf["icon_f"].iloc[0]
        has_wx = pd.notna(gem_v) and pd.notna(icon_v)
        mu_v = (0.5 * float(gem_v) + 0.5 * float(icon_v) + float(bias_map.get(series, 0.0))) if has_wx else float("nan")
        mu_str = f"{mu_v:.1f}&deg;F" if pd.notna(mu_v) else "&mdash;"
        mu_plain = f"{mu_v:.1f}F" if pd.notna(mu_v) else "N/A"
        wx_sub = f"GEM {gem_v:.1f}&deg; &bull; ICON {icon_v:.1f}&deg;" if has_wx else "Forecasts pending"
        city_sig_n = int((cdf["action"] != "PASS").sum())

        if has_wx:
            log_line = f"INGESTING {code} > GEM {float(gem_v):.1f} / ICON {float(icon_v):.1f} (MU {mu_v:.1f}F)"
        else:
            log_line = f"INGESTING {code} > {len(cdf)} CONTRACTS @ {tdate}"

        city_telemetry.append({
            "series": series,
            "name": city_name,
            "code": code,
            "temp": mu_plain,
            "signals": city_sig_n,
            "log": log_line,
        })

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

        cards_html.append(f"""<article class="city-panel expandable" onclick="expandPanel(this)" data-title="{city_name} ({code}) &bull; {series}">
  <div class="panel-top">
    <div>
      <h3>{city_name} <span class="code-badge">{code}</span></h3>
      <div class="panel-sub">{series} &bull; {tdate} &bull; <b>{city_sig_n}</b> signal(s)</div>
    </div>
    <div class="forecast-readout">
      <div class="forecast-temp">{mu_str}</div>
      <div class="forecast-models">{wx_sub}</div>
    </div>
  </div>
  <div class="table-wrap">
    <table>
      <thead><tr><th>Contract</th><th>Bid/Ask</th><th>Model P</th><th>Signal</th><th>Edge</th></tr></thead>
      <tbody>{''.join(tr_list)}</tbody>
    </table>
  </div>
</article>""")

    paper_block = ""
    if os.path.exists(OUT_HTML):
        old_html = open(OUT_HTML).read()
        if "<!-- PAPER_PNL_START -->" in old_html:
            start = old_html.index("<!-- PAPER_PNL_START -->")
            end = old_html.index("<!-- PAPER_PNL_END -->") + len("<!-- PAPER_PNL_END -->")
            paper_block = "\n" + old_html[start:end]

    telemetry_json = json.dumps(city_telemetry)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="refresh" content="300">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>WEATHERBOT &mdash; 3D AI Control Room</title>
<script type="importmap">
{{
  "imports": {{
    "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
    "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"
  }}
}}
</script>
<style>
  :root {{
    --bg: #030712;
    --glass: rgba(7, 17, 36, 0.68);
    --glass-hi: rgba(12, 28, 58, 0.86);
    --cyan: #38bdf8;
    --blue: #2563eb;
    --amber: #f59e0b;
    --green: #22c55e;
    --red: #f43f5e;
    --line: rgba(56, 189, 248, 0.28);
    --line-hi: rgba(56, 189, 248, 0.78);
    --text: #f1f5f9;
    --muted: #93c5fd;
    --dim: #7dd3fc;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    min-height: 100vh;
    background: radial-gradient(circle at 50% 34%, #0b1d3d 0%, #050b1a 55%, #02050e 100%);
    color: var(--text);
    font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    overflow-x: hidden;
  }}
  #webgl-stage {{
    position: fixed;
    inset: 0;
    width: 100vw;
    height: 100vh;
    z-index: 0;
    pointer-events: none;
  }}
  .control-room {{
    position: relative;
    z-index: 2;
    max-width: 1440px;
    margin: 0 auto;
    padding: 14px 22px 64px;
  }}

  /* Top Command Header */
  .cmd-bar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding: 9px 16px;
    background: var(--glass);
    border: 1px solid var(--line);
    border-radius: 10px;
    backdrop-filter: blur(10px);
  }}
  .brand-lockup {{
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 0.22em;
    color: var(--cyan);
    text-transform: uppercase;
  }}
  .beacon {{
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--cyan);
    box-shadow: 0 0 12px var(--cyan);
    animation: pulseBeacon 2s infinite;
  }}
  .cmd-status {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    color: var(--muted);
    letter-spacing: 0.04em;
  }}
  .cmd-status b {{ color: var(--text); }}

  /* Hero Band: Fits 1440x900 cleanly with 3D Brain Centerpiece + Curved Glass Panels */
  .hero-bay {{
    display: grid;
    grid-template-columns: 270px 1fr 270px;
    gap: 16px;
    align-items: center;
    min-height: 650px;
    margin-top: 12px;
  }}
  .arc-col {{
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .glass-panel {{
    background: var(--glass);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 12px 14px;
    backdrop-filter: blur(10px);
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.45), inset 0 0 18px rgba(56, 189, 248, 0.07);
    cursor: pointer;
    transition: transform 0.25s ease, border-color 0.25s ease, background 0.25s ease;
  }}
  .glass-panel:hover {{
    border-color: var(--line-hi);
    background: var(--glass-hi);
  }}
  .arc-left .glass-panel {{
    transform: perspective(900px) rotateY(11deg);
    animation: floatLeft 5.2s ease-in-out infinite;
  }}
  .arc-right .glass-panel {{
    transform: perspective(900px) rotateY(-11deg);
    animation: floatRight 5.6s ease-in-out infinite;
  }}
  .arc-left .glass-panel:hover {{ transform: perspective(900px) rotateY(5deg) translateY(-3px); }}
  .arc-right .glass-panel:hover {{ transform: perspective(900px) rotateY(-5deg) translateY(-3px); }}

  .panel-kicker {{
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--dim);
  }}
  .panel-metric {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 22px;
    font-weight: 800;
    color: var(--text);
    margin-top: 4px;
  }}
  .panel-metric.amber {{ color: var(--amber); font-size: 14px; }}
  .panel-note {{
    font-size: 11px;
    color: var(--muted);
    margin-top: 3px;
  }}

  /* Center Interactive Brain Zone */
  .center-zone {{
    position: relative;
    height: 630px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    align-items: center;
  }}
  .top-telemetry-row {{
    width: 100%;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
  }}
  .top-telemetry-row .glass-panel {{
    transform: perspective(900px) rotateX(-7deg);
    padding: 10px 12px;
  }}
  .top-telemetry-row .glass-panel:hover {{
    transform: perspective(900px) rotateX(-2deg) translateY(-2px);
  }}
  .brain-grab-zone {{
    flex: 1;
    width: 100%;
    max-width: 470px;
    cursor: grab;
    pointer-events: auto;
    display: flex;
    align-items: flex-end;
    justify-content: center;
    padding-bottom: 6px;
  }}
  .brain-grab-zone:active {{ cursor: grabbing; }}
  .ingest-ticker {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    letter-spacing: 0.1em;
    color: var(--cyan);
    background: rgba(5, 13, 28, 0.78);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 999px;
    padding: 5px 14px;
    backdrop-filter: blur(8px);
  }}

  /* City Arc / Grid Strip Right Below Hero on 1440x900 */
  .city-arc {{
    display: grid;
    grid-template-columns: repeat(6, minmax(175px, 1fr));
    gap: 10px;
    margin-top: 8px;
  }}
  .city-panel {{
    background: var(--glass);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 11px 12px;
    backdrop-filter: blur(10px);
    cursor: pointer;
    box-shadow: 0 10px 24px rgba(0, 0, 0, 0.42);
    transition: transform 0.2s ease, border-color 0.2s ease, background 0.2s ease;
  }}
  .city-panel:hover {{
    transform: translateY(-3px);
    border-color: var(--line-hi);
    background: var(--glass-hi);
  }}
  .panel-top {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 6px;
    margin-bottom: 8px;
  }}
  .city-panel h3 {{
    margin: 0;
    font-size: 13px;
    letter-spacing: 0.08em;
    color: var(--text);
    display: flex;
    align-items: center;
    gap: 5px;
  }}
  .code-badge {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 9px;
    padding: 1px 5px;
    border-radius: 4px;
    color: var(--amber);
    border: 1px solid rgba(245, 158, 11, 0.45);
    background: rgba(245, 158, 11, 0.1);
  }}
  .panel-sub {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 10px;
    color: var(--muted);
    margin-top: 2px;
  }}
  .forecast-readout {{ text-align: right; }}
  .forecast-temp {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 16px;
    font-weight: 800;
    color: var(--cyan);
  }}
  .forecast-models {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 9px;
    color: var(--muted);
  }}

  /* Compact preview table on 6-column strip; full table inside expanded modal */
  .table-wrap {{
    max-height: 112px;
    overflow-y: auto;
    scrollbar-width: thin;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
  }}
  th {{
    text-align: left;
    color: var(--dim);
    font-size: 9px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    padding: 4px 4px;
    border-bottom: 1px solid rgba(56, 189, 248, 0.22);
  }}
  td {{
    padding: 4px 4px;
    border-bottom: 1px solid rgba(56, 189, 248, 0.1);
    white-space: nowrap;
  }}
  .badge {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 999px;
    font-size: 9px;
    font-weight: 800;
    letter-spacing: 0.06em;
  }}
  .buy-yes {{ background: rgba(34, 197, 94, 0.18); color: var(--green); border: 1px solid rgba(34, 197, 94, 0.45); }}
  .buy-no {{ background: rgba(244, 63, 94, 0.18); color: var(--red); border: 1px solid rgba(244, 63, 94, 0.45); }}
  .pass {{ background: rgba(148, 163, 184, 0.12); color: #94a3b8; }}
  .pos {{ color: var(--green); font-weight: 700; }}
  .muted {{ color: var(--muted); }}

  /* Below-Fold Sections */
  .section {{
    margin-top: 22px;
    background: var(--glass);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 16px 18px;
    backdrop-filter: blur(10px);
    cursor: pointer;
    transition: border-color 0.2s ease;
  }}
  .section:hover {{ border-color: var(--line-hi); }}
  .section h3 {{
    margin: 0 0 10px;
    font-size: 13px;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--cyan);
  }}
  .meta {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 12px;
    color: var(--muted);
  }}

  /* Click-to-Expand Modal */
  .expand-modal {{
    position: fixed;
    inset: 0;
    z-index: 50;
    background: rgba(2, 6, 16, 0.84);
    backdrop-filter: blur(8px);
    display: none;
    align-items: center;
    justify-content: center;
    padding: 24px;
  }}
  .expand-modal.active {{ display: flex; }}
  .expand-dialog {{
    width: min(1020px, 100%);
    max-height: 88vh;
    overflow: auto;
    background: rgba(8, 20, 44, 0.96);
    border: 1px solid var(--line-hi);
    border-radius: 14px;
    padding: 20px 22px;
    box-shadow: 0 0 50px rgba(56, 189, 248, 0.25);
  }}
  .expand-dialog .table-wrap {{ max-height: none; }}
  .expand-dialog .city-panel,
  .expand-dialog .glass-panel,
  .expand-dialog .section {{
    transform: none !important;
    animation: none !important;
    cursor: default;
    background: transparent;
    border: none;
    box-shadow: none;
    padding: 0;
  }}
  .expand-head {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    padding-bottom: 12px;
    margin-bottom: 14px;
    border-bottom: 1px solid var(--line);
  }}
  .expand-title {{
    font-size: 14px;
    font-weight: 800;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--cyan);
  }}
  .expand-close {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    font-weight: 700;
    color: var(--text);
    background: rgba(56, 189, 248, 0.14);
    border: 1px solid var(--cyan);
    border-radius: 6px;
    padding: 6px 12px;
    cursor: pointer;
  }}

  @keyframes pulseBeacon {{
    0%, 100% {{ opacity: 1; transform: scale(1); }}
    50% {{ opacity: 0.45; transform: scale(0.85); }}
  }}
  @keyframes floatLeft {{
    0%, 100% {{ transform: perspective(900px) rotateY(11deg) translateY(0px); }}
    50% {{ transform: perspective(900px) rotateY(11deg) translateY(-5px); }}
  }}
  @keyframes floatRight {{
    0%, 100% {{ transform: perspective(900px) rotateY(-11deg) translateY(0px); }}
    50% {{ transform: perspective(900px) rotateY(-11deg) translateY(-5px); }}
  }}
  @media (max-width: 1220px) {{
    .city-arc {{ grid-template-columns: repeat(3, 1fr); }}
  }}
  @media (max-width: 980px) {{
    .hero-bay {{ grid-template-columns: 1fr; min-height: auto; }}
    .arc-left .glass-panel, .arc-right .glass-panel, .top-telemetry-row .glass-panel {{ transform: none; }}
    .center-zone {{ height: 480px; }}
    .city-arc {{ grid-template-columns: repeat(2, 1fr); }}
  }}
  @media (max-width: 600px) {{
    .city-arc, .top-telemetry-row {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
  <canvas id="webgl-stage"></canvas>

  <div class="control-room">
    <header class="cmd-bar">
      <div class="brand-lockup"><span class="beacon"></span>WEATHERBOT</div>
      <div class="cmd-status">
        SNAPSHOT <b>{latest_ts}</b> &bull; ROWS <b>{len(snaps)}</b> &bull; CLICK ANY PANEL TO EXPAND
      </div>
    </header>

    <section class="hero-bay">
      <aside class="arc-col arc-left">
        <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Model Dispersion (&sigma;)">
          <div class="panel-kicker">Forecast Dispersion</div>
          <div class="panel-metric">{sigma:.2f}&deg;F</div>
          <div class="panel-note">GEM + ICON residual std dev</div>
        </div>
        <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Brier Delta (Model &minus; Kalshi)">
          <div class="panel-kicker">Brier Delta</div>
          <div class="panel-metric">{brier_delta_str}</div>
          <div class="panel-note">Negative means model ahead</div>
        </div>
      </aside>

      <div class="center-zone">
        <div class="top-telemetry-row">
          <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Active Edge Signals (&ge;6%)">
            <div class="panel-kicker">Active Signals</div>
            <div class="panel-metric">{signals_n}</div>
            <div class="panel-note">&ge;6% net edge contracts</div>
          </div>
          <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Live Settled Contracts">
            <div class="panel-kicker">Settled Live</div>
            <div class="panel-metric">{settled_n_str}</div>
            <div class="panel-note">Matched to first snapshot</div>
          </div>
          <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Brier Accuracy (Model vs Kalshi)">
            <div class="panel-kicker">Brier Score</div>
            <div class="panel-metric">{brier_mod_str} <span style="font-size:13px;color:var(--muted);">/ {brier_mkt_str}</span></div>
            <div class="panel-note">Model vs Kalshi mid (lower better)</div>
          </div>
        </div>

        <div class="brain-grab-zone" id="brain-drag-surface" title="Drag to rotate WEATHERBOT brain">
          <div class="ingest-ticker" id="ingest-ticker">INGESTING TELEMETRY STREAM...</div>
        </div>
      </div>

      <aside class="arc-col arc-right">
        <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Latest Snapshot Timestamp">
          <div class="panel-kicker">Latest Snapshot</div>
          <div class="panel-metric amber">{latest_ts}</div>
          <div class="panel-note">UTC market + forecast capture</div>
        </div>
        <div class="glass-panel expandable" onclick="expandPanel(this)" data-title="Total Logged Snapshot Rows">
          <div class="panel-kicker">Snapshot Volume</div>
          <div class="panel-metric">{len(snaps)}</div>
          <div class="panel-note">Logged contract rows</div>
        </div>
      </aside>
    </section>

    <section class="city-arc" aria-label="Six city forecast and signal screens">
      {''.join(cards_html)}
    </section>

    <div class="section expandable" onclick="expandPanel(this)" data-title="Live Verification Log (Unseen Data)">
      <h3>Live Verification Log (Unseen Data)</h3>
      <div class="table-wrap">{settled_html}</div>
    </div>{paper_block}
  </div>

  <div class="expand-modal" id="expandModal" onclick="if (event.target === this) closeExpand()">
    <div class="expand-dialog">
      <div class="expand-head">
        <div class="expand-title" id="expandTitle">WEATHERBOT PANEL</div>
        <button class="expand-close" type="button" onclick="closeExpand()">CLOSE [ESC]</button>
      </div>
      <div id="expandBody"></div>
    </div>
  </div>

  <script>
    window.WEATHERBOT_CITIES = {telemetry_json};
    function expandPanel(el) {{
      if (event && event.target.closest("button")) return;
      const title = el.getAttribute("data-title") || "WEATHERBOT PANEL";
      const clone = el.cloneNode(true);
      clone.classList.remove("expandable");
      document.getElementById("expandTitle").innerHTML = title;
      const body = document.getElementById("expandBody");
      body.innerHTML = "";
      body.appendChild(clone);
      document.getElementById("expandModal").classList.add("active");
    }}
    function closeExpand() {{
      document.getElementById("expandModal").classList.remove("active");
    }}
    document.addEventListener("keydown", (e) => {{
      if (e.key === "Escape") closeExpand();
    }});
  </script>

  <script type="module">
    import * as THREE from "three";
    import {{ OrbitControls }} from "three/addons/controls/OrbitControls.js";
    import {{ EffectComposer }} from "three/addons/postprocessing/EffectComposer.js";
    import {{ RenderPass }} from "three/addons/postprocessing/RenderPass.js";
    import {{ UnrealBloomPass }} from "three/addons/postprocessing/UnrealBloomPass.js";

    const canvas = document.getElementById("webgl-stage");
    const renderer = new THREE.WebGLRenderer({{ canvas, antialias: true, powerPreference: "high-performance" }});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x030712);
    scene.fog = new THREE.FogExp2(0x040b1c, 0.022);

    const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 120);
    camera.position.set(0, 1.35, 11.2);

    const controls = new OrbitControls(camera, document.getElementById("brain-drag-surface"));
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.enableZoom = false;
    controls.enablePan = false;
    controls.autoRotate = false;

    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, camera));
    const bloomPass = new UnrealBloomPass(
      new THREE.Vector2(window.innerWidth, window.innerHeight),
      0.58,
      0.45,
      0.22
    );
    composer.addPass(bloomPass);

    // Deterministic pseudo-noise for organic cortical folds
    function hash3(x, y, z) {{
      const s = Math.sin(x * 12.9898 + y * 78.233 + z * 37.719) * 43758.5453;
      return s - Math.floor(s);
    }}
    function smoothNoise(x, y, z) {{
      const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
      const fx = x - ix, fy = y - iy, fz = z - iz;
      const ux = fx * fx * (3 - 2 * fx);
      const uy = fy * fy * (3 - 2 * fy);
      const uz = fz * fz * (3 - 2 * fz);
      const n000 = hash3(ix, iy, iz), n100 = hash3(ix + 1, iy, iz);
      const n010 = hash3(ix, iy + 1, iz), n110 = hash3(ix + 1, iy + 1, iz);
      const n001 = hash3(ix, iy, iz + 1), n101 = hash3(ix + 1, iy, iz + 1);
      const n011 = hash3(ix, iy + 1, iz + 1), n111 = hash3(ix + 1, iy + 1, iz + 1);
      const nx00 = n000 + (n100 - n000) * ux;
      const nx10 = n010 + (n110 - n010) * ux;
      const nx01 = n001 + (n101 - n001) * ux;
      const nx11 = n011 + (n111 - n011) * ux;
      const nxy0 = nx00 + (nx10 - nx00) * uy;
      const nxy1 = nx01 + (nx11 - nx01) * uy;
      return nxy0 + (nxy1 - nxy0) * uz;
    }}
    function fbm(x, y, z) {{
      let v = 0, amp = 0.5, freq = 1.0;
      for (let i = 0; i < 4; i++) {{
        v += amp * (smoothNoise(x * freq, y * freq, z * freq) * 2 - 1);
        freq *= 2.15;
        amp *= 0.5;
      }}
      return v;
    }}

    // Brain root positioned cleanly above the glowing platform
    const brainRoot = new THREE.Group();
    brainRoot.position.set(0, 0.85, 0);
    scene.add(brainRoot);

    function buildLobePoints(sideSign, count) {{
      const pts = [];
      for (let i = 0; i < count; i++) {{
        const u = ((i + 0.5) / count);
        const phi = Math.acos(1 - 2 * u);
        const theta = Math.PI * (1 + Math.sqrt(5)) * i;
        let x = Math.sin(phi) * Math.cos(theta);
        let y = Math.cos(phi);
        let z = Math.sin(phi) * Math.sin(theta);

        // Flatten medial wall against longitudinal fissure
        x = Math.abs(x) * 0.82 + 0.08;
        y *= 0.88;
        z *= 1.18;

        // Cortical gyri/sulci wrinkles
        const fold = fbm(x * 4.6, y * 4.6, z * 4.6);
        const ridge = 1.0 + 0.14 * fold + 0.05 * Math.sin(y * 14.0 + fold * 5.0);
        x = (x * ridge + 0.05) * sideSign;
        y *= ridge;
        z *= ridge;
        pts.push(new THREE.Vector3(x * 1.45, y * 1.45, z * 1.45));
      }}
      return pts;
    }}

    function buildCerebellumAndStem(count) {{
      const pts = [];
      for (let i = 0; i < count; i++) {{
        const u = (i + 0.5) / count;
        const phi = Math.acos(1 - 2 * u);
        const theta = Math.PI * (1 + Math.sqrt(5)) * i;
        if (i < count * 0.72) {{
          // Two-lobed cerebellum tucked posteriorly & inferiorly
          const side = i % 2 === 0 ? 1 : -1;
          const cx = side * Math.abs(Math.sin(phi) * Math.cos(theta)) * 0.72;
          const cy = Math.cos(phi) * 0.42 - 0.82;
          const cz = Math.sin(phi) * Math.sin(theta) * 0.52 - 0.62;
          const striation = 1.0 + 0.08 * Math.sin(cy * 26.0);
          pts.push(new THREE.Vector3(cx * striation, cy * striation, cz * striation));
        }} else {{
          // Brainstem tapering downward
          const t = (i - count * 0.72) / (count * 0.28);
          const ang = theta * 2.0;
          const rad = (0.28 - t * 0.11);
          const bx = Math.cos(ang) * rad;
          const by = -0.68 - t * 0.92;
          const bz = -0.32 + Math.sin(ang) * rad - t * 0.12;
          pts.push(new THREE.Vector3(bx, by, bz));
        }}
      }}
      return pts;
    }}

    const leftPts = buildLobePoints(-1, 2100);
    const rightPts = buildLobePoints(1, 2100);
    const infraPts = buildCerebellumAndStem(850);
    const allBrainPts = [...leftPts, ...rightPts, ...infraPts];

    const neuronPos = new Float32Array(allBrainPts.length * 3);
    const neuronCol = new Float32Array(allBrainPts.length * 3);
    allBrainPts.forEach((p, idx) => {{
      neuronPos[idx * 3] = p.x;
      neuronPos[idx * 3 + 1] = p.y;
      neuronPos[idx * 3 + 2] = p.z;
      const isWarmAccent = idx % 29 === 0;
      neuronCol[idx * 3] = isWarmAccent ? 0.96 : 0.22;
      neuronCol[idx * 3 + 1] = isWarmAccent ? 0.62 : 0.78;
      neuronCol[idx * 3 + 2] = isWarmAccent ? 0.12 : 0.99;
    }});

    const neuronGeo = new THREE.BufferGeometry();
    neuronGeo.setAttribute("position", new THREE.BufferAttribute(neuronPos, 3));
    neuronGeo.setAttribute("color", new THREE.BufferAttribute(neuronCol, 3));
    const neuronMat = new THREE.PointsMaterial({{
      size: 0.045,
      vertexColors: true,
      transparent: true,
      opacity: 0.92,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }});
    brainRoot.add(new THREE.Points(neuronGeo, neuronMat));

    // Neural connection lines + animated firing pulses
    const edgePairs = [];
    const stepStride = 14;
    for (let i = 0; i < allBrainPts.length; i += stepStride) {{
      for (let j = i + stepStride; j < Math.min(i + stepStride * 6, allBrainPts.length); j += stepStride) {{
        const d = allBrainPts[i].distanceTo(allBrainPts[j]);
        if (d > 0.18 && d < 0.68) {{
          edgePairs.push([allBrainPts[i], allBrainPts[j]]);
        }}
      }}
    }}
    const sampledEdges = edgePairs.slice(0, 720);
    const linePos = new Float32Array(sampledEdges.length * 6);
    sampledEdges.forEach(([a, b], idx) => {{
      linePos[idx * 6] = a.x; linePos[idx * 6 + 1] = a.y; linePos[idx * 6 + 2] = a.z;
      linePos[idx * 6 + 3] = b.x; linePos[idx * 6 + 4] = b.y; linePos[idx * 6 + 5] = b.z;
    }});
    const lineGeo = new THREE.BufferGeometry();
    lineGeo.setAttribute("position", new THREE.BufferAttribute(linePos, 3));
    const lineMat = new THREE.LineBasicMaterial({{
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.18,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }});
    brainRoot.add(new THREE.LineSegments(lineGeo, lineMat));

    // Firing neuron pulses traveling along selected neural lines
    const pulseCount = 48;
    const pulsePos = new Float32Array(pulseCount * 3);
    const pulseGeo = new THREE.BufferGeometry();
    pulseGeo.setAttribute("position", new THREE.BufferAttribute(pulsePos, 3));
    const pulseMat = new THREE.PointsMaterial({{
      size: 0.095,
      color: 0xfbbf24,
      transparent: true,
      opacity: 0.95,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }});
    brainRoot.add(new THREE.Points(pulseGeo, pulseMat));

    const activePulses = Array.from({{ length: pulseCount }}, (_, k) => ({{
      edgeIdx: (k * 15) % sampledEdges.length,
      t: (k * 0.17) % 1.0,
      speed: 0.55 + (k % 7) * 0.12,
    }}));

    // Faint outer wireframe sphere around brain
    const outerWire = new THREE.Mesh(
      new THREE.IcosahedronGeometry(2.55, 2),
      new THREE.MeshBasicMaterial({{
        color: 0x38bdf8,
        wireframe: true,
        transparent: true,
        opacity: 0.09,
      }})
    );
    brainRoot.add(outerWire);

    // 4 tilted tick-marked orbital rings around the brain
    const ringConfigs = [
      {{ radius: 2.85, rx: 0.45, rz: 0.22, speed: 0.22, ticks: 48, color: 0x38bdf8 }},
      {{ radius: 3.18, rx: -0.62, rz: 0.38, speed: -0.16, ticks: 64, color: 0x60a5fa }},
      {{ radius: 3.48, rx: 0.85, rz: -0.52, speed: 0.12, ticks: 36, color: 0xf59e0b }},
      {{ radius: 3.76, rx: -0.28, rz: -0.74, speed: -0.09, ticks: 72, color: 0x38bdf8 }},
    ];
    const orbitalRings = ringConfigs.map((cfg) => {{
      const g = new THREE.Group();
      g.rotation.set(cfg.rx, 0, cfg.rz);
      const circle = new THREE.Mesh(
        new THREE.RingGeometry(cfg.radius - 0.012, cfg.radius + 0.012, 128),
        new THREE.MeshBasicMaterial({{
          color: cfg.color,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.34,
        }})
      );
      circle.rotation.x = Math.PI / 2;
      g.add(circle);

      const tickPts = [];
      for (let t = 0; t < cfg.ticks; t++) {{
        const a = (t / cfg.ticks) * Math.PI * 2;
        const len = t % 4 === 0 ? 0.13 : 0.06;
        const rIn = cfg.radius - len * 0.5;
        const rOut = cfg.radius + len * 0.5;
        tickPts.push(Math.cos(a) * rIn, 0, Math.sin(a) * rIn);
        tickPts.push(Math.cos(a) * rOut, 0, Math.sin(a) * rOut);
      }}
      const tickGeo = new THREE.BufferGeometry();
      tickGeo.setAttribute("position", new THREE.Float32BufferAttribute(tickPts, 3));
      g.add(new THREE.LineSegments(
        tickGeo,
        new THREE.LineBasicMaterial({{ color: cfg.color, transparent: true, opacity: 0.65 }})
      ));
      scene.add(g);
      return {{ group: g, speed: cfg.speed }};
    }});

    // Dark reflective floor with faint grid + glowing circular platform & vertical light beam
    const gridHelper = new THREE.GridHelper(46, 46, 0x1e3a8a, 0x0b1936);
    gridHelper.position.y = -2.55;
    scene.add(gridHelper);

    const floorDisc = new THREE.Mesh(
      new THREE.CircleGeometry(18, 64),
      new THREE.MeshBasicMaterial({{
        color: 0x050c1d,
        transparent: true,
        opacity: 0.65,
      }})
    );
    floorDisc.rotation.x = -Math.PI / 2;
    floorDisc.position.y = -2.56;
    scene.add(floorDisc);

    const platformGroup = new THREE.Group();
    platformGroup.position.y = -2.52;
    [1.4, 2.35, 3.3, 4.15].forEach((rad, i) => {{
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(rad - 0.03, rad + 0.03, 96),
        new THREE.MeshBasicMaterial({{
          color: i === 2 ? 0xf59e0b : 0x38bdf8,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.55 - i * 0.08,
        }})
      );
      ring.rotation.x = -Math.PI / 2;
      platformGroup.add(ring);
    }});
    const beamGeo = new THREE.CylinderGeometry(0.45, 2.4, 4.4, 48, 1, true);
    const beamMat = new THREE.MeshBasicMaterial({{
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.075,
      side: THREE.DoubleSide,
      depthWrite: false,
    }});
    const beam = new THREE.Mesh(beamGeo, beamMat);
    beam.position.y = 2.2;
    platformGroup.add(beam);
    scene.add(platformGroup);

    // Six orbiting city nodes + curved particle streams flowing INTO the brain + arrival flash
    const cities = window.WEATHERBOT_CITIES || [];
    const cityNodes = [];
    const streamParticlesPerCity = 36;
    const totalStreamPts = Math.max(cities.length, 1) * streamParticlesPerCity;
    const streamPos = new Float32Array(totalStreamPts * 3);
    const streamGeo = new THREE.BufferGeometry();
    streamGeo.setAttribute("position", new THREE.BufferAttribute(streamPos, 3));
    const streamMat = new THREE.PointsMaterial({{
      size: 0.068,
      color: 0x7dd3fc,
      transparent: true,
      opacity: 0.88,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }});
    scene.add(new THREE.Points(streamGeo, streamMat));

    const flashMesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.26, 20, 20),
      new THREE.MeshBasicMaterial({{
        color: 0xf59e0b,
        transparent: true,
        opacity: 0.0,
        blending: THREE.AdditiveBlending,
      }})
    );
    brainRoot.add(flashMesh);

    cities.forEach((c, idx) => {{
      const baseAngle = (idx / Math.max(cities.length, 1)) * Math.PI * 2;
      const radius = 4.45 + (idx % 2) * 0.35;
      const yBase = 0.85 + Math.sin(idx * 1.7) * 0.65;

      const mesh = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.15, 1),
        new THREE.MeshBasicMaterial({{
          color: c.signals > 0 ? 0xf59e0b : 0x38bdf8,
        }})
      );
      scene.add(mesh);

      const phases = Array.from({{ length: streamParticlesPerCity }}, (_, p) => p / streamParticlesPerCity);
      cityNodes.push({{ data: c, baseAngle, radius, yBase, mesh, phases, flash: 0 }});
    }});

    // Live ingestion ticker cycling real forecast values from data
    const tickerEl = document.getElementById("ingest-ticker");
    let tickerIdx = 0;
    let lastTickerSwap = 0;
    if (cities.length && tickerEl) {{
      tickerEl.textContent = cities[0].log;
    }}

    // Subtle mouse parallax
    let mouseX = 0, mouseY = 0;
    window.addEventListener("mousemove", (e) => {{
      mouseX = (e.clientX / window.innerWidth) * 2 - 1;
      mouseY = (e.clientY / window.innerHeight) * 2 - 1;
    }});

    window.addEventListener("resize", () => {{
      const w = window.innerWidth, h = window.innerHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(w, h);
      composer.setSize(w, h);
    }});

    const clock = new THREE.Clock();
    function animate() {{
      requestAnimationFrame(animate);
      const dt = Math.min(clock.getDelta(), 0.05);
      const elapsed = clock.getElapsedTime();

      // Slow continuous spin + drag rotation
      brainRoot.rotation.y += dt * 0.24;
      outerWire.rotation.y -= dt * 0.08;

      for (const r of orbitalRings) {{
        r.group.rotation.y += dt * r.speed;
      }}

      // Firing neuron pulses along neural lines
      if (sampledEdges.length > 0) {{
        for (let i = 0; i < pulseCount; i++) {{
          const p = activePulses[i];
          p.t += dt * p.speed;
          if (p.t >= 1.0) {{
            p.t = 0.0;
            p.edgeIdx = (p.edgeIdx + 37) % sampledEdges.length;
          }}
          const [a, b] = sampledEdges[p.edgeIdx];
          pulsePos[i * 3] = a.x + (b.x - a.x) * p.t;
          pulsePos[i * 3 + 1] = a.y + (b.y - a.y) * p.t;
          pulsePos[i * 3 + 2] = a.z + (b.z - a.z) * p.t;
        }}
        pulseGeo.attributes.position.needsUpdate = true;
      }}

      // Orbiting city nodes + curved streams flowing INTO brain + brain flash on arrival
      let sIdx = 0;
      let peakFlash = 0;
      let flashTarget = new THREE.Vector3(0, 0.85, 0);

      cityNodes.forEach((cn, idx) => {{
        const ang = cn.baseAngle + elapsed * 0.19;
        const cx = Math.cos(ang) * cn.radius;
        const cz = Math.sin(ang) * cn.radius;
        const cy = cn.yBase + Math.sin(elapsed * 1.4 + idx) * 0.16;
        cn.mesh.position.set(cx, cy, cz);

        const targetLocal = new THREE.Vector3(cx * 0.22, cy * 0.22, cz * 0.22);
        const ctrl = new THREE.Vector3(cx * 0.55, cy + 0.85, cz * 0.55);

        for (let p = 0; p < cn.phases.length; p++) {{
          cn.phases[p] = (cn.phases[p] + dt * 0.42) % 1.0;
          const t = cn.phases[p];
          const omt = 1.0 - t;
          const px = omt * omt * cx + 2 * omt * t * ctrl.x + t * t * targetLocal.x;
          const py = omt * omt * cy + 2 * omt * t * ctrl.y + t * t * targetLocal.y;
          const pz = omt * omt * cz + 2 * omt * t * ctrl.z + t * t * targetLocal.z;
          streamPos[sIdx * 3] = px;
          streamPos[sIdx * 3 + 1] = py;
          streamPos[sIdx * 3 + 2] = pz;
          sIdx++;

          if (t > 0.96) {{
            cn.flash = 1.0;
          }}
        }}
        cn.flash = Math.max(0, cn.flash - dt * 2.6);
        if (cn.flash > peakFlash) {{
          peakFlash = cn.flash;
          flashTarget = targetLocal.clone();
        }}
      }});
      streamGeo.attributes.position.needsUpdate = true;

      flashMesh.position.copy(flashTarget);
      flashMesh.material.opacity = peakFlash * 0.72;
      flashMesh.scale.setScalar(0.8 + peakFlash * 1.4);

      if (cities.length && tickerEl && elapsed - lastTickerSwap > 2.4) {{
        lastTickerSwap = elapsed;
        tickerIdx = (tickerIdx + 1) % cities.length;
        tickerEl.textContent = cities[tickerIdx].log;
      }}

      // Subtle mouse parallax
      const targetCamX = mouseX * 0.85;
      const targetCamY = 1.35 - mouseY * 0.45;
      camera.position.x += (targetCamX - camera.position.x) * 0.04;
      camera.position.y += (targetCamY - camera.position.y) * 0.04;
      camera.lookAt(0, 0.75, 0);

      controls.update();
      composer.render();
    }}
    animate();
  </script>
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
