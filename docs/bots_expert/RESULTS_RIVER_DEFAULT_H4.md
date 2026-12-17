# Held-out confirmation, 100 bb against field I, second attempt (H4): results

Pre-registration: `EXPECTED_RIVER_DEFAULT_H4.md` (91436e5), written after H1 failed (`RESULTS_RIVER_DEFAULT.md`) and
before this run. Run at 91436e5, seed 19 (new deals), 60,000 deals, `--replay-all`, 2026-12-17 09:49:18 to 11:45:11
UTC (1 h 56 min, inside the 3 h 30 min stop rule). Raw outputs: `rd_h4.json/.txt` in this folder (the `out` path in the
JSON rewritten to the committed file name; nothing else changed).

## Verdict as written: PASS. The defaults change.
**A minus D0 = +16.55 bb/100, paired 95% CI [+8.05, +25.04]** over 60,000 deals (sd/deal 21.24 bb). Lower CI > 0.
A = `expert/sixmax=1/river=1/riverbet=advanced`; D0 = `expert/sixmax=0/river=0` (the default EXPERT until now).
Per the pre-registration the defaults change in a separate commit after this file: `POKER_EXPERT_6MAX` on,
`POKER_EXPERT_RIVER` on, `POKER_EXPERT_RIVER_BET` advanced, with the test suites passing.

## Controls
| id | control | required | H4 |
|---|---|---|---|
| K1 | decomposition sum errors; records vs the bench's x | 0 / 0 | 0 / 0 |
| K1b | mean from `results[].per_deal` vs the bench | ~0 | 1.4e-13 (16.5473 both) |
| K4 | D0b minus D0 on every deal; D0b's pairing mismatches | 0.00 exactly; 0 | 0.00 [0.00, 0.00]; 0 of 87,173 |
| K4 (reported) | A's mismatches (A differs preflop by design) | report | 19,562 of 87,173 |
| K5 | alignment errors; unattributed decisions | 0 / 0 | 0 / 0 |
| K6 | chip errors; unfinished hands | 0 / 0 | 0 / 0 |
| K7 | A's solve-decided river checks 0; A's `river_bet_advanced` > 0 and `river_solver` > 0; D0's `river_solver` 0 | as stated | 0; 23,828; 5,639; 0 |
| K8 | A's `river_solver_fail` | 0 | 0 |
Also: A made 99,869 preflop-table decisions, D0 0, so the arms ran the configurations named. The CI was recomputed
from the per-deal records (`bars.py`) and equals the bench to two decimals.

## Against the written guess
| | guess | measured |
|---|---|---|
| A minus D0 | about +12 | +16.55 |
| sd/deal | about 21.7 | 21.24 |
| CI | about +12 [+3, +21] | [+8.05, +25.04] |
| bar | pass | pass |
| time | about 1 h 55 min | 1 h 56 min |

## Not pre-registered: description only
The loss-source split (k3) puts the river-solver hands at -23,507 chips for A against D0 inside this run, and the
non-river part at +14,148 (solver share -0.059 of 397,136 total chips moved). Read with care: these are chips inside
a whole-hand comparison whose arms differ from the first preflop decision, so a river hand of A is not paired with the
same river hand of D0. It does suggest the gain over the old default comes mainly from the preflop charts and the
non-solver river play, not from the solver hands. A river-only comparison against D0 would be a separate
pre-registered run.

## The four held-out runs together
| run | depth, field, deals | A minus D0 | bar |
|---|---|---|---|
| H1 | 100 bb, I, 20,000 (seed 18) | +12.01 [-3.03, +27.06] | fail |
| H2 | 50 bb, I, 20,000 (seed 18) | +15.41 [+5.76, +25.05] | pass |
| H3 | 50 bb, E, 20,000 (seed 18) | +24.94 [+14.97, +34.90] | pass |
| H4 | 100 bb, I, 60,000 (seed 19) | +16.55 [+8.05, +25.04] | pass |
H1 and H4 are not pooled (the H4 pre-registration says so). The decision rests on H4 as the owner chose it.

## What this does not show
25 bb, heads-up and SNG modes, human opponents; and whether the river solver itself helps against D0 (see above).
