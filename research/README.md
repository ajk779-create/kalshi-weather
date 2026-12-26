# What was tested, what won, what failed

Research from December 22-26, 2026, on settled Kalshi and Polymarket markets. All results are per contract
after fees. "t" measures how sure the result is: 2 or more is decent evidence, below that could be luck. Bets
on the same day or game are counted together, because they win and lose together.

A pattern counts only if it makes money on data that was not used to find it.

## The winner: diesel favourites

`strategies/fuel/run_fuel.py`, market `KXDIESELD` (tomorrow's AAA diesel price).

Rule: at about 6 PM Eastern (the 23:07 UTC run, 5 to 6 hours before close) buy the side priced 70 to 98 cents if
the spread is 5 cents or less, one contract each. The 02:07 and 03:07 UTC runs are a backup and bet only if that
evening has no bets yet. People overpay for unlikely price moves, so the likely side is cheap.

| Check | Result |
|---|---|
| Unseen data (Aug 3 - Sep 23, downloaded after the rule was fixed; entry 5-7h before close) | +4.8c, t 2.5, 169 contracts, 36 days |
| The evening runs, Aug 3 - Dec 22 | +4.9c, t 5.1, 399 contracts, 118 days, 18 losses against 38 at break-even |
| Only bets that could really have been filled | +5.0c, t 4.4, 348 contracts |
| 1 cent / 2 cents worse price | about +4c / +3c |
| Months | Aug +4.5, Sep +7.6, Oct -1.1, Nov +7.1, Dec +5.4 |

On December 23 the entry was moved from 5-7h to the last 4h. That was wrong, for two reasons. GitHub starts the late
runs 45 minutes late, so the bets really went in 2.2h and 1.1h before close. And minute-by-minute quotes (hourly ones
were used before) show no gain from waiting. On December 26 it went back to 6 PM, inside the window of the first row.

Minute quotes, Aug 3 - Dec 26, 146 days, each schedule averaged over the start times GitHub could really give
(`research/diesel_timing.py`):

| Schedule | Bets | Lost | Per bet | Per day | $1 on each bet |
|---|---|---|---|---|---|
| Both late runs (used December 23-26) | 333 | 14 | +4.1c | +9.2c, t 3.8 | +$15 |
| 6 PM only | 350 | 12 | +5.3c | +12.6c, t 5.1 | +$21 |
| **6 PM, late runs as backup** | 365 | 12 | +5.2c | +13.1c, t 5.2 | +$22 |
| 6 PM and both late runs | 450 | 21 | +4.4c | +13.6c, t 4.3 | +$23 |

By month, the chosen schedule made $5.68 in August, $5.04 in September, $1.87 in October, $5.72 in November and
$0.82 in December, on one contract a bet.

The gain over the late runs is likely but not proven (+3.9c a day, t 1.5). December was weak for every
version: the last 12 days (December 15-26) lost 3.8c a bet. Over the whole period the decline is not clear (t -1.0).

### What else was tried on diesel, December 26

| Idea | Result |
|---|---|
| Forecast the price (heating oil futures, wholesale diesel, gasoline, momentum, weekday) | No help. By 6 PM the market is typically within 0.15c of the final number |
| GasBuddy's daily diesel average | Moves with AAA (correlation 0.94) but adds nothing to the market's price |
| Model of how far the price can still move | +8.8c on the 82 bets it liked, but the bets it rejected also made money. No gain in total |
| Bets under 50c | -8.2c each. Long shots are the expensive side |
| Prices of 99c | About zero after fees |
| Posting an order at our price instead of paying the asking price | About 6 to 8c a bet, but only half to two thirds fill, so the total is the same |
| Weekly diesel (`KXDIESELW`), same rule | 15 bets in 20 weeks at 6h before close, no losses. It settles on the same Monday number as the daily market, so it is the same bet twice, not a second source of profit |
| Monthly diesel | 4 months, too few bets |

**Kalshi can settle on a stale number.** On December 18 AAA showed $5.1087, within 0.1c of what the market expected.
Kalshi settled diesel and gas on the previous day's prices ($5.1468 and $3.3662). In 131 days that could be compared
with AAA's archived pages it was the only mismatch. It can cost a whole evening's bets and nothing predicts it.

### Size

The 6 PM schedule, averaged over start times 5.2 to 5.6h before close. 88% of the bets could really have been filled.
What it could earn, taking a quarter of the contracts that really traded at the quoted price or a cent worse:

| Largest bet | Average day | Staked per day | Worst day | Worst losing stretch |
|---|---|---|---|---|
| 10 contracts | +$1.01 | $16 | -$9 | -$18 |
| 25 contracts | +$2.28 | $37 | -$23 | -$45 |
| 100 contracts | +$7.24 | $123 | -$94 | -$174 |

Reasons it could stop working: it is one market, others may notice it, there were fewer chances in December, and a
sharp move in diesel makes several bets lose together. Reproduce with `research/diesel.py` and `research/diesel_timing.py`.

## Tested and rejected

| Idea | Result |
|---|---|
| State gas favourites | Level markets passed (+1.7c, t 2.2, 41 unseen states) but Kalshi retired them on Nov 14. The daily-change markets that replaced them make +1.3 to +2.5c depending on the hour, with 5 bets of 1 contract each on offer across 50 states when checked |
| Daily national gas favourites (`KXAAAGASD`), the diesel rule | 291 days since 2023: +1.3c (t 1.2) at 5h before close, +1.9c (t 2.1) at 6h. The last 39 days lost 2 to 5c |
| Weekly national gas favourites (`KXAAAGASW`), the diesel rule | +5.7c (t 3.9) at 5h, +7.1c (t 5.4) at 6h, about 115 bets, nearly all fillable. Left out: it was to be added only if daily gas, which settles on the same AAA price, made at least 2c with t 2 at those hours, and it did not. On the shared Sunday nights daily gas made about 5c too, but that split was noticed afterwards. The best lead for more work on fuel |
| Diesel momentum forecast | Lost on unseen days |
| Sports favourites, 88-98c | +2.4c on the 20 series that suggested it, -1.3c on 6,629 unseen events (t -7) |
| Stock index and rates ladders, buy NO | +6.6c (t 5.0) where found, -10.6c on unseen days |
| College football first-half overs | +13c where found, -7.9c on 123 older games |
| Biggest earthquake of the day | +30c was a timing error. Entered by the clock, zero |
| House race favourites | One election, and the entry time depended on when each race was called |
| Hourly crypto, 90c+ five minutes before the end | +2.0c where found, -0.2c on 417 fresh hours |
| 15-minute crypto | No price band is profitable |
| Every Kalshi category, price band and side | 310,175 markets, 3,220 series. The average bet loses about 2c. Patterns that passed the first half averaged about zero or less in the second |
| Posting prices instead of taking them, Kalshi | 330,000 real trades: makers -0.02c, takers -1.2c |
| Weather, by forecast or live readings | The market's prices are better than both |
| Weather forecast with its bias and spread corrected daily | December 9-22: average bias 0.8F to 0.1F, error score 0.131 to 0.124, but the market scored 0.097. Its bets still lost 3.8c each. `research/weather_calibration.py` |
| Weather, six forecast models, 25 cities, highs and lows | Average miss 1.6F, but the best blend with Kalshi's price gave the forecast no weight (-0.02, error 0.05). Its bets lost 4 to 5c entered the evening before, 2c entered that morning, over 36 days. Retired December 26 |
| Weather, price rules with no forecast, 207 variations | About -2c. One passed November and then made 1c in December (t 1.1) |
| Jobless claims | The market's error is smaller than the model's |
| Trump approval, TSA | No reliable edge, or too few weeks |
| Riskless combinations on Kalshi | About $3 across 16,079 open events |
| Polymarket favourites | +1.7c at the midpoint, but the real half-spread is 2c, so nothing is left |
| Polymarket NO on news questions | -3 to -5c |
| Other Polymarket patterns, 22 categories, 88,747 markets | Vanish where people really traded |
| Posting prices, Polymarket | 241,638 trades: -0.3c. Bids on 88-98c favourites in politics, pop culture and movies made +5.2c where found, +2.1c (t 1.3) on 504 new events, and -0.2c counting only the first fill. Not proven; the best lead for more work |
| Posting prices in Kalshi entertainment markets | +6.2c where found, +1.0c (t 0.2) on new events |
| Weather, buy NO at 88-95c | +4.4c at 6h before the end, but not significant at most nearby hours. Not proven |

## Mistakes worth remembering

- **Early closes leak the answer.** Many markets close the moment YES happens, so "one hour before close" is only
  known afterwards. `find_edges.py` times bets from the event's scheduled end.
- **An empty order book reads as 50 cents.** Polymarket "wins" of 30 cents were markets nobody traded.
- **Filtering on final volume is cheating.** Upsets attract trading, so busy markets look worse than they were.
- **A band above 95 cents looks perfect until it loses.** A t-score from 15 wins and no losses means nothing.
- **Kalshi retires markets.** Check that a series is still open before trading its history.

## Not covered

- Polymarket's "mentions" tag returned no settled markets. Hourly crypto was sampled, not downloaded in full.
- Kalshi quotes go back to about Nov 2, 2026, except where older data was downloaded for a specific check.
- Order-book depth for diesel is inferred from trades. Seen live once, on December 26 at 5 PM Eastern: 1,000 contracts
  on offer at each price the rule would buy.
- Whether you can trade on Polymarket from where you live was not checked.

## Tools

`archive.py` downloads one series. `all_kalshi.py` downloads every category by day. `find_edges.py` finds patterns in
the first half and checks them in the second. `trade_sample.py` and `trade_flow.py` score real Kalshi trades.
`scan_poly.py`, `poly_test.py` and `poly_makers.py` do the same for Polymarket. `arbitrage.py` looks for riskless trades.
