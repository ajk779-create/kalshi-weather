import os
import sys
import webbrowser
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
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
NY_TZ = ZoneInfo("America/New_York")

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
        fl = float(row.floor_strike)
        cutoff = fl - 0.5 if abs(fl - round(fl)) < 1e-6 else fl
        p = 1.0 - norm.cdf(cutoff, loc=mu, scale=sigma)
    elif st == "less" and pd.notna(row.cap_strike):
        ca = float(row.cap_strike)
        cutoff = ca + 0.5 if abs(ca - round(ca)) < 1e-6 else ca
        p = norm.cdf(cutoff, loc=mu, scale=sigma)
    elif st == "between" and pd.notna(row.floor_strike) and pd.notna(row.cap_strike):
        fl = float(row.floor_strike)
        ca = float(row.cap_strike)
        lo = fl - 0.5 if abs(fl - round(fl)) < 1e-6 else fl
        hi = ca + 0.5 if abs(ca - round(ca)) < 1e-6 else ca
        p = norm.cdf(hi, loc=mu, scale=sigma) - norm.cdf(lo, loc=mu, scale=sigma)
    else:
        return float("nan")
    return float(np.clip(p, 0.01, 0.99))


def strike_label(row) -> str:
    st = row.strike_type
    if st == "greater" and pd.notna(row.floor_strike):
        fl = float(row.floor_strike)
        deg = int(round(fl)) if abs(fl - round(fl)) < 1e-6 else int(np.ceil(fl - 0.5))
        return f"&ge; {deg}&deg;F"
    if st == "less" and pd.notna(row.cap_strike):
        ca = float(row.cap_strike)
        deg = int(round(ca)) if abs(ca - round(ca)) < 1e-6 else int(np.floor(ca + 0.5))
        return f"&le; {deg}&deg;F"
    if st == "between" and pd.notna(row.floor_strike) and pd.notna(row.cap_strike):
        fl = float(row.floor_strike)
        ca = float(row.cap_strike)
        lo = int(round(fl)) if abs(fl - round(fl)) < 1e-6 else int(np.ceil(fl - 0.5))
        hi = int(round(ca)) if abs(ca - round(ca)) < 1e-6 else int(np.floor(ca + 0.5))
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


def active_day_slice(snaps: pd.DataFrame, target_date_str: str, settled_tickers: set, settled_events: set, bias_map: dict, sigma: float):
    sub = snaps[snaps["target_date"].astype(str) == target_date_str].copy()
    if sub.empty:
        return pd.DataFrame(), 0, ""

    # If every logged contract for this target_date/event is already settled, treat day as settled
    sub["is_settled"] = sub["ticker"].isin(settled_tickers) | sub["event_ticker"].isin(settled_events)
    if len(sub) > 0 and bool(sub["is_settled"].all()):
        return pd.DataFrame(), 0, ""

    frames = []
    for series in CITY_META:
        s_df = sub[(sub["series"] == series) & (~sub["is_settled"])].copy()
        if s_df.empty:
            continue
        latest_s_ts = str(s_df["snapshot_utc"].max())
        frames.append(s_df[s_df["snapshot_utc"].astype(str) == latest_s_ts].copy())

    if not frames:
        return pd.DataFrame(), 0, ""

    out = pd.concat(frames, ignore_index=True)
    out["p_model"] = [contract_prob(r, bias_map, sigma) for r in out.itertuples()]
    sig_info = [signal_for_row(r) for r in out.itertuples()]
    out["action"] = [x[0] for x in sig_info]
    out["edge_str"] = [x[1] for x in sig_info]
    out["edge_val"] = [x[2] for x in sig_info]
    sig_count = int((out["action"] != "PASS").sum())
    day_updated = str(out["snapshot_utc"].max())
    return out, sig_count, day_updated


def render_city_cards(date_df: pd.DataFrame, target_date_str: str, bias_map: dict, sigma: float, day_tag: str) -> str:
    cards = []
    for series, (city_name, code) in CITY_META.items():
        cdf = date_df[date_df["series"] == series].copy() if not date_df.empty else pd.DataFrame()
        if cdf.empty:
            cards.append(f"""<article class="card">
  <div class="card-head">
    <div><h3>{city_name} <span class="code-tag">{code}</span></h3><div class="sub">{series} &bull; {target_date_str}</div></div>
    <div class="temp-pill"><div class="temp-main muted">&mdash;</div><div class="temp-sub">Not available yet</div></div>
  </div>
  <p class="muted" style="margin:10px 0 2px;">Not available yet</p>
</article>""")
            continue

        tdate = str(cdf["target_date"].iloc[0])
        gem_v = cdf["gem_f"].iloc[0]
        icon_v = cdf["icon_f"].iloc[0]
        has_wx = pd.notna(gem_v) and pd.notna(icon_v)
        mu_v = (0.5 * float(gem_v) + 0.5 * float(icon_v) + float(bias_map.get(series, 0.0))) if has_wx else float("nan")
        mu_str = f"{mu_v:.1f}&deg;F" if pd.notna(mu_v) else "Not available yet"
        wx_sub = f"GEM {gem_v:.1f}&deg; &bull; ICON {icon_v:.1f}&deg;" if has_wx else "Not available yet"
        city_sig_n = int((cdf["action"] != "PASS").sum())

        cdf = cdf.sort_values("edge_val", ascending=False)
        tr_list = []
        for r in cdf.itertuples():
            if r.action == "BUY YES":
                badge = '<span class="badge buy-yes">BUY YES</span>'
            elif r.action == "BUY NO":
                badge = '<span class="badge buy-no">BUY NO</span>'
            else:
                badge = '<span class="badge pass">PASS</span>'
            p_str = f"{r.p_model:.1%}" if pd.notna(r.p_model) else "Not available yet"
            tr_list.append(
                f"<tr><td>{strike_label(r)}</td><td>{r.yes_bid:.2f}/{r.yes_ask:.2f}</td>"
                f"<td>{p_str}</td><td>{badge}</td><td class=\"pos\">{r.edge_str}</td></tr>"
            )

        cards.append(f"""<article class="card clickable-screen" onclick="openScreen(this)" data-title="{day_tag} &bull; {city_name} ({code}) &bull; {tdate}">
  <div class="card-head">
    <div><h3>{city_name} <span class="code-tag">{code}</span></h3><div class="sub">{series} &bull; {tdate} &bull; <b>{city_sig_n}</b> signal(s)</div></div>
    <div class="temp-pill"><div class="temp-main">{mu_str}</div><div class="temp-sub">{wx_sub}</div></div>
  </div>
  <table>
    <thead><tr><th>Contract</th><th>Bid/Ask</th><th>Model P</th><th>Signal</th><th>Edge</th></tr></thead>
    <tbody>{''.join(tr_list)}</tbody>
  </table>
</article>""")
    return "\n".join(cards)


def main():
    if not os.path.exists(SNAP_CSV):
        print(f"Missing {SNAP_CSV}")
        return

    bias_map, sigma = fit_model_params()
    snaps = pd.read_csv(SNAP_CSV)
    latest_ts = str(snaps["snapshot_utc"].max())

    settled_tickers = set()
    settled_events = set()
    settled_df = pd.DataFrame()
    if os.path.exists(SETTLED_CSV):
        settled_df = pd.read_csv(SETTLED_CSV).drop_duplicates("ticker")
        settled_tickers = set(settled_df["ticker"].astype(str))
        settled_events = set(settled_df["event_ticker"].astype(str))

    now_ny = datetime.now(NY_TZ)
    today_str = now_ny.strftime("%Y-%m-%d")
    tomorrow_str = (now_ny + timedelta(days=1)).strftime("%Y-%m-%d")

    today_df, today_signals_n, today_updated = active_day_slice(
        snaps, today_str, settled_tickers, settled_events, bias_map, sigma
    )
    tomorrow_df, tomorrow_signals_n, tomorrow_updated = active_day_slice(
        snaps, tomorrow_str, settled_tickers, settled_events, bias_map, sigma
    )

    today_cards_html = f'<div class="grid">{render_city_cards(today_df, today_str, bias_map, sigma, "TODAY")}</div>'
    if tomorrow_df.empty:
        tomorrow_section_html = ""
    else:
        tomorrow_section_html = f"""<section class="day-block">
    <div class="day-header">
      <div>
        <h2>TOMORROW &bull; {tomorrow_str}</h2>
        <div class="sub">Last updated - {tomorrow_updated}</div>
      </div>
      <div class="meta">Active Signals (&ge;6% Edge): <b>{tomorrow_signals_n}</b></div>
    </div>
    <div class="grid">{render_city_cards(tomorrow_df, tomorrow_str, bias_map, sigma, "TOMORROW")}</div>
  </section>"""

    settled_n_str = "0"
    brier_mod_str = "&mdash;"
    brier_mkt_str = "&mdash;"
    brier_delta_str = "&mdash;"
    settled_html = '<p class="muted">No settled contracts recorded yet.</p>'

    if not settled_df.empty:
        first_snaps = snaps.sort_values("snapshot_utc").groupby("ticker", as_index=False).first()
        first_snaps["p_model"] = [contract_prob(r, bias_map, sigma) for r in first_snaps.itertuples()]
        ev = first_snaps.merge(settled_df[["ticker", "result", "actual_high"]], on="ticker", how="inner")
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
                    f"<td>{r.p_model:.1%}</td><td>{r.yes_mid:.1%}</td>"
                    f"<td><span class=\"badge buy-yes\">SETTLED</span></td></tr>"
                )
            settled_html = (
                "<table><thead><tr><th>Target Date</th><th>City</th><th>Winning Ticker</th>"
                "<th>Bracket</th><th>Actual High</th><th>Model P</th><th>Mkt Mid</th><th>Status</th></tr></thead>"
                f"<tbody>{''.join(w_rows)}</tbody></table>"
            )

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
<title>WEATHERBOT &mdash; Control Room</title>
<style>
  :root {{
    --bg: #040914;
    --wall: #091326;
    --screen: #0c1b36;
    --screen-hi: #12284e;
    --cyan: #38bdf8;
    --cyan-glow: rgba(56, 189, 248, 0.35);
    --line: rgba(125, 211, 252, 0.28);
    --line-hi: rgba(56, 189, 248, 0.8);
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
      radial-gradient(circle at 50% 42%, rgba(56, 189, 248, 0.22), transparent 34%),
      linear-gradient(180deg, #030711 0%, #071124 55%, #040814 100%);
    padding: 16px 20px 60px;
  }}
  .room {{ max-width: 1460px; margin: 0 auto; }}
  .header-bar {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
    padding: 10px 16px; border: 1px solid var(--line); border-radius: 10px;
    background: var(--wall);
  }}
  .bot-brand {{ font-size: 18px; font-weight: 900; letter-spacing: 0.18em; color: var(--cyan); }}
  .header-meta {{ font-size: 12px; color: var(--dim); }}
  .header-meta b {{ color: var(--text); }}

  .upper-wall {{
    margin-top: 14px; padding: 14px; border: 1px solid var(--line);
    border-radius: 16px 16px 6px 6px;
    background: linear-gradient(180deg, rgba(13, 25, 48, 0.92), rgba(7, 15, 30, 0.95));
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px;
  }}
  .wall-screen {{
    background: var(--screen); border: 2px solid rgba(148, 163, 184, 0.35);
    border-radius: 8px; padding: 12px 14px; cursor: pointer;
    box-shadow: 0 0 20px rgba(2, 6, 23, 0.8), inset 0 0 18px rgba(56, 189, 248, 0.08);
    transition: border-color 0.2s ease, transform 0.2s ease;
  }}
  .wall-screen:hover {{ border-color: var(--line-hi); transform: translateY(-2px); }}
  .scr-tag {{ font-size: 10px; letter-spacing: 0.14em; color: var(--muted); text-transform: uppercase; }}
  .scr-big {{ font-size: 24px; font-weight: 900; color: #ffffff; margin-top: 4px; }}
  .scr-sub {{ font-size: 11px; color: var(--dim); margin-top: 2px; }}

  .center-bay {{
    margin-top: 16px; display: grid; grid-template-columns: 1fr 340px 1fr;
    gap: 14px; align-items: center;
  }}
  .side-screens {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .console-screen {{
    background: var(--screen); border: 2px solid rgba(148, 163, 184, 0.35);
    border-radius: 8px; padding: 12px 14px; cursor: pointer; min-height: 116px;
    display: flex; flex-direction: column; justify-content: space-between;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.55), inset 0 0 16px rgba(56, 189, 248, 0.08);
    transition: border-color 0.2s ease, transform 0.2s ease;
  }}
  .console-screen:hover {{ border-color: var(--line-hi); transform: translateY(-2px); }}

  .brain-pedestal {{ display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 8px; }}
  .brain-frame {{ position: relative; width: 320px; max-width: 100%; aspect-ratio: 1 / 1; display: flex; align-items: center; justify-content: center; }}
  .brain-svg {{ width: 100%; height: 100%; overflow: visible; }}
  .ring-cw {{ transform-origin: 160px 160px; animation: spinCw 26s linear infinite; }}
  .ring-ccw {{ transform-origin: 160px 160px; animation: spinCcw 16s linear infinite; }}
  .brain-pulse {{ animation: pulseBrain 3s ease-in-out infinite; }}
  .pedestal-base {{
    width: 210px; height: 12px; border-radius: 999px; margin-top: -6px;
    background: radial-gradient(ellipse at center, rgba(56, 189, 248, 0.75), rgba(56, 189, 248, 0.05) 75%);
    box-shadow: 0 0 22px var(--cyan-glow);
  }}

  .day-block {{
    margin-top: 24px;
    padding: 16px 18px;
    border: 1px solid var(--line);
    border-radius: 12px;
    background: rgba(8, 18, 38, 0.75);
  }}
  .day-header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px;
    margin-bottom: 14px; padding-bottom: 8px; border-bottom: 1px solid rgba(56, 189, 248, 0.22);
  }}
  .day-header h2 {{ margin: 0; font-size: 15px; letter-spacing: 0.14em; color: var(--cyan); }}

  .lower-split {{
    margin-top: 22px;
    display: grid;
    grid-template-columns: 1.25fr 1fr;
    gap: 16px;
    align-items: start;
  }}

  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; }}
  .card {{
    background: var(--screen); border: 2px solid rgba(148, 163, 184, 0.32);
    border-radius: 10px; padding: 15px 16px; cursor: pointer;
    box-shadow: 0 8px 22px rgba(0, 0, 0, 0.45);
    transition: border-color 0.2s ease, transform 0.2s ease;
  }}
  .card:hover {{ border-color: var(--line-hi); transform: translateY(-2px); }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; }}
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
    border-bottom: 1px solid rgba(56, 189, 248, 0.24); padding: 7px 6px;
  }}
  td {{ padding: 7px 6px; border-bottom: 1px solid rgba(30, 58, 95, 0.45); }}
  .badge {{ padding: 2px 8px; border-radius: 999px; font-size: 10px; font-weight: 800; }}
  .buy-yes {{ background: rgba(34, 197, 94, 0.16); color: var(--green); border: 1px solid rgba(34, 197, 94, 0.4); }}
  .buy-no {{ background: rgba(244, 63, 94, 0.16); color: var(--red); border: 1px solid rgba(244, 63, 94, 0.4); }}
  .pass {{ background: rgba(100, 116, 139, 0.14); color: #94a3b8; border: 1px solid rgba(100, 116, 139, 0.25); }}
  .pos {{ color: var(--green); font-weight: 700; }}
  .muted {{ color: var(--dim); }}

  .section {{
    background: var(--screen);
    border: 2px solid rgba(148, 163, 184, 0.32);
    border-radius: 10px; padding: 16px 18px; cursor: pointer;
    transition: border-color 0.2s ease;
  }}
  .section:hover {{ border-color: var(--line-hi); }}
  .section h3 {{ margin-top: 0; color: var(--cyan); letter-spacing: 0.08em; font-size: 14px; text-transform: uppercase; }}
  .meta {{ font-size: 12px; color: var(--dim); }}

  .modal-backdrop {{
    position: fixed; inset: 0; background: rgba(2, 6, 17, 0.86);
    backdrop-filter: blur(5px); display: none; align-items: center; justify-content: center;
    padding: 24px; z-index: 999;
  }}
  .modal-backdrop.open {{ display: flex; }}
  .modal-card {{
    width: min(1020px, 100%); max-height: 88vh; overflow: auto;
    background: var(--screen-hi); border: 2px solid var(--cyan); border-radius: 14px;
    padding: 20px 22px; box-shadow: 0 0 50px rgba(56, 189, 248, 0.28);
  }}
  .modal-top {{
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
    padding-bottom: 12px; margin-bottom: 14px; border-bottom: 1px solid var(--line);
  }}
  .modal-title {{ font-size: 16px; font-weight: 800; color: var(--cyan); }}
  .close-btn {{
    background: rgba(56, 189, 248, 0.14); color: var(--text); border: 1px solid var(--cyan);
    border-radius: 8px; padding: 6px 12px; font-family: inherit; font-weight: 700; cursor: pointer;
  }}

  @keyframes spinCw {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
  @keyframes spinCcw {{ from {{ transform: rotate(360deg); }} to {{ transform: rotate(0deg); }} }}
  @keyframes pulseBrain {{
    0%, 100% {{ filter: drop-shadow(0 0 8px rgba(56, 189, 248, 0.55)); }}
    50% {{ filter: drop-shadow(0 0 22px rgba(56, 189, 248, 0.95)); }}
  }}
  @media (max-width: 1120px) {{
    .upper-wall {{ grid-template-columns: 1fr; }}
    .center-bay {{ grid-template-columns: 1fr; }}
    .side-screens {{ grid-template-columns: 1fr 1fr; }}
    .lower-split {{ grid-template-columns: 1fr; }}
  }}
  @media (max-width: 600px) {{
    .side-screens {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
  <div class="room">
    <header class="header-bar">
      <div class="bot-brand">WEATHERBOT</div>
      <div class="header-meta">
        Latest Snapshot: <b>{latest_ts}</b> &bull; Rows: <b>{len(snaps)}</b> &bull; Click any screen to expand
      </div>
    </header>

    <section class="upper-wall" aria-label="Upper telemetry screens">
      <div class="wall-screen clickable-screen" onclick="openScreen(this)" data-title="Today's Signals (&ge;6% Edge)">
        <div class="scr-tag">Today's Signals ({today_str})</div>
        <div class="scr-big">{today_signals_n}</div>
        <div class="scr-sub">Active &ge;6% Edge Picks Across 6 Cities</div>
      </div>
      <div class="wall-screen clickable-screen" onclick="openScreen(this)" data-title="Live Settled Contracts">
        <div class="scr-tag">Screen 02 &bull; Settlements</div>
        <div class="scr-big">{settled_n_str}</div>
        <div class="scr-sub">Settled Contracts Matched to First Snapshot</div>
      </div>
      <div class="wall-screen clickable-screen" onclick="openScreen(this)" data-title="Brier Score Comparison">
        <div class="scr-tag">Screen 03 &bull; Accuracy</div>
        <div class="scr-big">{brier_mod_str} <span style="font-size:14px;color:var(--dim);">vs {brier_mkt_str}</span></div>
        <div class="scr-sub">Model Brier vs Kalshi Mid (Lower = Better)</div>
      </div>
    </section>

    <section class="center-bay" aria-label="Central WEATHERBOT bay">
      <div class="side-screens">
        <div class="console-screen clickable-screen" onclick="openScreen(this)" data-title="Forecast Dispersion (&sigma;)">
          <div class="scr-tag">Dispersion (&sigma;)</div>
          <div class="scr-big">{sigma:.2f}&deg;F</div>
          <div class="scr-sub">GEM + ICON Error Std Dev</div>
        </div>
        <div class="console-screen clickable-screen" onclick="openScreen(this)" data-title="Brier Delta (Model &minus; Mkt)">
          <div class="scr-tag">Brier Delta</div>
          <div class="scr-big">{brier_delta_str}</div>
          <div class="scr-sub">Negative = Model Ahead</div>
        </div>
      </div>

      <div class="brain-pedestal" aria-label="WEATHERBOT central brain">
        <div class="brain-frame">
          <svg class="brain-svg" viewBox="0 0 320 320">
            <defs>
              <radialGradient id="brainField" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.38"/>
                <stop offset="65%" stop-color="#0284c7" stop-opacity="0.10"/>
                <stop offset="100%" stop-color="#0284c7" stop-opacity="0"/>
              </radialGradient>
            </defs>
            <circle cx="160" cy="160" r="152" fill="url(#brainField)"/>
            <g class="ring-cw">
              <circle cx="160" cy="160" r="142" fill="none" stroke="#38bdf8" stroke-width="1.3" stroke-dasharray="16 9 4 9" opacity="0.7"/>
            </g>
            <g class="ring-ccw">
              <circle cx="160" cy="160" r="118" fill="none" stroke="#7dd3fc" stroke-width="1.2" stroke-dasharray="44 16" opacity="0.65"/>
            </g>
            <g class="brain-pulse">
              <circle cx="160" cy="160" r="92" fill="#061228" stroke="#38bdf8" stroke-width="2"/>
              <path d="M154 114 C132 108, 108 122, 106 142 C92 148, 90 168, 101 180 C96 198, 110 215, 130 213 C138 221, 149 221, 154 213 Z"
                    fill="rgba(56,189,248,0.18)" stroke="#38bdf8" stroke-width="2.2"/>
              <path d="M166 114 C188 108, 212 122, 214 142 C228 148, 230 168, 219 180 C224 198, 210 215, 190 213 C182 221, 171 221, 166 213 Z"
                    fill="rgba(56,189,248,0.18)" stroke="#7dd3fc" stroke-width="2.2"/>
              <line x1="160" y1="110" x2="160" y2="220" stroke="#38bdf8" stroke-width="1.5" stroke-dasharray="3 3"/>
              <circle cx="128" cy="152" r="3.5" fill="#f59e0b"/>
              <circle cx="192" cy="152" r="3.5" fill="#22c55e"/>
              <circle cx="134" cy="186" r="3.5" fill="#38bdf8"/>
              <circle cx="186" cy="186" r="3.5" fill="#7dd3fc"/>
              <text x="160" y="238" text-anchor="middle" fill="#e0f2fe" font-size="11" font-weight="800" letter-spacing="2.8">WEATHERBOT</text>
            </g>
          </svg>
        </div>
        <div class="pedestal-base"></div>
      </div>

      <div class="side-screens">
        <div class="console-screen clickable-screen" onclick="openScreen(this)" data-title="Latest Snapshot">
          <div class="scr-tag">Latest Snapshot</div>
          <div class="scr-big" style="font-size:15px;">{latest_ts}</div>
          <div class="scr-sub">Latest Logged Timestamp (UTC)</div>
        </div>
        <div class="console-screen clickable-screen" onclick="openScreen(this)" data-title="Logged Snapshot Rows">
          <div class="scr-tag">Snapshot Rows</div>
          <div class="scr-big">{len(snaps)}</div>
          <div class="scr-sub">Total Contract Snapshots Logged</div>
        </div>
      </div>
    </section>

    <section class="day-block">
      <div class="day-header">
        <div>
          <h2>TODAY &bull; {today_str}</h2>
          <div class="sub">Last updated - {today_updated}</div>
        </div>
        <div class="meta">Active Signals (&ge;6% Edge): <b>{today_signals_n}</b></div>
      </div>
      {today_cards_html}
    </section>

    {tomorrow_section_html}

    <div class="lower-split">
      <div class="section clickable-screen" onclick="openScreen(this)" data-title="Live Verification Log (Unseen Data)">
        <h3>Live Verification Log (Unseen Data)</h3>
        <div class="screen-body">{settled_html}</div>
      </div>
      <div>{paper_block}</div>
    </div>
  </div>

  <div class="modal-backdrop" id="screenModal" onclick="if (event.target === this) closeExpand()">
    <div class="modal-card">
      <div class="modal-top">
        <div class="modal-title" id="modalTitle">WEATHERBOT Screen</div>
        <button class="close-btn" type="button" onclick="closeScreen()">Close (Esc)</button>
      </div>
      <div id="modalBody"></div>
    </div>
  </div>

  <script>
    function openScreen(el) {{
      if (event && event.target.closest("button")) return;
      const title = el.getAttribute("data-title") || "WEATHERBOT Screen";
      const clone = el.cloneNode(true);
      clone.classList.remove("clickable-screen");
      clone.style.transform = "none";
      clone.style.cursor = "default";
      document.getElementById("modalTitle").innerHTML = title;
      const body = document.getElementById("modalBody");
      body.innerHTML = "";
      body.appendChild(clone);
      document.getElementById("screenModal").classList.add("open");
    }}
    function closeScreen() {{
      document.getElementById("screenModal").classList.remove("open");
    }}
    document.addEventListener("keydown", (e) => {{
      if (e.key === "Escape") closeScreen();
    }});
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
