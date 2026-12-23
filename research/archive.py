"""Hourly bid/ask for every settled market in one or more series.

    python3 research/archive.py OUT_DIR HOURS_BEFORE_CLOSE [--old] SERIES [SERIES ...]

--old also walks Kalshi's archive (before early November), one slow request per market.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

from brain import kalshi as K


def ts(s):
    return int(pd.Timestamp(s).timestamp())


def row(m, c, close):
    def last(k):
        d = c.get(k) or {}
        return K.num(d.get("close_dollars", d.get("close")))
    return dict(series=m["ticker"].split("-")[0], event=m["event_ticker"], ticker=m["ticker"], kind=m.get("strike_type"),
                strike=m.get("floor_strike"), cap=m.get("cap_strike"), open=ts(m["open_time"]), close=close, t=c["end_period_ts"],
                bid=last("yes_bid"), ask=last("yes_ask"), vol=K.num(c.get("volume_fp", c.get("volume"))),
                y=int(m["result"] == "yes"), value=m.get("expiration_value"), sub=m.get("yes_sub_title"))


def fetch(series, hours, old):
    good = lambda ms: [m for m in ms if m.get("result") in ("yes", "no")]
    live, rows = good(K.markets(series, "settled")), []
    events = {}
    for m in live:
        events.setdefault((m["event_ticker"], ts(m["close_time"])), {})[m["ticker"]] = m
    for (_, close), ms in events.items():
        for i in range(0, len(ms), 90):
            part = list(ms)[i:i + 90]
            d = K.get("/markets/candlesticks", {"market_tickers": ",".join(part), "start_ts": close - hours * 3600, "end_ts": close, "period_interval": 60})
            rows += [row(ms[x["market_ticker"]], c, close) for x in d["markets"] if x["market_ticker"] in ms for c in x["candlesticks"]]
    n_old = 0
    if old:
        seen = {m["ticker"] for m in live}
        for m in good(K.paged("/historical/markets", "markets", {"series_ticker": series, "limit": 1000})):
            if m["ticker"] in seen:
                continue
            close = ts(m["close_time"])
            d = K.get(f"/historical/markets/{m['ticker']}/candlesticks", {"start_ts": close - hours * 3600, "end_ts": close, "period_interval": 60}, missing_ok=True)
            rows += [row(m, c, close) for c in (d or {}).get("candlesticks", [])]
            n_old += 1
    return rows, len(live), n_old


def main():
    out, hours, rest = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    old = "--old" in rest
    os.makedirs(out, exist_ok=True)
    for s in (x for x in rest if x != "--old"):
        path = f"{out}/{s}.json"
        if os.path.exists(path):
            continue
        try:
            rows, a, b = fetch(s, hours, old)
        except K.KalshiError as e:
            print("FAILED", s, e, flush=True)
            continue
        json.dump(rows, open(path, "w"))
        print(s, a, "recent", b, "archived", len(rows), "rows", flush=True)


if __name__ == "__main__":
    main()
