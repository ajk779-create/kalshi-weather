"""Settled Kalshi markets since early November, all categories, with hourly quotes before the cutoff.

    python3 research/all_kalshi.py OUT_DIR HOURS CAP SERIES_JSON

Markets are listed by closing time instead of by series, which covers all ~22,000 series cheaply.
Days are visited in a shuffled order and finished one at a time, so a partial download is still a
fair sample. CAP limits sports and everything else separately, by drawing whole events at random.
Hourly crypto and commodity ladders close exactly on the hour, thousands at a time. Only the
04:00, 05:00, 21:00 and 22:00 UTC closes are kept, which is where the daily versions settle.
"""
import datetime as dt
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K
from hourly import cutoff, ts

FIRST, LAST = dt.date(2026, 11, 2), dt.date(2026, 12, 22)
KEEP = ["ticker", "event_ticker", "open_time", "close_time", "occurrence_datetime", "latest_expiration_time", "result",
        "volume_fp", "strike_type", "floor_strike", "cap_strike", "title", "yes_sub_title"]


def days():
    d = [FIRST + dt.timedelta(i) for i in range((LAST - FIRST).days + 1)]
    random.Random(5).shuffle(d)
    return d


def save(df, path):
    df.to_pickle(path + ".tmp")
    os.replace(path + ".tmp", path)


def list_day(out, day):
    path = f"{out}/list_{day}.pkl"
    if os.path.exists(path):
        return
    a = ts(f"{day}T00:00:00Z")
    spans = [(a + h * 3600 + 1, a + h * 3600 + 3599) for h in range(24)] + [(a + h * 3600, a + h * 3600) for h in (4, 5, 21, 22)]
    with ThreadPoolExecutor(3) as ex:
        got = ex.map(lambda w: K.paged("/markets", "markets", {"status": "settled", "limit": 1000, "mve_filter": "exclude",
                                                               "min_close_ts": w[0], "max_close_ts": w[1]}), spans)
        ms = [m for g in got for m in g]
    save(pd.DataFrame([{k: m.get(k) for k in KEEP} for m in ms], columns=KEEP), path)
    print(day, "listed", len(ms), flush=True)


def quotes_day(out, day, hours, cap, cats):
    path = f"{out}/quotes_{day}.pkl"
    if os.path.exists(path) or not os.path.exists(f"{out}/list_{day}.pkl"):
        return
    m = pd.read_pickle(f"{out}/list_{day}.pkl")
    m = m[m.result.isin(["yes", "no"]) & m.latest_expiration_time.notna()].drop_duplicates("ticker").copy()
    m["series"] = m.ticker.str.split("-").str[0]
    for c in ("category", "fee_type", "mult", "freq"):
        m[c] = m.series.map(lambda s: cats.get(s, {}).get(c))
    m = m[m.category.notna() & (m.category != "Exotics")]
    m["cut"] = [cutoff(r, r["category"] == "Sports") for r in m.to_dict("records")]
    m = m[m.open_time.map(ts) < m.cut - 2 * 3600]
    picked = []
    for _, g in m.groupby(m.category == "Sports"):
        ev = g.event_ticker.drop_duplicates().sample(frac=1, random_state=7)
        size = g.groupby("event_ticker").size().reindex(ev).cumsum()
        picked.append(g[g.event_ticker.isin(size[size <= cap].index)])
    m = pd.concat(picked)
    out_rows, parts = [], []
    for _, g in m.sort_values("cut").groupby(m.cut // 21600):  # similar cutoffs share one time window
        parts += [g.iloc[i:i + 100] for i in range(0, len(g), 100)]

    def one(g):
        info = g.set_index("ticker").to_dict("index")
        d = K.get("/markets/candlesticks", {"market_tickers": ",".join(info), "start_ts": int(g.cut.min()) - hours * 3600,
                                            "end_ts": int(g.cut.max()), "period_interval": 60})
        rows = []
        for x in d["markets"]:
            i = info.get(x["market_ticker"])
            for c in x["candlesticks"] if i else []:
                if i["cut"] - hours * 3600 <= c["end_period_ts"] <= i["cut"]:
                    p = c.get("price") or {}
                    rows.append((i["series"], i["category"], i["fee_type"], float(i["mult"] or 1), i["event_ticker"], x["market_ticker"], i["cut"],
                                 c["end_period_ts"], K.num(c["yes_bid"]["close_dollars"]), K.num(c["yes_ask"]["close_dollars"]),
                                 K.num(p.get("high_dollars")), K.num(p.get("low_dollars")), K.num(c.get("volume_fp")), int(i["result"] == "yes"),
                                 (i["title"] or "")[:80], (i["yes_sub_title"] or "")[:50]))
        return rows
    with ThreadPoolExecutor(3) as ex:
        for r in ex.map(one, parts):
            out_rows += r
    from hourly import COLS
    save(pd.DataFrame(out_rows, columns=COLS), path)
    print(day, "markets", len(m), "requests", len(parts), "rows", len(out_rows), flush=True)


def main():
    out, hours, cap, listing = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    os.makedirs(out, exist_ok=True)
    cats = {s["ticker"]: dict(category=s["category"], fee_type=s["fee_type"], mult=s["fee_multiplier"], freq=s.get("frequency"))
            for s in json.load(open(listing))["series"]}
    for d in days():
        try:
            list_day(out, d)
            quotes_day(out, d, hours, cap, cats)
        except K.KalshiError as e:
            print("FAILED", d, e, flush=True)


if __name__ == "__main__":
    main()
