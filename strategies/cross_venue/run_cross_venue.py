import datetime as dt
import json
import os
import re
import time
import numpy as np
import pandas as pd
import requests

KALSHI_BASE = "https://external-api.kalshi.com/trade-api/v2"
POLY_GAMMA = "https://gamma-api.polymarket.com/markets"
KALSHI_SERIES = ["KXFEDDECISION", "KXNBAGAME", "KXBTC"]
CSV_PATH = "strategies/cross_venue/data/cross_venue_snapshots.csv"
TRADES_PATH = "strategies/cross_venue/data/cross_venue_paper_trades.csv"

MIN_EDGE = 0.02
MIN_PRICE, MAX_PRICE = 0.05, 0.90

NBA_TEAMS = {
    "atlanta": "hawks", "boston": "celtics", "brooklyn": "nets", "charlotte": "hornets",
    "chicago": "bulls", "cleveland": "cavaliers", "dallas": "mavericks", "denver": "nuggets",
    "detroit": "pistons", "golden state": "warriors", "houston": "rockets", "indiana": "pacers",
    "los angeles c": "clippers", "los angeles l": "lakers", "memphis": "grizzlies", "miami": "heat",
    "milwaukee": "bucks", "minnesota": "timberwolves", "new orleans": "pelicans", "new york": "knicks",
    "oklahoma city": "thunder", "orlando": "magic", "philadelphia": "76ers", "phoenix": "suns",
    "portland": "trail blazers", "sacramento": "kings", "san antonio": "spurs", "toronto": "raptors",
    "utah": "jazz", "washington": "wizards",
}


def fnum(v):
    try:
        return float(v) if v is not None and v != "" else np.nan
    except Exception:
        return np.nan


def kalshi_fee(price: float) -> float:
    return float(np.ceil(np.round(7.0 * price * (1.0 - price), 6)) / 100.0)


def classify_topic(title: str, cat: str) -> str:
    t = f"{title} {cat}".lower()
    if any(k in t for k in ("fed", "fomc", "rate")):
        return "Fed / Rates"
    if any(k in t for k in ("btc", "bitcoin")):
        return "Bitcoin / Crypto"
    return "NBA / Sports"


def parse_event_date(event_ticker: str):
    m = re.search(r"-(\d{2}[A-Z]{3}\d{2})", event_ticker or "")
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1), "%y%b%d").date()
    except Exception:
        return None


def find_mascot(title: str):
    t = title.lower()
    for city, msc in NBA_TEAMS.items():
        if city in t or msc in t:
            return msc
    return None


def match_venues(k_rows: list, p_rows: list) -> list:
    matches = []

    p_nba = [
        p for p in p_rows
        if " vs. " in p["title"]
        and ":" not in p["title"]
        and re.match(r"^nba-[a-z]{3}-[a-z]{3}-\d{4}-\d{2}-\d{2}$", str(p.get("id", "")))
        and pd.notna(p["yes_mid"])
    ]
    nba_events = {}
    for k in k_rows:
        if k["category"] == "KXNBAGAME" and pd.notna(k["yes_mid"]):
            nba_events.setdefault(k["event_ticker"], []).append(k)

    for ev, contracts in nba_events.items():
        ev_date = parse_event_date(ev)
        mascots = {c["id"]: find_mascot(c["title"]) for c in contracts}
        team_set = {m for m in mascots.values() if m}
        if len(team_set) != 2:
            continue
        t1, t2 = sorted(team_set)

        matched_p = None
        for p in p_nba:
            parts = [x.strip().lower() for x in p["title"].split(" vs. ")]
            if len(parts) != 2:
                continue
            both_match = (t1 in parts[0] and t2 in parts[1]) or (t2 in parts[0] and t1 in parts[1])
            if not both_match:
                continue
            if ev_date and p.get("end_date"):
                try:
                    p_date = dt.date.fromisoformat(p["end_date"][:10])
                    if abs((p_date - ev_date).days) > 2:
                        continue
                except Exception:
                    pass
            matched_p = (p, parts)
            break

        if not matched_p:
            continue
        p, parts = matched_p
        for k in contracts:
            msc = mascots.get(k["id"])
            if not msc:
                continue
            p_prob = p["yes_mid"] if msc in parts[0] else (1.0 - p["yes_mid"])
            matches.append({
                "topic": "NBA", "ticker": k["id"], "kalshi_title": f"{k['title']} ({ev_date or ''})",
                "poly_title": p["title"], "kalshi_bid": k["yes_bid"], "kalshi_ask": k["yes_ask"],
                "kalshi_mid": k["yes_mid"], "poly_mid": round(p_prob, 4),
                "gap": round(p_prob - k["yes_mid"], 4),
            })

    months = ["january", "march", "april", "may", "june", "july", "september", "october", "november", "december"]
    def fed_key(text: str):
        t = text.lower()
        yr = re.search(r"\b(202\d)\b", t)
        mo = next((m for m in months if m in t), None)
        if not yr or not mo:
            return None
        if "no change" in t or "0bps" in t:
            act = "hold"
        elif ("decrease" in t or "cut" in t) and "25" in t and ">" not in t and "50" not in t:
            act = "cut25"
        elif ("increase" in t or "hike" in t) and "25" in t and ">" not in t and "50" not in t:
            act = "hike25"
        else:
            return None
        return (yr.group(1), mo, act)

    p_fed = {}
    for p in p_rows:
        if "fed" in p["title"].lower() and pd.notna(p["yes_mid"]):
            fk = fed_key(p["title"])
            if fk:
                p_fed[fk] = p
    for k in k_rows:
        if k["category"] == "KXFEDDECISION" and pd.notna(k["yes_mid"]):
            fk = fed_key(k["title"])
            if fk and fk in p_fed:
                p = p_fed[fk]
                matches.append({
                    "topic": "Fed", "ticker": k["id"], "kalshi_title": k["title"],
                    "poly_title": p["title"], "kalshi_bid": k["yes_bid"], "kalshi_ask": k["yes_ask"],
                    "kalshi_mid": k["yes_mid"], "poly_mid": round(p["yes_mid"], 4),
                    "gap": round(p["yes_mid"] - k["yes_mid"], 4),
                })
    return matches


def settle_trades(trades: pd.DataFrame, latest_k_mid: dict) -> pd.DataFrame:
    if trades.empty:
        return trades
    for idx, r in trades.iterrows():
        if r["status"] != "OPEN":
            continue
        tkr = r["ticker"]
        if tkr in latest_k_mid and pd.notna(latest_k_mid[tkr]):
            mid = latest_k_mid[tkr]
            cur_val = mid if r["side"] == "YES" else (1.0 - mid)
            trades.at[idx, "current_mid"] = round(cur_val, 4)
            trades.at[idx, "mtm_pnl"] = round(cur_val - float(r["entry_cost"]), 4)
        try:
            res = requests.get(f"{KALSHI_BASE}/markets/{tkr}", timeout=10)
            if res.status_code == 200:
                m = res.json().get("market", {})
                result = m.get("result")
                if result in ("yes", "no"):
                    won = int((result == "yes" and r["side"] == "YES") or (result == "no" and r["side"] == "NO"))
                    trades.at[idx, "status"] = "SETTLED"
                    trades.at[idx, "won"] = won
                    trades.at[idx, "pnl"] = round(won - float(r["entry_cost"]), 4)
                    trades.at[idx, "mtm_pnl"] = trades.at[idx, "pnl"]
            time.sleep(0.08)
        except Exception:
            pass
    return trades


def main():
    os.makedirs("strategies/cross_venue/data", exist_ok=True)
    os.makedirs("markets", exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    k_rows, p_rows = [], []

    for s in KALSHI_SERIES:
        try:
            r = requests.get(f"{KALSHI_BASE}/markets", params={"series_ticker": s, "status": "open", "limit": 100}, timeout=20)
            if r.status_code != 200:
                continue
            for m in r.json().get("markets", []):
                yb = fnum(m.get("yes_bid_dollars"))
                ya = fnum(m.get("yes_ask_dollars"))
                mid = 0.5 * (yb + ya) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan
                k_rows.append({
                    "snapshot_utc": now_utc, "venue": "Kalshi", "category": s,
                    "event_ticker": m.get("event_ticker", ""),
                    "id": m.get("ticker", ""), "title": m.get("title", ""),
                    "yes_bid": yb, "yes_ask": ya, "yes_mid": mid,
                    "spread": (ya - yb) if (pd.notna(yb) and pd.notna(ya) and ya > 0) else np.nan,
                    "volume_24h": fnum(m.get("volume_24h_fp") or m.get("volume_24h")) or 0.0,
                    "end_date": str(m.get("close_time", ""))[:10],
                })
        except Exception as e:
            print(f"  [Cross-Venue Kalshi WARN] {s}: {e}")
        time.sleep(0.12)

    try:
        r = requests.get(POLY_GAMMA, params={"active": "true", "closed": "false", "limit": 150, "order": "volume24hr", "ascending": "false"}, timeout=20)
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
                    p_rows.append({
                        "snapshot_utc": now_utc, "venue": "Polymarket", "category": "POLY_OVERLAP",
                        "event_ticker": "",
                        "id": m.get("slug", "")[:40], "title": q,
                        "yes_bid": np.nan, "yes_ask": np.nan, "yes_mid": mid,
                        "spread": fnum(m.get("spread")),
                        "volume_24h": fnum(m.get("volume24hr")) or 0.0,
                        "end_date": str(m.get("endDate", ""))[:10],
                    })
    except Exception as e:
        print(f"  [Cross-Venue Poly WARN] {e}")

    snap = pd.DataFrame(k_rows + p_rows)
    if not snap.empty:
        if os.path.exists(CSV_PATH):
            old = pd.read_csv(CSV_PATH)
            full = pd.concat([old, snap], ignore_index=True).drop_duplicates(subset=["snapshot_utc", "venue", "id"])
        else:
            full = snap
        full.to_csv(CSV_PATH, index=False)
    else:
        full = pd.read_csv(CSV_PATH) if os.path.exists(CSV_PATH) else pd.DataFrame()

    matches = match_venues(k_rows, p_rows)
    matches.sort(key=lambda x: abs(x["gap"]), reverse=True)

    tcols = ["opened_utc", "topic", "ticker", "kalshi_title", "side", "poly_prob", "entry_cost", "edge", "current_mid", "mtm_pnl", "status", "won", "pnl"]
    trades = pd.read_csv(TRADES_PATH) if os.path.exists(TRADES_PATH) else pd.DataFrame(columns=tcols)
    latest_k_mid = {k["id"]: k["yes_mid"] for k in k_rows}
    trades = settle_trades(trades, latest_k_mid)

    existing = set(trades["ticker"].astype(str)) if not trades.empty else set()
    existing_nba_events = {
        "-".join(str(t).split("-")[:-1])
        for t in trades.loc[trades["topic"] == "NBA", "ticker"].astype(str)
    } if not trades.empty else set()
    new_trades = []
    for m in matches:
        ev_key = "-".join(str(m["ticker"]).split("-")[:-1])
        if m["ticker"] in existing:
            continue
        if m["topic"] == "NBA" and ev_key in existing_nba_events:
            continue
        yb, ya, pm = m["kalshi_bid"], m["kalshi_ask"], m["poly_mid"]
        if pd.isna(yb) or pd.isna(ya) or pd.isna(pm):
            continue
        for side, ask_p, oracle_p in [("YES", ya, pm), ("NO", round(1.0 - yb, 4), round(1.0 - pm, 4))]:
            if MIN_PRICE <= ask_p <= MAX_PRICE:
                cost = round(ask_p + kalshi_fee(ask_p), 4)
                edge = round(oracle_p - cost, 4)
                if edge >= MIN_EDGE:
                    cur_val = m["kalshi_mid"] if side == "YES" else (1.0 - m["kalshi_mid"])
                    new_trades.append({
                        "opened_utc": now_utc, "topic": m["topic"], "ticker": m["ticker"],
                        "kalshi_title": m["kalshi_title"][:55], "side": side, "poly_prob": oracle_p,
                        "entry_cost": cost, "edge": edge, "current_mid": round(cur_val, 4),
                        "mtm_pnl": round(cur_val - cost, 4), "status": "OPEN", "won": np.nan, "pnl": np.nan,
                    })
                    existing.add(m["ticker"])
                    if m["topic"] == "NBA":
                        existing_nba_events.add(ev_key)
                    break

    if new_trades:
        trades = pd.concat([trades, pd.DataFrame(new_trades)], ignore_index=True)
    trades.to_csv(TRADES_PATH, index=False)

    latest = full[full["snapshot_utc"] == full["snapshot_utc"].max()].copy() if not full.empty else pd.DataFrame()
    if not latest.empty:
        latest["topic"] = [classify_topic(r.title, r.category) for r in latest.itertuples()]

    open_n = int((trades["status"] == "OPEN").sum()) if not trades.empty else 0
    settled_df = trades[trades["status"] == "SETTLED"] if not trades.empty else pd.DataFrame()
    wins = int(settled_df["won"].sum()) if not settled_df.empty else 0
    settled_n = len(settled_df)
    mtm_total = float(trades["mtm_pnl"].fillna(0).sum()) if not trades.empty else 0.0
    realized = float(settled_df["pnl"].fillna(0).sum()) if not settled_df.empty else 0.0

    summary = {
        "id": "cross_venue",
        "name": "Cross-Venue Oracle",
        "subtitle": "Kalshi vs. Polymarket • Lag Engine",
        "status": "PAPER LIVE",
        "status_color": "#a855f7",
        "metrics": [
            {"label": "Matched Pairs", "value": str(len(matches))},
            {"label": "Open / Settled", "value": f"{open_n} / {settled_n}"},
            {"label": "Record", "value": f"{wins}W-{settled_n - wins}L"},
            {"label": "MTM / Realized", "value": f"${mtm_total:+.2f} / ${realized:+.2f}"},
        ],
        "last_updated": now_utc,
        "detail_url": "markets/cross_venue.html",
    }
    with open("strategies/cross_venue/summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    match_rows = ""
    for m in matches[:25]:
        gcol = "#22c55e" if abs(m["gap"]) >= 0.03 else "#94a3b8"
        match_rows += (
            f"<tr><td><b>{m['topic']}</b></td><td>{m['kalshi_title'][:42]}</td><td>{m['poly_title'][:36]}</td>"
            f"<td>{m['kalshi_mid']*100:.1f}¢</td><td>{m['poly_mid']*100:.1f}¢</td>"
            f"<td style='color:{gcol};font-weight:700'>{m['gap']*100:+.1f}¢</td></tr>\n"
        )
    if not match_rows:
        match_rows = "<tr><td colspan='6' style='color:#64748b'>No exact Fed/NBA pair overlap found in current snapshot.</td></tr>"

    trade_rows = ""
    if not trades.empty:
        for r in trades.sort_values("opened_utc", ascending=False).head(30).itertuples():
            pcol = "#22c55e" if (pd.notna(r.mtm_pnl) and r.mtm_pnl >= 0) else "#ef4444"
            st_col = "#c084fc" if r.status == "OPEN" else "#22c55e"
            trade_rows += (
                f"<tr><td>{r.topic}</td><td>{r.kalshi_title[:45]}</td><td><b>{r.side}</b></td>"
                f"<td>{r.poly_prob*100:.1f}¢</td><td>{r.entry_cost*100:.1f}¢</td>"
                f"<td style='color:{pcol};font-weight:700'>${r.mtm_pnl:+.3f}</td>"
                f"<td style='color:{st_col};font-weight:700'>{r.status}</td></tr>\n"
            )
    else:
        trade_rows = "<tr><td colspan='7' style='color:#64748b'>No lag signals triggered yet (requires &ge;2¢ net edge after Kalshi taker fee).</td></tr>"

    tape_rows = ""
    if not latest.empty:
        for r in latest.sort_values("volume_24h", ascending=False).head(45).itertuples():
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
  .kpi .v {{ font-size:22px; font-weight:800; color:#c084fc; margin-top:4px; }}
  .panels {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; margin-bottom:18px; }}
  .panel {{ background:rgba(10,18,36,0.86); border:1px solid rgba(168,85,247,0.3); border-radius:14px; padding:16px; cursor:pointer; transition:border-color .18s, box-shadow .18s; overflow:auto; max-height:390px; }}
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
  <div class="kpi"><div class="k">Matched Pairs</div><div class="v">{len(matches)}</div></div>
  <div class="kpi"><div class="k">Open / Settled Trades</div><div class="v">{open_n} / {settled_n}</div></div>
  <div class="kpi"><div class="k">Paper Record</div><div class="v">{wins}W-{settled_n - wins}L</div></div>
  <div class="kpi"><div class="k">MTM / Realized P&amp;L</div><div class="v">${mtm_total:+.2f} / ${realized:+.2f}</div></div>
</div>
<div class="panels">
  <div class="panel" onclick="openScreen(this)" data-title="Matched Kalshi vs. Polymarket Pairs (Sorted by Price Gap)">
    <div class="phead"><h3>Matched Pair Divergences</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Topic</th><th>Kalshi</th><th>Polymarket</th><th>K Mid</th><th>P Mid</th><th>Gap</th></tr></thead><tbody>{match_rows}</tbody></table>
  </div>
  <div class="panel" onclick="openScreen(this)" data-title="Cross-Venue Lag Paper-Trade Ledger (1-Lot Net After Fees)">
    <div class="phead"><h3>Lag Paper-Trade Ledger</h3><span>CLICK TO EXPAND</span></div>
    <table><thead><tr><th>Topic</th><th>Kalshi Contract</th><th>Side</th><th>Poly</th><th>Entry</th><th>MTM P&amp;L</th><th>Status</th></tr></thead><tbody>{trade_rows}</tbody></table>
  </div>
  <div class="panel full" onclick="openScreen(this)" data-title="Live Cross-Venue Tape (Top 45 by 24h Volume)">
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
    print(f"Track 3 (Cross-Venue): {len(matches)} exact pairs | {len(new_trades)} new trades | Total trades: {len(trades)}")
    for m in matches[:10]:
        print(f"  [{m['topic']}] {m['kalshi_title'][:38]:38s} | K={m['kalshi_mid']:.3f} vs P={m['poly_mid']:.3f} | gap={m['gap']:+.3f}")


if __name__ == "__main__":
    main()
