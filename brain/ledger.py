"""One paper-trade ledger for every strategy, scored the way a real account would be.

Life of a row
  RESTING   a maker order that no public trade has gone through yet. Worth nothing.
  OPEN      a position we would really hold. Marked at the price we could sell at (the bid).
  SETTLED   resolved by Kalshi. `pnl` is net of the entry fee.
  UNFILLED  a maker order whose market closed first. Never counted in P&L.
  VOID      a trade opened by a bug, kept for the record and never counted.
"""
import datetime as dt
import os

import pandas as pd

from . import fees
from . import kalshi as K

COLS = ["opened_utc", "strategy", "series", "event", "ticker", "title", "side", "kind", "price", "fee",
        "fair", "status", "filled_utc", "mark", "mtm_pnl", "won", "pnl", "note"]
TEXT = ["opened_utc", "strategy", "series", "event", "ticker", "title", "side", "kind", "status", "filled_utc", "note"]


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=COLS)
    df = df.reindex(columns=COLS)
    for c in COLS:
        df[c] = df[c].astype(object).where(df[c].notna(), "") if c in TEXT else pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def add(df: pd.DataFrame, rows: list) -> pd.DataFrame:
    if not rows:
        return df
    new = pd.DataFrame(rows).reindex(columns=COLS)
    return new if df.empty else pd.concat([df, new], ignore_index=True)


def taker_row(strategy, m, side, price, fair, mult=1.0, note="") -> dict:
    t = now()
    return dict(opened_utc=t, strategy=strategy, series=m["ticker"].split("-")[0], event=m["event_ticker"], ticker=m["ticker"],
                title=(m.get("title") or "")[:90], side=side, kind="taker", price=round(price, 4),
                fee=fees.taker_fee(price, multiplier=mult), fair=round(fair, 4), status="OPEN", filled_utc=t, note=note)


def fill_time(side: str, price: float, trades: list) -> str | None:
    """When a resting order would certainly have filled: the first trade at a strictly worse price.

    A trade exactly at our price may have filled someone ahead of us in the queue, so it does not count.
    """
    limit = price if side == "YES" else 1 - price
    hits = [t["created_time"] for t in trades
            if (K.num(t["yes_price_dollars"]) < limit - 1e-9 if side == "YES" else K.num(t["yes_price_dollars"]) > limit + 1e-9)]
    return min(hits) if hits else None


def sell_price(side: str, q: dict) -> float:
    """What the position fetches right now. An empty side of the book means nobody is buying."""
    p = q["yes_bid"] if side == "YES" else 1 - q["yes_ask"]
    return p if p == p else 0.0


def update(df: pd.DataFrame, market=K.market, trades=K.trades) -> tuple[pd.DataFrame, list]:
    """Check fills, marks and settlements for live rows. Returns (ledger, errors)."""
    errors = []
    for i, r in df[df.status.isin(["RESTING", "OPEN"])].iterrows():
        try:
            m = market(r.ticker)
            if m is None:
                raise K.KalshiError("market not found")
            status = r.status
            if status == "RESTING":
                t = fill_time(r.side, r.price, trades(r.ticker, int(pd.Timestamp(r.opened_utc).timestamp())))
                if t:
                    status, df.at[i, "filled_utc"] = "OPEN", t
        except K.KalshiError as e:
            errors.append(f"{r.ticker}: {e}")
            continue
        result = m.get("result")
        value = K.num(m.get("settlement_value_dollars"))
        done = result in ("yes", "no") or (m.get("status") in ("finalized", "settled") and value == value)
        if status == "RESTING":
            if done or m.get("status") not in ("active", "open", "initialized", "inactive"):
                df.at[i, "status"] = "UNFILLED"
            continue
        df.at[i, "status"] = "OPEN"
        if done:
            yes = value if value == value else float(result == "yes")  # scalar results pay part of $1
            payout = yes if r.side == "YES" else 1 - yes
            pnl = round(payout - r.price - r.fee, 4)
            df.at[i, "status"], df.at[i, "won"] = "SETTLED", float(payout > 0.5)
            df.at[i, "mark"], df.at[i, "pnl"], df.at[i, "mtm_pnl"] = payout, pnl, pnl
        elif m.get("status") in ("active", "open"):
            mark = sell_price(r.side, K.quote(m))
            df.at[i, "mark"], df.at[i, "mtm_pnl"] = round(mark, 4), round(mark - r.price - r.fee, 4)
    return df, errors


def stats(df: pd.DataFrame) -> dict:
    s = df[df.status == "SETTLED"]
    o = df[df.status == "OPEN"]
    by_event = s.groupby("event").pnl.sum()
    n = len(by_event)
    se = by_event.std() / n**0.5 if n > 1 else float("nan")
    return dict(resting=int((df.status == "RESTING").sum()), open=len(o), settled=len(s), wins=int(s.won.sum()),
                losses=int(len(s) - s.won.sum()), realized=float(s.pnl.sum()), open_mtm=float(o.mtm_pnl.sum()),
                events=n, t=float(by_event.mean() / se) if se and se == se else float("nan"))


def exposure(df: pd.DataFrame, event: str | None = None) -> int:
    live = df[df.status.isin(["RESTING", "OPEN"])]
    return len(live if event is None else live[live.event == event])
