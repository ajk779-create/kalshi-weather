"""Weather forecast calibration, shared by the dashboard and the paper tracker.

The forecast is the GEM and ICON average plus a correction for each city. The correction and the expected miss
are refitted for every snapshot from days that had already finished, so they follow the season and never see
the future. Before December 23, 2026 both were fixed from October and early November, which left the
forecast 1F too cold and too sure of itself by December.
"""
import numpy as np
import pandas as pd
from scipy.stats import norm

HALF_LIFE = 10  # days; chosen on October-November data only, see research/weather_calibration.py
SHRINK = 5      # a city's own correction counts fully only once it has many more days than this


def past_errors(snaps, settled, folder="data"):
    """One row per city and day: actual high minus the raw day-before forecast."""
    old = pd.read_csv(f"{folder}/hires_forecasts.csv").rename(columns={"gem_seamless_d1": "gem_f", "icon_seamless_d1": "icon_f"})
    act = pd.read_csv(f"{folder}/actual_highs.csv")
    act["series"] = act.event_ticker.str.split("-").str[0]
    act["target_date"] = pd.to_datetime(act.event_ticker.str.split("-").str[1], format="%y%b%d").dt.strftime("%Y-%m-%d")
    old = old.merge(act, on=["series", "target_date"])
    new = snaps[snap_day(snaps) < snaps.target_date].sort_values("snapshot_utc").drop_duplicates("event_ticker", keep="last")
    high = settled.drop_duplicates("event_ticker")[["event_ticker", "actual_high"]].rename(columns={"actual_high": "actual"})
    new = new.merge(high, on="event_ticker")
    cols = ["series", "target_date", "gem_f", "icon_f", "actual"]
    df = pd.concat([old[cols], new[cols]], ignore_index=True)
    df["error"] = pd.to_numeric(df.actual, errors="coerce") - (df.gem_f + df.icon_f) / 2
    return df.dropna(subset=["error"]).drop_duplicates(["series", "target_date"], keep="last")[["series", "target_date", "error"]]


def snap_day(snaps):
    return pd.to_datetime(snaps.snapshot_utc, utc=True).dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")


def known_day(snaps):
    """Results from days before this one were out by the time of the snapshot. Highs settle the next morning."""
    ts = pd.to_datetime(snaps.snapshot_utc, utc=True).dt.tz_convert("America/New_York")
    return (ts.dt.tz_localize(None) - pd.Timedelta(hours=12)).dt.strftime("%Y-%m-%d")


def fit(errors, day, half_life=HALF_LIFE):
    """Correction per city and the expected miss, from days before `day`. Recent days count more."""
    e = errors[errors.target_date < day]
    if len(e) < 30:
        return {}, np.nan
    age = (pd.Timestamp(day) - pd.to_datetime(e.target_date)).dt.days
    w = 0.5 ** (age / half_life)
    overall = np.average(e.error, weights=w)
    n = w.groupby(e.series).sum()
    bias = ((w * e.error).groupby(e.series).sum() + SHRINK * overall) / (n + SHRINK)
    var = (w * (e.error - e.series.map(bias)) ** 2).sum() / w.sum()
    # The correction is itself uncertain, so a new day misses by a little more than past days did.
    return bias.to_dict(), float(np.sqrt(var * (1 + 1 / (n.mean() + SHRINK))))


def prob(strike_type, floor, cap, mu, sigma):
    """Chance of YES. Highs are whole degrees. "greater" and "less" are strict; "between" includes both ends."""
    if pd.isna(mu) or pd.isna(sigma):
        return np.nan
    if strike_type == "greater":
        lo, hi = floor + 0.5, np.inf
    elif strike_type == "less":
        lo, hi = -np.inf, cap - 0.5
    elif strike_type == "between":
        lo, hi = floor - 0.5, cap + 0.5
    else:
        return np.nan
    return float(np.clip(norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma), 0.01, 0.99))


def add_model(snaps, errors):
    """Add mu, sigma and p_model to every snapshot row, each using only what was known that day."""
    out = snaps.copy()
    day = known_day(out)
    fits = {d: fit(errors, d) for d in day.unique()}
    out["mu"] = [(g + i) / 2 + fits[d][0].get(s, np.nan) for g, i, s, d in zip(out.gem_f, out.icon_f, out.series, day)]
    out["sigma"] = [fits[d][1] for d in day]
    out["p_model"] = [prob(*x) for x in zip(out.strike_type, out.floor_strike, out.cap_strike, out.mu, out.sigma)]
    return out
