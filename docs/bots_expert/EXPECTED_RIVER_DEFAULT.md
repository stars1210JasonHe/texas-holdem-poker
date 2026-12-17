# Held-out confirmation before a default change: the river first-bet bot against today's default EXPERT

Written before any run of this file. Basis: `RESULTS_RIVER_FIRST_BET.md` (591cf2f): bars 1, 2 and 3 passed, which made
A "a candidate for a default change, which needs a separate decision by the project owner and a held-out
confirmation run". The owner decided (2026-12-17): if the confirmation holds, the game's EXPERT bot plays A by
default, which means three settings change together: the 6-max preflop charts on, the live river solve on, and the
river first-bet rule `advanced`.

## Why the control is not C0
Every arm of the first-bet runs was compared with C0 = `expert/sixmax=1/river=0`. Today's default EXPERT is
`sixmax=0, river=0`: it does not read the 6-max charts. A default change replaces that bot, so this run compares A
with it directly:
- D0 = `expert/sixmax=0/river=0` (today's default; the run script unsets every POKER_EXPERT_* variable, so the arm
  string is the whole configuration).
- A = `expert/sixmax=1/river=1/riverbet=advanced`.

The difference therefore also includes the 6-max charts' own effect, which no earlier file measured on its own
against these fields. That part of the guess below is a guess, not a measurement.

## Runs (in this order; seed 18: new deals, seeds 13-17 were used before)
Common: `tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 18 --chunks 40 --workers 6 --deals 20000
--warmup 400 --loss-source --pairs "A:D0"`, `POKER_PFSOLVE_THREADS=2`, CPU solver, default time cap.
| run | order | depth, field |
|---|---|---|
| H1 | 1st | `--stack-bb 100 --field intermediate` |
| H2 | 2nd | `--stack-bb 50 --field intermediate` |
| H3 | 3rd | `--stack-bb 50 --field expert` |

Time estimate: B3 (three worlds, 100 bb) took 33.5 min on an idle machine; two worlds, so about 25 min for H1 and
less for the 50 bb runs: about 1 h 10 min in all. **Stop rule:** 2 h 30 min from the start of H1; a run not finished
by then is stopped and reported as not run.

## Pass bars (bb/100, paired 95% CI over 20,000 deals, A minus D0)
- **Bar 1:** H1, lower CI > 0.
- **Bar 2:** H2, lower CI > 0.
- **Bar 3 (must not break against field E):** H3, lower CI > -3.0.

Outcomes, written before the data:
- all three pass: the defaults change (`POKER_EXPERT_6MAX` 1, `POKER_EXPERT_RIVER` on, `POKER_EXPERT_RIVER_BET`
  `advanced`), in a separate commit after this file's results, with the test suites passing.
- any bar fails: no default change; the results file says which bar and by how much, and the owner is told.

## Controls
| id | control | required | if it fails |
|---|---|---|---|
| K1 | decomposition sum errors; records vs the bench's x | 0 / 0 | no verdict, fix, re-run |
| K1b | mean recomputed from `results[].per_deal` vs the bench | max diff ~0 | no verdict |
| K4 | pairing mismatches | 0 | run invalid |
| K5 | alignment errors; unattributed decisions | 0 / 0 | the split is not read |
| K6 | chip errors; unfinished hands | 0 / 0 | run invalid |
| K7 | A's hero river checks decided by the solve = 0; A's `river_bet_advanced` > 0 and `river_solver` > 0; D0's `river_solver` = 0 | as stated | A or D0 did not run as specified: no verdict |
| K8 | A's `river_solver_fail` | 0 | the solver binary was not used as intended: no verdict |

## The guess (written before the data)
A minus C0 was +13.04 (I 50), +15.75 (I 100), +10.98 (E 50). C0 minus D0 (the 6-max charts alone) is not measured;
guess 0 with an interval of about +-8. So:
| run | A minus D0, guess |
|---|---|
| H1 I 100 | +15 (+-10) |
| H2 I 50 | +12 (+-8) |
| H3 E 50 | +10 (+-8) |
Expected bar outcome: all three pass. The most likely way to be wrong: the 6-max charts cost something against
one of the fields, which would show in the `line` and `position` split as preflop-line losses.

## Addendum, before any data (2026-12-17 08:05 UTC)
The first start (08:00:11 UTC, at ee81c0b) produced no data: the bench refused the pair at start-up ("differs from
'expert/sixmax=0/river=0' in more than the river options ... use --replay-all"), because A also changes the preflop
charts. Changes, all made before any hand was played:
1. Every run adds `--replay-all` (every hand is played in every world, not only hands with a river decision).
2. **K4 changes.** With `--replay-all`, A's hands without a river decision are compared with D0's and counted as
   pairing mismatches, but A legitimately differs preflop, so A's count is not a pairing check. The pairing check
   moves to a third world, D0b = `expert/sixmax=0/river=0/riverbet=solver`: the same bot as D0 (the first-bet rule
   does nothing with the river solve off), as a different arm string. Required: D0b minus D0 is exactly 0 on every
   deal, and D0b's pairing mismatches are 0. If not, the pairing is broken: run invalid. A's mismatch count is
   reported, not judged.
3. Pairs: `--pairs "A+D0b:D0"`. The stop rule becomes 3 h from the start of H1 (every hand is now played three
   times: the estimate is about 1 h 45 min, not measured).
Bars, the guess and the other controls are unchanged.

## What this does not show
- 25 bb, heads-up and SNG modes, human opponents.
- Speed in the game itself: the bench measures the solve's wall time (B3: median 0.077 s, p95 0.49 s per solve).
