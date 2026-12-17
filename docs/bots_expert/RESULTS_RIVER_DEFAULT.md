# Held-out confirmation before a default change: results

Pre-registration: `EXPECTED_RIVER_DEFAULT.md` (ee81c0b) and its addendum written before any data (6cae8f1). All three
runs at 6cae8f1, seed 18, 20,000 deals each, `--replay-all`, in the pre-registered order: H1 08:01:56 to 08:39:47 UTC,
H2 to 09:18:51, H3 to 09:45:12 (2026-12-17; 1 h 43 min, inside the 3 h stop rule). Raw outputs: `rd_h1..h3.json/.txt`
in this folder (the `out` path in each JSON rewritten to the committed file name; nothing else changed).

## Verdict as written: bar 1 FAILS, bars 2 and 3 pass. No default change.
The pre-registered outcome for "any bar fails": no default change. The defaults stay `POKER_EXPERT_6MAX=0`,
`POKER_EXPERT_RIVER` off, `POKER_EXPERT_RIVER_BET=solver`.

## Results (A minus D0, bb/100, paired 95% CI over 20,000 deals)
A = `expert/sixmax=1/river=1/riverbet=advanced`; D0 = `expert/sixmax=0/river=0` (today's default EXPERT).
| run | depth, field | A minus D0 | sd/deal (bb) | bar | result |
|---|---|---|---|---|---|
| H1 | 100 bb, intermediate | +12.01 [-3.03, +27.06] | 21.71 | 1: lower CI > 0 | **fail** |
| H2 | 50 bb, intermediate | +15.41 [+5.76, +25.05] | 13.92 | 2: lower CI > 0 | pass |
| H3 | 50 bb, expert | +24.94 [+14.97, +34.90] | 14.38 | 3: lower CI > -3.0 | pass |

Every point estimate is positive and H1's is inside the guess (+15, +-10), but H1's interval reaches below 0. The
spread per deal is far larger than in the river-only runs (B3, 100 bb: 8.39 with C0 as control) because A and D0 now
differ from the first preflop decision on, so the paired difference carries whole-hand variance, not only the river's.
Twenty thousand deals were enough for the river-only comparison and not for this one at 100 bb.

Where H1's difference sits (A minus D0, by line, from the loss-source split): 3-bet pots +8.58 [+0.51, +16.64],
open_called_mw +8.39 [+0.65, +16.13], open_called_hu -4.14 [-16.88, +8.61], limp_pot +2.46 [-5.10, +10.02],
open_won -1.58, pf_fold -2.39. By position: CO +8.88 [+2.48, +15.28], HJ +6.14 [+0.59, +11.69], BTN -5.08
[-11.95, +1.79], the rest within +-1.2. Not pre-registered: read as description, not as findings.

## Controls
| id | control | required | H1 | H2 | H3 |
|---|---|---|---|---|---|
| K1 | decomposition sum errors; records vs the bench's x | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| K1b | mean from `results[].per_deal` vs the bench | ~0 | 3.6e-15 | (bars.py: equal to 2 dp) | 3.2e-14 |
| K4 | D0b (same bot as D0, another arm string) minus D0 on every deal; D0b's pairing mismatches | 0.00 exactly; 0 | 0.00 [0.00, 0.00]; 0 of 28,892 | 0.00; 0 of 28,958 | 0.00; 0 of 36,097 |
| K4 (reported) | A's "mismatches" (A differs preflop by design, not judged) | report | 6,385 | 6,487 | 7,964 |
| K5 | alignment errors; unattributed decisions | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| K6 | chip errors; unfinished hands | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| K7 | A's solve-decided river checks = 0; A's `river_bet_advanced` > 0, `river_solver` > 0; D0's `river_solver` = 0 | as stated | 0; 8,070; 1,816; 0 | 0; 8,051; 1,798; 0 | 0; 3,570; 1,575; 0 |
| K8 | A's `river_solver_fail` | 0 | 0 | 0 | 0 |

Also observed: D0 made 0 preflop-table decisions (6-max charts off) and A 33,379 / 33,381 / 38,031, so the two arms
ran the configurations named. The addendum's smoke test (seed 99, 30 deals, before any seed-18 hand) showed the K4
instrument can fire: A 8 mismatches of 47 checked hands, D0b 0.

## Against the written guess
| run | guess | measured | |
|---|---|---|---|
| H1 I 100 | +15 (+-10) | +12.01 [-3.03, +27.06] | inside the guess; the guess said nothing about the CI width, which is what failed |
| H2 I 50 | +12 (+-8) | +15.41 [+5.76, +25.05] | inside |
| H3 E 50 | +10 (+-8) | +24.94 [+14.97, +34.90] | above the guess |
| bars | all three pass | bar 1 fails | wrong: I did not estimate the variance of a whole-hand comparison before setting 20,000 deals |
| time | ~1 h 45 min | 1 h 43 min | |

## Deviations
1. The first start (08:00:11 UTC, at ee81c0b) produced no data: the bench refused the pair without `--replay-all`.
   The addendum (6cae8f1) was written and pushed before the second start; see it for the changes.

## What this does not show
- Whether A is worse than today's default at 100 bb against field I: the interval runs from -3.03 to +27.06; this
  run cannot say which side of 0 the truth is on, only that it did not clear 0.
- 25 bb, heads-up and SNG modes, human opponents.
- Any re-run with more deals would be a new pre-registered run, not a continuation of this one.
