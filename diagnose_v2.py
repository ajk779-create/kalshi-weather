import numpy as np
import pandas as pd
from scipy.stats import norm

HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
MIN_PRICE, MAX_PRICE = 0.05, 0.85

def bounds(df):
    kind = df.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [df.floor_strike + 0.5, df.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [df.cap_strike - 0.5, df.cap_strike + 0.5], np.inf)
    return lo, hi

def fee(price):
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100

def walk_forward(df, lead="d1"):
    d = df.copy()
    d["blend"] = (d[f"gfs_{lead}"] + d[f"ecmwf_{lead}"]) / 2
    days = d.drop_duplicates("event_ticker")[
        ["series", "target_date", "blend", "actual"]].copy()
    days["error"] = days.actual - days.blend
    out = []
    for date in sorted(d.target_date.unique()):
        cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        past = days[days.target_date <= cutoff]
        if past.target_date.nunique() < WARMUP_DAYS:
            continue
        bias = past.groupby("series").error.mean()
        sigma = (past.error - past.series.map(bias)).std()
        today = d[d.target_date == date].copy()
        mu = today.blend + today.series.map(bias)
        lo, hi = bounds(today)
        today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
        today["sigma_used"] = sigma
        out.append(today)
    return pd.concat(out)

df = pd.read_csv("data/backtest_dataset.csv")
df = df[df.target_date < HOLDOUT_START].copy()
df["win"] = (df.result == "yes").astype(int)
actuals = pd.read_csv("data/actual_highs.csv")
df = df.merge(actuals, on="event_ticker", how="left")
df = df.dropna(subset=["actual", "gfs_d1", "ecmwf_d1", "entry_yes_bid", "entry_yes_ask"]).copy()

wf = walk_forward(df, "d1")
wf["mid"] = (wf.entry_yes_bid + wf.entry_yes_ask) / 2
wf["spread"] = wf.entry_yes_ask - wf.entry_yes_bid
wf["brier_model"] = (wf.p - wf.win) ** 2
wf["brier_mkt"] = (wf.mid - wf.win) ** 2

print("=== 1. BRIER SCORE BY CITY (lower is better) ===")
city_tbl = wf.groupby("series").agg(
    contracts=("win", "count"),
    model_brier=("brier_model", "mean"),
    kalshi_brier=("brier_mkt", "mean"),
    avg_spread=("spread", "mean"),
)
city_tbl["gap (model-mkt)"] = city_tbl["model_brier"] - city_tbl["kalshi_brier"]
print(city_tbl.round(4).to_string())

print("\n=== 2. GFS vs ECMWF RAW ERROR BY CITY (pre-Nov 17, all days) ===")
days = df.drop_duplicates("event_ticker").copy()
days["gfs_err"] = days.actual - days.gfs_d1
days["ecmwf_err"] = days.actual - days.ecmwf_d1
days["blend_err"] = days.actual - 0.5 * (days.gfs_d1 + days.ecmwf_d1)
err_tbl = days.groupby("series").agg(
    days=("actual", "count"),
    gfs_bias=("gfs_err", "mean"),
    gfs_rmse=("gfs_err", lambda s: np.sqrt(np.mean(s**2))),
    ecmwf_bias=("ecmwf_err", "mean"),
    ecmwf_rmse=("ecmwf_err", lambda s: np.sqrt(np.mean(s**2))),
    blend_rmse=("blend_err", lambda s: np.sqrt(np.mean(s**2))),
)
print(err_tbl.round(2).to_string())

print("\n=== 3. BRIER SCORE BY STRIKE TYPE ===")
st_tbl = wf.groupby("strike_type").agg(
    contracts=("win", "count"),
    model_brier=("brier_model", "mean"),
    kalshi_brier=("brier_mkt", "mean"),
)
st_tbl["gap (model-mkt)"] = st_tbl["model_brier"] - st_tbl["kalshi_brier"]
print(st_tbl.round(4).to_string())

print("\n=== 4. P&L BY EDGE THRESHOLD (1-day lead, rounded taker fees) ===")
for min_edge in [0.06, 0.10, 0.15, 0.20]:
    rows = []
    for r in wf.itertuples():
        p = min(max(r.p, 0.01), 0.99)
        for side, price, prob, won in [
            ("YES", r.entry_yes_ask, p, r.win),
            ("NO", round(1 - r.entry_yes_bid, 4), 1 - p, 1 - r.win),
        ]:
            if MIN_PRICE <= price <= MAX_PRICE:
                cost = price + fee(price)
                if prob - cost >= min_edge:
                    rows.append((r.series, side, won, won - cost))
                    break
    if not rows:
        print(f"  min_edge={min_edge:.0%}: 0 trades")
    else:
        t = pd.DataFrame(rows, columns=["series", "side", "win", "pnl"])
        print(f"  min_edge={min_edge:.0%}: {len(t):3d} trades | win={t.win.mean():.1%} | "
              f"avg=${t.pnl.mean():+.4f} | total=${t.pnl.sum():+.2f}")
