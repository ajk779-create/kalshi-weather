"""Download 12-hourly prices for settled Polymarket markets, sampled evenly by category and week.

Events are picked at random. Picking by volume would be a trap: upsets attract extra trading,
so a high-volume sample makes underdogs look better than they were.

    python3 research/scan_poly.py OUT_DIR [EVENTS_PER_WEEK] [--reverse]

--reverse starts from the last tag, so two workers can meet in the middle.
"""
import datetime as dt
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests

G = "https://gamma-api.polymarket.com/events"
H = "https://data-api.polymarket.com/v2/prices-history"


def get(url, params):
    for i in range(6):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (400, 404, 422):
                return None
        except (requests.RequestException, ValueError):
            pass
        time.sleep(0.7 * 2**i)
    return None


def epoch(s):
    """Unix seconds from any of the API's UTC timestamp spellings."""
    d = dt.datetime.strptime(s.replace("T", " ")[:19], "%Y-%m-%d %H:%M:%S")
    return int(d.replace(tzinfo=dt.timezone.utc).timestamp())


TAGS = ["nba", "nfl", "nhl", "ncaa-basketball", "cfb", "epl", "soccer", "tennis", "esports", "mlb", "ufc", "golf", "cricket", "weather",
        "mentions", "pop-culture", "movies", "economy", "politics", "geopolitics", "finance", "multi-strikes", "tech"]


def history(job):
    tag, ev, m = job
    try:
        px = [float(x) for x in json.loads(m["outcomePrices"])]
        if sorted(px) != [0.0, 1.0]:
            return []
        h = get(H, {"token_id": json.loads(m["clobTokenIds"])[0], "interval": "max", "bucketSeconds": 43200})
        end = epoch(m.get("closedTime") or m["endDate"])
        game = epoch(m["gameStartTime"]) if m.get("gameStartTime") else None
        return [dict(tag=tag, id=m["id"], slug=m["slug"], q=m["question"][:110], event=ev["slug"], series=ev.get("seriesSlug") or "",
                     fee=m.get("feeType") or "none", smt=m.get("sportsMarketType") or "", vol=float(m.get("volumeNum") or 0), game=game, close=end,
                     sched=epoch(m["endDate"]), out=json.loads(m["outcomes"])[0], t=p["timestamp"], p=p["price"], y=int(px[0] == 1))
                for p in (h or {}).get("data", []) if p["timestamp"] < end - 60]
    except (KeyError, TypeError, ValueError, IndexError):
        return []


def main():
    out, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 40
    os.makedirs(out, exist_ok=True)
    rng = random.Random(0)
    first = dt.date(2026, 8, 15)
    with ThreadPoolExecutor(6) as ex:
        for tag in TAGS[::-1] if "--reverse" in sys.argv else TAGS:
            path = f"{out}/{tag}.json"
            if os.path.exists(path):
                continue
            rows, markets = [], 0
            for w in range(18):
                a, b = first + dt.timedelta(7 * w), first + dt.timedelta(7 * w + 7)
                evs = []
                for pg in range(5):
                    d = get(G, dict(closed="true", tag_slug=tag, limit=100, offset=pg * 100, order="id", ascending="true",
                                    end_date_min=str(a), end_date_max=str(b)))
                    d = d if isinstance(d, list) else []
                    evs += d
                    if len(d) < 100:
                        break
                jobs = []
                for ev in rng.sample(evs, min(n, len(evs))):
                    ms = ev.get("markets") or []
                    jobs += [(tag, ev, m) for m in rng.sample(ms, min(12, len(ms)))]
                markets += len(jobs)
                rows += [r for h in ex.map(history, jobs) for r in h]
            if markets and not rows:
                raise SystemExit(f"{tag}: {markets} markets but no price history")
            json.dump(rows, open(path, "w"))
            print(tag, markets, len(rows), flush=True)


if __name__ == "__main__":
    main()
