import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, f"{ROOT}/research", f"{ROOT}/strategies/favourites"]
import hourly
import run_favourites as F

NOW = hourly.ts("2026-12-23T22:00:00Z")


def mk(ticker, bid, ask, event="KXNBAGAME-G1", size="500", **kw):
    return dict(ticker=ticker, event_ticker=event, yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), yes_ask_size_fp=size, yes_bid_size_fp=size,
                close_time="2026-12-26T01:00:00Z", occurrence_datetime="2026-12-24T04:00:00Z", latest_expiration_time="2026-12-26T01:00:00Z", **kw)


def pick(*ms, now=NOW):
    return [(m["ticker"], side, price) for m, side, price, _ in F.candidates(ms, {"KXNBAGAME": {}}, now)]


def test_buys_either_side_and_only_the_tightest_per_game():
    assert pick(mk("KXNBAGAME-A", .92, .94), mk("KXNBAGAME-B", .05, .06)) == [("KXNBAGAME-B", "NO", .95)]


def test_skips_wide_thin_empty_and_ordinary_prices():
    assert pick(mk("KXNBAGAME-A", .85, .93)) == []
    assert pick(mk("KXNBAGAME-A", .92, .94, size="3")) == []
    assert pick(mk("KXNBAGAME-A", 0, .94)) == []
    assert pick(mk("KXNBAGAME-A", .60, .61)) == []
    assert pick(mk("KXSOMETHING-A", .92, .94)) == []


def test_only_games_about_to_start():
    a = mk("KXNBAGAME-A", .92, .94)
    assert pick(a, now=hourly.ts("2026-12-24T01:30:00Z")) == []  # already started at 01:00
    assert pick(a, now=hourly.ts("2026-12-23T12:00:00Z")) == []  # 13 hours away
