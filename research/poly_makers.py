"""What resting orders really earned on Polymarket, from public trades. Makers pay no fee there.

Markets are drawn at random from the settled sample, then every trade before the game (or the
scheduled end) is scored from the maker's side. Each market counts through its event average.

    python3 research/poly_makers.py POLY_DIR OUT.pkl N_MARKETS
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

from calibration import event_t, load

SPLIT = pd.Timestamp("2026-10-20").timestamp()
PAGES = 5


def get(url, params):
    for i in range(6):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code not in (408, 425, 429, 500, 502, 503, 504):
                raise SystemExit(f"{url} refused the request: {r.status_code} {r.text[:200]}")
        except (requests.RequestException, ValueError):
            pass
        time.sleep(0.7 * 2**i)
    return None


def trades(r):
    m = get("https://gamma-api.polymarket.com/markets", {"id": r.id, "closed": "true"})
    if not m:
        return []
    cut = r.game if r.game == r.game and r.game else r.sched
    t, cursor = [], None
    for _ in range(PAGES):  # newest first, so keep going until the page reaches back before the game
        q = {"condition": m[0]["conditionId"], "limit": 1000, "taker_only": "true"}
        d = get("https://data-api.polymarket.com/v2/trades", dict(q, cursor=cursor) if cursor else q)
        if not d or not d["data"]:
            break
        t += d["data"]
        cursor = d["pagination"].get("next_cursor")
        if not cursor:
            break
    out = []
    for x in t:
        # turn every trade into the first outcome's price and the taker's direction on it
        first = x["outcome_index"] == 0
        p, buys = (x["price"], x["side"] == "BUY") if first else (1 - x["price"], x["side"] == "SELL")
        out.append((r.tag, r.event, r.id, x["timestamp"], cut, p, buys, float(x["size"]), r.y, r.close, bool(cursor)))
    return out


def main():
    src, out, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
    d = load(src).drop_duplicates("id")
    d = d[d.vol > 0]
    pick = d.groupby("tag", group_keys=False).sample(frac=1, random_state=3).groupby("tag").head(n // d.tag.nunique())
    rows = []
    with ThreadPoolExecutor(6) as ex:
        for i, r in enumerate(ex.map(trades, pick.itertuples()), 1):
            rows += r
            if i % 250 == 0:
                print(i, "of", len(pick), "markets,", len(rows), "trades", flush=True)
    t = pd.DataFrame(rows, columns=["tag", "event", "id", "t", "cut", "p", "buys", "size", "y", "close", "truncated"])
    t.to_pickle(out)
    print(len(pick), "markets", len(t), "trades", t.event.nunique(), "events")


def report(path):
    t = pd.read_pickle(path)
    t = t[(t.t < t.cut) & t.p.between(.01, .99)]
    t["price"] = np.where(t.buys, 1 - t.p, t.p)  # what the maker paid for its side
    t["pnl"] = np.where(t.buys, t.p - t.y, t.y - t.p)
    t["band"] = pd.cut(t.price, [0, .12, .3, .5, .7, .88, 1])

    def line(name, g):
        if g.event.nunique() >= 40:
            m, s, e = event_t(g.pnl, g.event)
            print(f"{name:42s} maker {m:+.4f} t={s:+.2f} events {e:5d} trades {len(g):6d} halves {g[g.close < SPLIT].pnl.mean():+.3f} {g[g.close >= SPLIT].pnl.mean():+.3f}")
    line("all", t)
    for b, g in t.groupby("band", observed=True):
        line(f"price {b}", g)
    fav = t[t.price.between(.88, .98)]
    line("favourites 88-98c", fav)
    one = fav.sort_values("t").drop_duplicates("id")
    line("favourites, first fill per market", one)
    for k, g in t.groupby("tag"):
        line(k, g)
        line(f"  {k} favourites", g[g.price.between(.88, .98)])


if __name__ == "__main__":
    main()
    report(sys.argv[2])
