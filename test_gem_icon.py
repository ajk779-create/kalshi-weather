import numpy as np
import pandas as pd
from scipy.stats import norm

HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
MIN_EDGE, MIN_PRICE, MAX_PRICE = 0.06, 0.05, 0.85

df = pd.read_csv("data/backtest_dataset.csv")
df = df[df.target_date < HOLDOUT_START].copy()
df["win"] = (df.result == "yes").astype(int)
df = df.merge(pd.read_csv("data/actual_highs.csv"), on="event_ticker", how="left")
df = df.merge(pd.read_csv("data/hires_forecasts.csv"), on=["series", "target_date"], how="left")
df = df.dropna(subset=["actual", "entry_yes_bid", "entry_yes_ask"]).copy()

def bounds(d):
    kind = d.strike_type
    lo = np.select([kind == "greater", kind == "between"],
                   [d.floor_strike + 0.5, d.floor_strike - 0.5], -np.inf)
    hi = np.select([kind == "less", kind == "between"],
                   [d.cap_strike - 0.5, d.cap_strike + 0.5], np.inf)
    return lo, hi

def fee(price):
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100

def likely_range(t, n=5000):
    g = t.groupby("date").pnl.agg(["sum", "count"]).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(g), (n, len(g)))
    means = g[pick, 0].sum(1) / g[pick, 1].sum(1)
    return np.percentile(means, [2.5, 97.5])

def run_blend(cols, label, per_city_sigma=False):
    x = df.copy()
    x["sig"] = x[cols].mean(axis=1)
    x = x.dropna(subset=["sig"]).copy()
    days = x.drop_duplicates("event_ticker")[["series", "target_date", "sig", "actual"]].copy()
    days["error"] = days.actual - days.sig

    out = []
    for date in sorted(x.target_date.unique()):
        cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        past = days[days.target_date <= cutoff]
        if past.target_date.nunique() < WARMUP_DAYS:
            continue
        bias = past.groupby("series").error.mean()
        resid = past.error - past.series.map(bias)
        global_sig = resid.std()
        today = x[x.target_date == date].copy()
        mu = today.sig + today.series.map(bias)
        if per_city_sigma:
            city_sig = resid.groupby(past.series).std()
            # Shrink 50/50 toward global sigma to avoid small-sample noise
            sig_map = 0.5 * city_sig + 0.5 * global_sig
            sigma = today.series.map(sig_map).fillna(global_sig)
        else:
            sigma = global_sig
        lo, hi = bounds(today)
        today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
        out.append(today)

    res = pd.concat(out)
    mid = (res.entry_yes_bid + res.entry_yes_ask) / 2
    b_mod = ((res.p - res.win) ** 2).mean()
    b_mkt = ((mid - res.win) ** 2).mean()

    rows = []
    for r in res.itertuples():
        p = min(max(r.p, 0.01), 0.99)
        for side, price, prob, won in [
            ("YES", r.entry_yes_ask, p, r.win),
            ("NO", round(1 - r.entry_yes_bid, 4), 1 - p, 1 - r.win),
        ]:
            if MIN_PRICE <= price <= MAX_PRICE:
                cost = price + fee(price)
                if prob - cost >= MIN_EDGE:
                    rows.append((r.target_date, side, won, won - cost))
                    break
    t = pd.DataFrame(rows, columns=["date", "side", "win", "pnl"])
    lo_ci, hi_ci = likely_range(t) if not t.empty else (0, 0)
    print(f"{label:36s} | Brier={b_mod:.4f} (gap {b_mod - b_mkt:+.4f}) | "
          f"n={len(t):3d} | total=${t.pnl.sum():+6.2f} | avg=${t.pnl.mean():+.4f} "
          f"[{lo_ci:+.4f}, {hi_ci:+.4f}]")

print("=== WALK-FORWARD BLEND COMPARISON (Kalshi Brier = 0.0974) ===")
run_blend(["gem_seamless_d1", "icon_seamless_d1"], "GEM + ICON (global sigma)", False)
run_blend(["gem_seamless_d1", "icon_seamless_d1"], "GEM + ICON (per-city sigma)", True)
run_blend(["gem_seamless_d1", "icon_seamless_d1", "gfs_d1"], "GEM + ICON + GFS (global)", False)
run_blend(["gem_seamless_d1", "icon_seamless_d1", "gfs_d1", "ecmwf_d1"], "GEM + ICON + GFS + ECMWF (global)", False)
run_blend(["gem_seamless_d1", "icon_seamless_d1", "gfs_d1", "ecmwf_d1", "ncep_nbm_conus_d1"], "All 5 models (per-city sigma)", True)
