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
| Diesel daily (KXDIESELD), buy the 70-98c side | PASSED on unseen Aug 3 - Sep 23 (+4.8c, t 2.5). With the real evening runs (02:07, 03:07 UTC): +4.9c, t 5.1, 399 contracts, 118 days. 87% could really have been filled, and those made +5.0c, t 4.4 |
| Same rule, state gas level markets | Passed on 41 unseen states (+1.7c, t 2.2), but Kalshi retired them on Nov 14 |
| Same rule, state gas daily-change markets (live since Nov 15) | +1.3 to +2.5c by run time, t 1.1 to 2.9, and only 5 bets with 1 contract each on offer across 50 states. Too small, left out |
| Sports favourites 88-98c, 1h before the game | FAILED. +2.4c on the 20 series that suggested it, -1.1c (t -2.6, 977 events) on unseen series. Strategy removed |
| Diesel momentum forecast | Failed on unseen days |
| National gas forecast, weather (forecast and live readings), approval, claims, resting orders in sports | No edge |
| Posting prices (makers), 330,000 real trades, 25,000 events | Makers -0.02c, takers -1.16c per contract. 8 of 92 series passed the first half, then averaged -6c |
| Election favourites 70-98c | Looks like +7c, but 98% of it is Nov 3-4 (one election), and entry was timed from when each race was called. Not usable |
| Financial ladders, buy NO 70-98c 6h before | FAILED: +6.6c (t 5.0) where found, -10.6c on 14 unseen days |
| Hourly crypto and 15-minute markets | 24 cells, no edge except hourly 90c+ five minutes before the end (+2.0c, t 2.6). Retest on fresh hours running (`$S/crypto2.log`) |
| All other non-sports favourites 70-98c | Zero (+0.0c, 663 events) |
| TSA | Too few weeks to judge |
| Riskless trades across all open Kalshi events | About $3 in total. Nothing |
| Polymarket taker bets, 22 categories, 88,747 markets | No edge. Favourites are +1.7c at the midpoint, but the real half-spread is 2c (median, 2,708 live books), so nothing is left. Other winners vanish where people really traded |
| Buying NO on news questions, Polymarket | Loses |

## To do
1. (done) State gas tested and left out. The strategy is diesel only.
2. `research/all_kalshi.py $S/all 26 3500 $S/series.json` until all 51 days are done (`$S/all.log`).
3. `research/find_edges.py $S/all 1 6` for every category. Rerun `research/favourites.py $S/all $S/seen_series.txt` once on the full data to confirm the failure.
4. (done) `$S/flow2.py`: what makers and takers really earned.
5. Polymarket scan and taker test done (`$S/poly_result.txt`). Still to do: resting orders from real trades (`research/poly_makers.py`).
6. Read `$S/crypto2.log`.
7. Put whatever passes into Kalshi Brain.
8. Run all tests and the pipeline in a copy, look at the hub page, commit, push the branch, check GitHub.
9. Write `research/README.md` with what won and what failed, then the final report.
