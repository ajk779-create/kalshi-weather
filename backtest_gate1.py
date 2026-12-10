import numpy as np
import pandas as pd
from scipy.stats import norm

df = pd.read_csv("data/backtest_dataset.csv")
df = df.dropna(subset=["entry_yes_bid", "entry_yes_ask", "gfs_d1", "ecmwf_d1", "result"]).copy()
df["target_date_dt"] = pd.to_datetime(df["target_date"])
df["y_win"] = (df["result"].str.lower().str.strip() == "yes").astype(int)

# Chronological 70/30 split by target_date (zero look-ahead)
unique_dates = sorted(df["target_date"].unique())
split_idx = int(len(unique_dates) * 0.70)
train_dates = set(unique_dates[:split_idx])
test_dates = set(unique_dates[split_idx:])

train_df = df[df["target_date"].isin(train_dates)].copy()
test_df = df[df["target_date"].isin(test_dates)].copy()

print(f"Dates total: {len(unique_dates)} | Train dates: {len(train_dates)} | Holdout dates: {len(test_dates)}")
print(f"Contracts -> Train: {len(train_df)} | Holdout: {len(test_df)}")

# Estimate implied settlement high per (series, target_date) from winning strike bounds on train set
def implied_high(group):
    # Pick winning row or highest floor/cap among 'yes' rows
    yes_rows = group[group["y_win"] == 1]
    if yes_rows.empty:
        return np.nan
    r = yes_rows.iloc[0]
    st = r["strike_type"]
    if st == "between" and pd.notna(r["floor_strike"]) and pd.notna(r["cap_strike"]):
        return 0.5 * (float(r["floor_strike"]) + float(r["cap_strike"]))
    if st == "greater" and pd.notna(r["floor_strike"]):
        return float(r["floor_strike"]) + 1.0
    if st == "less" and pd.notna(r["cap_strike"]):
        return float(r["cap_strike"]) - 1.0
    return np.nan

city_day_train = (
    train_df.groupby(["series", "target_date"], as_index=False)
    .agg(
        gfs_d1=("gfs_d1", "first"),
        ecmwf_d1=("ecmwf_d1", "first"),
        implied_high=("y_win", lambda s: implied_high(train_df.loc[s.index])),
    )
    .dropna(subset=["implied_high"])
)

city_day_train["raw_blend"] = 0.5 * (city_day_train["gfs_d1"] + city_day_train["ecmwf_d1"])
city_day_train["error"] = city_day_train["implied_high"] - city_day_train["raw_blend"]

# Fit per-city bias and overall sigma strictly on train set
city_bias = city_day_train.groupby("series")["error"].mean().to_dict()
global_bias = city_day_train["error"].mean()
sigma = float(city_day_train["error"].std(ddof=1))
if not np.isfinite(sigma) or sigma < 1.5:
    sigma = 3.5

print("\n--- Train-Fitted Parameters (No Holdout Peek) ---")
print(f"Global bias: {global_bias:+.2f} F | Forecast RMSE/Sigma: {sigma:.2f} F")
for s, b in city_bias.items():
    print(f"  {s}: bias = {b:+.2f} F")

def contract_prob(row, bias_map, default_bias, std_dev):
    base = 0.5 * (float(row["gfs_d1"]) + float(row["ecmwf_d1"]))
    mu = base + bias_map.get(row["series"], default_bias)
    st = row["strike_type"]
    fl = row["floor_strike"]
    ca = row["cap_strike"]

    if st == "greater" and pd.notna(fl):
        p = 1.0 - norm.cdf(float(fl) - 0.5, loc=mu, scale=std_dev)
    elif st == "less" and pd.notna(ca):
        p = norm.cdf(float(ca) + 0.5, loc=mu, scale=std_dev)
    elif st == "between" and pd.notna(fl) and pd.notna(ca):
        p = norm.cdf(float(ca) + 0.5, loc=mu, scale=std_dev) - norm.cdf(float(fl) - 0.5, loc=mu, scale=std_dev)
    else:
        p = np.nan
    return np.clip(p, 0.01, 0.99) if pd.notna(p) else np.nan

# Kalshi approximate taker fee per contract: ~0.07 * P * (1 - P) in dollars
def kalshi_fee(price):
    return 0.07 * price * (1.0 - price)

def evaluate_split(sub_df, label, min_edge=0.06, max_price=0.85, min_price=0.05):
    d = sub_df.copy()
    d["p_model"] = d.apply(lambda r: contract_prob(r, city_bias, global_bias, sigma), axis=1)
    d = d.dropna(subset=["p_model"]).copy()

    # Option A: Buy YES at entry_yes_ask
    d["yes_cost"] = d["entry_yes_ask"] + d["entry_yes_ask"].apply(kalshi_fee)
    d["yes_edge"] = d["p_model"] - d["yes_cost"]

    # Option B: Buy NO at (1 - entry_yes_bid)
    no_ask = (1.0 - d["entry_yes_bid"]).clip(0.01, 0.99)
    d["no_cost"] = no_ask + no_ask.apply(kalshi_fee)
    d["no_edge"] = (1.0 - d["p_model"]) - d["no_cost"]

    trades = []
    for _, r in d.iterrows():
        # Filter out extreme penny/longshot illiquid quotes
        if r["yes_edge"] >= min_edge and min_price <= r["entry_yes_ask"] <= max_price:
            pnl = (1.0 - r["yes_cost"]) if r["y_win"] == 1 else (-r["yes_cost"])
            trades.append({"side": "YES", "price": r["entry_yes_ask"], "p_model": r["p_model"], "win": r["y_win"], "pnl": pnl})
        elif r["no_edge"] >= min_edge and min_price <= (1.0 - r["entry_yes_bid"]) <= max_price:
            win_no = 1 - r["y_win"]
            pnl = (1.0 - r["no_cost"]) if win_no == 1 else (-r["no_cost"])
            trades.append({"side": "NO", "price": 1.0 - r["entry_yes_bid"], "p_model": 1.0 - r["p_model"], "win": win_no, "pnl": pnl})

    tdf = pd.DataFrame(trades)
    brier = np.mean((d["p_model"] - d["y_win"]) ** 2)
    print(f"\n=== {label} (min_edge={min_edge:.0%}) ===")
    print(f"All-contract Brier score: {brier:.4f} (lower is better; 0.2500 = coin flip)")
    if tdf.empty:
        print("No trades met criteria.")
        return tdf
    total_pnl = tdf["pnl"].sum()
    avg_pnl = tdf["pnl"].mean()
    win_rate = tdf["win"].mean()
    print(f"Trades taken: {len(tdf)} | Win rate: {win_rate:.1%} | Avg net P&L/contract: ${avg_pnl:+.4f} | Total net P&L (1-lot): ${total_pnl:+.2f}")
    return tdf

evaluate_split(train_df, "TRAIN SET", min_edge=0.06)
evaluate_split(test_df, "LOCKED HOLDOUT SET", min_edge=0.06)
