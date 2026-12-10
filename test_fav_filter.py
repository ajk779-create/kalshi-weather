import numpy as np
import pandas as pd
from scipy.stats import norm

HOLDOUT_START = "2026-11-17"
WARMUP_DAYS = 14
MIN_PRICE, MAX_PRICE = 0.05, 0.85

df = pd.read_csv("data/backtest_dataset.csv")
df = df[df["target_date"] < HOLDOUT_START].copy()
df["win"] = (df["result"] == "yes").astype(int)

actuals = pd.read_csv("data/actual_highs.csv")
hires = pd.read_csv("data/hires_forecasts.csv")
df = df.merge(actuals, on="event_ticker", how="left")
df = df.merge(
    hires[["series", "target_date", "gem_seamless_d1", "icon_seamless_d1"]],
    on=["series", "target_date"],
    how="left",
)
df = df.dropna(
    subset=["actual", "gem_seamless_d1", "icon_seamless_d1", "entry_yes_bid", "entry_yes_ask"]
).copy()

df["sig"] = 0.5 * (df["gem_seamless_d1"] + df["icon_seamless_d1"])
days = df.drop_duplicates("event_ticker")[["series", "target_date", "sig", "actual"]].copy()
days["error"] = days["actual"] - days["sig"]

def bounds(d):
    kind = d["strike_type"]
    lo = np.select(
        [kind == "greater", kind == "between"],
        [d["floor_strike"] + 0.5, d["floor_strike"] - 0.5],
        -np.inf,
    )
    hi = np.select(
        [kind == "less", kind == "between"],
        [d["cap_strike"] - 0.5, d["cap_strike"] + 0.5],
        np.inf,
    )
    return lo, hi

def fee(price):
    return np.ceil(np.round(7 * price * (1 - price), 6)) / 100

def likely_range(t, n=5000):
    g = t.groupby("date")["pnl"].agg(["sum", "count"]).to_numpy()
    pick = np.random.default_rng(0).integers(0, len(g), (n, len(g)))
    means = g[pick, 0].sum(1) / g[pick, 1].sum(1)
    return np.percentile(means, [2.5, 97.5])

out = []
for date in sorted(df["target_date"].unique()):
    cutoff = (pd.Timestamp(date) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
    past = days[days["target_date"] <= cutoff]
    if past["target_date"].nunique() < WARMUP_DAYS:
        continue
    bias = past.groupby("series")["error"].mean()
    sigma = (past["error"] - past["series"].map(bias)).std()
    today = df[df["target_date"] == date].copy()
    mu = today["sig"] + today["series"].map(bias)
    lo, hi = bounds(today)
    today["p"] = norm.cdf(hi, mu, sigma) - norm.cdf(lo, mu, sigma)
    out.append(today)

res = pd.concat(out, ignore_index=True)

def eval_rule(label, min_edge=0.06, max_yes_bid_to_fade=1.0, allow_yes=True, allow_no=True):
    rows = []
    for r in res.itertuples():
        p = min(max(r.p, 0.01), 0.99)
        no_ask = round(1.0 - r.entry_yes_bid, 4)
        yes_ok = allow_yes and (MIN_PRICE <= r.entry_yes_ask <= MAX_PRICE)
        no_ok = (
            allow_no
            and (MIN_PRICE <= no_ask <= MAX_PRICE)
            and (r.entry_yes_bid <= max_yes_bid_to_fade)
        )
        if yes_ok:
            cost = r.entry_yes_ask + fee(r.entry_yes_ask)
            if p - cost >= min_edge:
                rows.append((r.target_date, "YES", r.win, r.win - cost))
                continue
        if no_ok:
            cost = no_ask + fee(no_ask)
            if (1 - p) - cost >= min_edge:
                won = 1 - r.win
                rows.append((r.target_date, "NO", won, won - cost))
    if not rows:
        print(f"{label:42s} | 0 trades")
        return
    t = pd.DataFrame(rows, columns=["date", "side", "win", "pnl"])
    lo_ci, hi_ci = likely_range(t)
    print(
        f"{label:42s} | n={len(t):3d} | win={t['win'].mean():.1%} | "
        f"total=${t['pnl'].sum():+6.2f} | avg=${t['pnl'].mean():+.4f} [{lo_ci:+.4f}, {hi_ci:+.4f}]"
    )

print("=== GEM + ICON WALK-FORWARD FILTER TEST (pre-Nov 17, holdout locked) ===")
eval_rule("Baseline (all trades, >=6% edge)", min_edge=0.06, max_yes_bid_to_fade=1.0)
eval_rule("Skip NO fades when yes_bid > 50c", min_edge=0.06, max_yes_bid_to_fade=0.50)
eval_rule("Skip NO fades when yes_bid > 40c", min_edge=0.06, max_yes_bid_to_fade=0.40)
eval_rule("BUY YES only (>=6% edge)", min_edge=0.06, allow_no=False)
eval_rule("BUY NO only (>=6% edge)", min_edge=0.06, allow_yes=False)
eval_rule("Skip NO > 50c + raise edge >= 10%", min_edge=0.10, max_yes_bid_to_fade=0.50)
