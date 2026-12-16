# River solve only when facing a bet, ADVANCED's rule when the hero can bet: pre-registration

Written 2026-12-16 ~16:30 UTC, before any code or run for it. The commit and its push time are the record.
Follows `RESULTS_LOSS_SOURCE.md` (3278b61). There, against the INTERMEDIATE field, the river solve (T1 =
`expert/sixmax=1/river=1`) lost to the control's river (C0 = `expert/sixmax=1/river=0`, ADVANCED's river rule):
-8.21 bb/100 [-11.88, -4.55] at 50 bb, -0.77 [-7.35, +5.82] at 100 bb. Split by where the hero's river play first
differs, the solve loses when it is the one who can bet (checking where ADVANCED bets: -14.0 / -12.3; sizing -3.4 /
-4.3; betting where ADVANCED checks -2.8 / -2.7) and gains when it faces a bet (folding where ADVANCED calls: +12.1
/ +15.5). The same split in the EXPERT field: -6.0 (checking where ADVANCED bets) and +12.0 (folding where ADVANCED
calls). This file tests the combination the split points to. **No default changes in this work, whatever the
outcome.**

## The arm
**A = `expert/sixmax=1/river=1/riverbet=advanced`.** On the river, whenever the live solve would be used:
- the hero **faces a bet** (amount to call > 0): the solve decides, exactly as T1 (including after the hero's own
  bet was raised; a line the solve's tree cannot map falls back to ADVANCED, as in T1);
- the hero **can bet** (amount to call = 0: first to act, or checked to): ADVANCED decides, bet or check **and its
  bet size** (`bot.py _advanced_strategy`), and the solver is not called. Counted as `river_bet_advanced`.
Everything else is T1: the same charts, ranges (chart), solver, tree, accuracy target and time cap. A river with
three or more live players plays ADVANCED in every world, as before.
The setting: the side option `riverbet=advanced` (bench) and `POKER_EXPERT_RIVER_BET=advanced` (environment);
default `solver` = today's behaviour. With the default nothing changes; the golden master and every existing test
must pass unchanged.

**Second arm, not run.** A solve with the opponent's river calling locked to its observed frequencies needs node
locking in the solver. The solver's command-line interface has none (it takes two ranges, a tree and a board), and
building it is a separate piece of work. Only A runs here.

Why the gains need not add up (written before the data): the split's groups are where the two worlds' river play
first differs in one hand, not separable policies. In A, when ADVANCED checks and the opponent bets, the solve faces
a bet after a check that its own strategy might not have made, with a range that assumes its own checking range; when
ADVANCED bets and is raised, the solve's tree has to hold ADVANCED's size (else ADVANCED plays).

## Benchmark
`tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 17 --chunks 40 --workers 6 --deals 20000
--warmup 400 --loss-source`, `POKER_PFSOLVE_THREADS=2`, CPU solver, default time cap. **Seed 17: new deals** (13-16
used before). One bench at a time. TS = `expert/sixmax=1/river=scrambled`; field E = `expert/sixmax=1/river=0`,
field I = `intermediate`. The bench reports each treatment minus C0 and every pair of treatments, paired on the
same deals.

| run | order | options | treatments (control C0) |
|---|---|---|---|
| B1 | 1st | `--stack-bb 50 --field E --pairs A+T1+TS:C0` | A, T1, TS |
| B2 | 2nd | `--stack-bb 50 --field I --pairs A+T1+TS:C0` | A, T1, TS |
| B3 | 3rd | `--stack-bb 100 --field I --pairs A+T1:C0` | A, T1 |

B1 runs first: it carries the must-not-break control and the known answer, and is the shortest.
**Run time estimate** from the loss-source runs (L3 18.3, L1 50.3, L2 64.1 min; minus their reference world, about
14 and 18 min, plus one more treatment world, about 4 / 7 / 8 min): B1 ~22 min, B2 ~43 min, B3 ~54 min, **~2.0 h**,
under the 3 h budget, so the deal count is not cut. **Stop rule:** if the total wall time passes 3 h, the running
bench is stopped and the results report the runs that finished.

## Pass bars (bb/100, paired 95% CI over 20,000 deals)
- **Bar 1, the fix works against field I:** A minus T1, lower CI > 0, at 50 bb AND at 100 bb.
- **Bar 2, it beats the default river against field I:** A minus C0, lower CI > 0, at 50 bb AND at 100 bb.
- **Bar 3, must not break against field E (50 bb):** A minus C0, lower CI > -3.0 (the allowed loss: 3 bb/100;
  for scale, T1 minus C0 there was +3.11 [+0.24, +5.98] and +2.9 [+0.0, +5.7] in earlier runs).

Outcomes, written before the data:
- bars 1, 2, 3 pass → "A beats both rivers against field I and does not break against field E": a candidate for
  a default change, which needs a separate decision by the project owner and a held-out confirmation run; not done
  here.
- bars 1 and 3 pass, bar 2 fails → "A recovers the solve's loss but does not beat ADVANCED's river against field
  I": no candidate; the next step is the facing-a-bet side alone, or a different opponent model.
- bar 1 fails → "the split did not translate into a policy": the gains and losses were not separable; report the
  new split and stop this line.
- bar 3 fails (whatever else) → "breaks against field E": not a candidate.

## Controls (as in `EXPECTED_LOSS_SOURCE.md`, plus the switch)
| id | control | required | if it fails |
|---|---|---|---|
| K1 | decomposition sums; records' treatment-minus-control vs the bench's x | 0 and 0 in every run | instrument wrong: no verdict, fix, re-run |
| K2 | known answer: C0 absolute in field E (B1), 95% CI | contains 0 | absolute numbers flagged; bars stand (they are paired differences) |
| K3 | positive control: TS minus C0 (B1, B2) | upper < 0; 0 chips outside river-ending hands; >= 90% of it in hands with a TS solver decision | labelling or pairing wrong: no verdict |
| K4 | pairing mismatches, every treatment | 0 | run invalid |
| K5 | decision/log alignment errors; `unattributed` decisions | 0 and 0 | the source split is not read |
| K6 | chip errors, unfinished hands | 0 | run invalid |
| K7 | the switch: in A's world, hero river `check` actions decided by the solve (a check is only possible with nothing to call) | 0, while T1's world has > 0 (the instrument can see one); A's `river_bet_advanced` > 0 and T1's = 0; A's `river_solver` > 0 | A did not run as specified: no verdict for A |

Unit tests before the code push: the switch routes a river decision with nothing to call to ADVANCED (no solver
call, `river_bet_advanced` 1) and one facing a bet to the solve; the default and `solver` behave as today; the bench
accepts `riverbet` as a river-only option. **Mutation check:** the switch forced to always-solver must make a test
fail. The golden master and the existing tests must pass.

## Written guess (before any data)
| quantity | guess |
|---|---|
| A minus T1, I 50 / I 100 | +12 (CI about +-3) / +9 (CI about +-5) |
| A minus C0, I 50 / I 100 | +4 (CI about +-3) / +8 (CI about +-6) |
| A minus C0, E 50 | +5 (CI about +-3) |
| T1 minus C0, E 50 / I 50 / I 100 (replication on new deals) | +3 / -8 / -2 |
| TS minus C0, E 50 / I 50 | -28 / -45 |
| C0 absolute, E 50 | about 0 |
| bars | bar 1 pass at both depths; bar 2 pass at 50 bb, not at 100 bb (CI too wide); bar 3 pass |
| outcome guessed | "A recovers the solve's loss but does not beat ADVANCED's river against field I" (bar 2 fails at 100 bb) |
| split of A minus C0 in field I | almost all of it in facing-a-bet labels (`call>fold`, `call>bet`), the betting labels near 0 |
| wall time | ~2.0 h |

## What this will not measure
- Fields other than EXPERT and INTERMEDIATE, 25 bb, human opponents.
- The locked-calling solve (not run, see above).
- Whether a confirmation on held-out deals would hold: any default change needs one.
