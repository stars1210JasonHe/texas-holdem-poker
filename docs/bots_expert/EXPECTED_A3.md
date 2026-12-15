# EXPERT acceptance rerun A3 with enough deals (written before any A3 run)

Written 2026-12-15 ~08:20 WEST, before any run with seed 11. A2 (`EXPECTED_TABLES.md`) failed and stays failed: its
N = 400 came from the no-table pilot and was too small (`RESULTS_TABLES.md`). A3 is a new, separate acceptance on
a seed no earlier run used, with N chosen from the measured with-table spread; it does not reinterpret A2.

Code: the commit that adds this file (engine rules fix 56ced01 / f65c536 included; tables and EXPERT code as pushed).

## N
B2 at 4000 deals gave a 95% half-width of 17.6 bb/100 (50 bb) and 28.2 (100 bb). 40000 deals divide these by
sqrt(10): about 5.6 and 8.9 bb/100. 25 bb is a guard arm with 20000 deals.

## Arms (all `--variants nlhe --seed 11`)
- A3-50: `--stack-bb 50 --deals 40000 --pairs expert:advanced,expert:beginner`
- A3-100: `--stack-bb 100 --deals 40000 --pairs expert:advanced,expert:beginner`
- A3-25 (guard): `--stack-bb 25 --deals 20000 --pairs expert:advanced`
- Negative control: `--stack-bb 50 --deals 10000 --pairs expert/permuted=7:advanced`

## Bar
- A3-50 and A3-100 each: expert:advanced 95% CI lower bound > 0 AND expert:beginner point estimate >= 0
  (the A2 bar, unchanged).
- A3-25: expert:advanced 95% CI upper bound > 0 (EXPERT is not shown to be worse there; a menu entry plays at
  every depth).
- Validity: `preflop_table` > 0 in EXPERT's counters in every arm; chip errors 0; unfinished 0. The negative
  control must FAIL the A2 bar (else the run is void: the instrument cannot tell a scrambled table from a real one).

## Decision rule
EXPERT becomes selectable in the UI only if all three arms pass and the run is valid. Otherwise it stays
unselectable, and the result is recorded in `RESULTS_A3.md` either way.

## Expectation (a guess, written to be checked)
From B2's point estimates: A3-100 more likely to pass (+20.2 in B2) than A3-50 (+6.9 in B2, about 1.2 half-widths
at N = 40000), so the overall outcome is close to a coin flip, leaning FAIL because both 50 and 100 must pass.
