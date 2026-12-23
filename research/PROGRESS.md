# Overnight research: progress and to-do

Working notes, so the work can resume at any point. Branch: `fix/honest-scoring-and-models`.
Downloaded data and one-off scripts: `/private/tmp/claude-501/s/006093297339/scratchpad` (called `$S` below).
Every downloader skips what it already has, so rerunning a command resumes it.

## Rules
- A pattern counts only if it makes money after fees on data not used to find it. Paper trades only, no real orders.
- Kalshi allows about 2 requests a second in total. `brain/kalshi.py` shares that limit between processes.
- Leave the user's own untracked files alone: `data/*_scan.csv`, `data/mos_*`, `data/nbs_*`, `scan_markets.py`, `test_mos_backtest.py`, `test_nbs_*.py`.
- Files the scheduled job owns (`data/live_*`, `markets/*.html`, `index.html`, `weather_brain.html`, `summary.json`, snapshots) are
  changed locally by test runs. Do not commit those changes, or merging will conflict with the job's own commits.

## Results so far
| Idea | Result |
|---|---|
| Diesel daily (KXDIESELD), buy the 70-98c side 5-7h before close | PASSED on unseen Aug 3 - Sep 23: +4.8c per contract, t 2.5, 169 contracts, 36 days. All periods +4.3c, 95% range +2.0 to +6.3 |
| Same rule, 9 state gas series | +2.9c, 22 days only. Test on ~41 unseen states is running (`$S/states2.log`) |
| Sports favourites 88-98c, 1h before the game | +2.4c on the 20 series that suggested it. Test on unseen series needs the all-category download |
| Diesel momentum forecast | Failed on unseen days |
| National gas forecast, weather (forecast and live readings), approval, claims, resting orders in sports | No edge |
| TSA | Too few weeks to judge |
| Riskless trades across all open Kalshi events | About $3 in total. Nothing |
| Polymarket, 12 of 23 categories | Winners vanish where people really traded. Favourites +0.7 to +1.0c, thin |

## To do
1. Read `$S/states2.log`. If the unseen states pass, use all states in `strategies/fuel/run_fuel.py`; if not, drop the state leg.
2. `research/all_kalshi.py $S/all 26 3500 $S/series.json` until all 51 days are done (`$S/all.log`).
3. `research/favourites.py` on that data for the locked sports rule, then `research/find_edges.py $S/all 1 6` for every category.
4. `$S/flow.py`: what makers and takers really earned, by category and price.
5. Polymarket: `research/scan_poly.py $S/poly 40`, then `research/poly_test.py $S/poly`.
6. Hourly crypto ladders, tested separately.
7. Put whatever passes into Kalshi Brain; delete `strategies/favourites` if its rule fails.
8. Run all tests and the pipeline in a copy, look at the hub page, commit, push the branch, check GitHub.
9. Write `research/README.md` with what won and what failed, then the final report.
