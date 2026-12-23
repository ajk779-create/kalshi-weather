"""Pair Kalshi contracts with the identical Polymarket contract, by ID and never by name."""
import datetime as dt
import json
import re

import requests

GAMMA = "https://gamma-api.polymarket.com"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
SPORTS = {"KXNBAGAME": "nba"}


class PolyError(RuntimeError):
    pass


def poly_get(path, params):
    try:
        r = requests.get(GAMMA + path, params=params, timeout=25)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        raise PolyError(f"GET {path} {params}: {e}") from e


def game_slug(event_ticker: str) -> str | None:
    """KXNBAGAME-26DEC27UTASAC -> nba-uta-sac-2026-12-27 (both venues list the away team first)."""
    m = re.fullmatch(r"(KX[A-Z]+GAME)-(\d{2}[A-Z]{3}\d{2})([A-Z]{3})([A-Z]{3})", event_ticker)
    if not m or m.group(1) not in SPORTS:
        return None
    day = dt.datetime.strptime(m.group(2), "%y%b%d").date()
    return f"{SPORTS[m.group(1)]}-{m.group(3)}-{m.group(4)}-{day}".lower()


def fed_key(text: str):
    """(year, month, action) for a Fed-decision contract on either venue, or None if it is not a 0/25bp one."""
    t = text.lower().replace(" bps", "bps").replace("basis points", "bps")
    year = re.search(r"\b(20\d\d)\b", t)
    month = re.search(r"\b(" + "|".join(MONTHS) + r")\b", t)
    if not (year and month):
        return None
    size = re.search(r"(>?)\s*\b(\d+)(\+?)\s*bps", t)
    if "no change" in t or (size and size.group(2) == "0"):
        act = "hold"
    elif size and size.group(2) == "25" and not size.group(1) and not size.group(3):
        if re.search(r"\b(cut|decrease)", t):
            act = "cut25"
        elif re.search(r"\b(hike|increase)", t):
            act = "hike25"
        else:
            return None
    else:
        return None
    return year.group(1), month.group(1), act


def book(pm: dict) -> tuple[float, float] | None:
    """Polymarket's live bid/ask for the first outcome. Both sides must exist."""
    b, a = pm.get("bestBid"), pm.get("bestAsk")
    if b is None or a is None or not 0 < b < a < 1 or pm.get("closed") or not pm.get("acceptingOrders", True):
        return None
    return float(b), float(a)


def flip(bk):
    return round(1 - bk[1], 4), round(1 - bk[0], 4)


def pair_game(contracts: list, pm: dict, now: dt.datetime) -> list:
    """Contracts of one Kalshi game against one Polymarket moneyline. Skips games already under way."""
    bk = book(pm)
    start = pm.get("gameStartTime")
    if not bk or not start:
        return []
    tip = dt.datetime.fromisoformat(re.sub(r"\+00$", "+00:00", start.replace("Z", "+00:00")))
    if tip.tzinfo is None:
        tip = tip.replace(tzinfo=dt.timezone.utc)
    if tip <= now:
        return []
    away, home = pm["slug"].split("-")[1:3]
    if len(json.loads(pm["outcomes"])) != 2:
        return []
    out = []
    for k in contracts:
        team = k["ticker"].rsplit("-", 1)[1].lower()
        if team in (away, home):
            b, a = bk if team == away else flip(bk)
            out.append(dict(topic="NBA", market=k, poly_title=pm["question"], poly_bid=b, poly_ask=a, starts=tip.isoformat()))
    return out


def pair_fed(kalshi: list, poly: list) -> list:
    by_key = {}
    for pm in poly:
        key, bk = fed_key(pm["question"]), book(pm)
        if key and bk:
            by_key[key] = (pm, bk)
    out = []
    for k in kalshi:
        hit = by_key.get(fed_key(k["title"]))
        if hit:
            out.append(dict(topic="Fed", market=k, poly_title=hit[0]["question"], poly_bid=hit[1][0], poly_ask=hit[1][1], starts=""))
    return out
