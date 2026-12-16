# River solve only when facing a bet, ADVANCED's rule when the hero can bet: results

Pre-registration: `EXPECTED_RIVER_FIRST_BET.md` (06dd9d4). Code: 1a6799c (the switch, off by default) and f0ab76e
(a speed fix to the summary, output unchanged; see deviations). Raw outputs: `rfb_b1.json/.txt` (B1, expert field
50 bb) and `rfb_b2.json/.txt` (B2, intermediate field 50 bb). **B3 (intermediate field 100 bb) did not run**: the
stop rule (3 h) stopped the series after B2. **No default changes.**

## Arms (same deals, seed 17, 20,000 deals each, paired on the control C0)
- C0 = `expert/sixmax=1/river=0` (ADVANCED's river), the control.
- A = `expert/sixmax=1/river=1/riverbet=advanced`: the solve when the hero faces a bet, ADVANCED's rule (bet/check and
  size) when the hero can bet.
- T1 = `expert/sixmax=1/river=1` (the solve on every two-live river decision).
- TS = `expert/sixmax=1/river=scrambled` (positive control).

## Results (bb/100, paired 95% CI over 20,000 deals)
| run | field, depth | A minus C0 | A minus T1 | T1 minus C0 | TS minus C0 |
|---|---|---|---|---|---|
| B1 | expert, 50 bb | **+10.98 [+8.87, +13.10]** | +8.64 [+6.37, +10.92] | +2.34 [-0.49, +5.17] | -30.24 [-35.02, -25.46] |
| B2 | intermediate, 50 bb | **+13.04 [+10.16, +15.92]** | **+19.58 [+16.83, +22.33]** | -6.54 [-10.34, -2.74] | -49.31 [-55.05, -43.57] |
| B3 | intermediate, 100 bb | running (expected below) | running | running | (not planned) |
| B3 expected | written 2026-12-16 ~19:30 UTC, before the run | +18 (CI about +-5) | +20 (CI about +-4) | -2 (CI about +-6) | |

**B3 expected, the basis** (written before the run, at 93a5355): the 100 bb loss-source run (L2, seed 16) had T1
minus C0 -0.77, with -13.93 (less aggressive), -2.65 (more aggressive) and -4.25 (sizing) on the betting side. At
50 bb, A minus C0 was close to T1 minus C0 plus those betting-side losses, so at 100 bb: -0.77 + 13.93 + 2.65 + 4.25
= +20.1, rounded down to +18 for new deals and for the betting-side groups of B3 possibly being smaller. Expected bar
outcomes at 100 bb: bar 1 (A minus T1, lower CI > 0) pass, bar 2 (A minus C0, lower CI > 0) pass. B3 runs at origin
93a5355, same arms (A, T1; control C0), seed 17, 20,000 deals, `--loss-source`, cap 3 h from 19:29 UTC.

A minus T1 is the paired difference of the two per-deal lists (each treatment minus C0 on the same deal), recomputed
from the JSON (`results[].per_deal`); the bench prints the same pairs.

Absolute results (each world's own hero result, unpaired CI):
| run | C0 | A | T1 | TS |
|---|---|---|---|---|
| B1 expert field 50 bb | -2.08 [-13.01, +8.84] | +8.90 [-1.86, +19.66] | +0.26 [-10.45, +10.96] | -32.32 [-43.03, -21.61] |
| B2 intermediate field 50 bb | +90.14 [+75.81, +104.47] | +103.18 [+88.98, +117.38] | +83.60 [+69.68, +97.52] | +40.83 [+26.93, +54.74] |

## Bars
| bar | requirement | result |
|---|---|---|
| 1, A minus T1 > 0 against field I | lower CI > 0 at 50 bb AND 100 bb | **50 bb: pass** (+16.83); 100 bb: not measured |
| 2, A minus C0 > 0 against field I | lower CI > 0 at 50 bb AND 100 bb | **50 bb: pass** (+10.16); 100 bb: not measured |
| 3, must not break against field E (50 bb) | A minus C0 lower CI > -3.0 | **pass** (lower CI +8.87; A gains there too) |

**Verdict: incomplete.** Every bar that was measured passes, by wide margins, but bars 1 and 2 need 100 bb as well and
B3 did not run. None of the pre-registered outcome sentences can be stated as written. What can be stated: at 50 bb,
against both fields, A beats ADVANCED's river and the current solve, and it does not break against field E. The 100
bb run is the open item; a default change would in any case need the owner's decision and a held-out run.

## Where A's gain comes from (river divergence from C0, bb/100)
| label (C0 > A) | B1 expert 50 | B2 intermediate 50 | T1, B2, for comparison |
|---|---|---|---|
| call>fold (A folds where C0 calls) | +12.21 [+10.34, +14.07], 272 hands | +15.35 [+13.03, +17.67], 421 | +13.11 |
| call>bet (A raises where C0 calls) | +0.50 [-0.10, +1.11] | +2.89 [+1.76, +4.02] | +2.99 |
| fold>call (A calls where C0 folds) | -1.14 [-1.65, -0.64] | -2.64 [-3.34, -1.94] | -2.24 |
| fold>bet | -0.64 [-1.25, -0.03] | -2.11 [-3.01, -1.21] | -1.89 |
| bet>check, check>bet (betting decisions) | none | none | -14.25, -2.33 |
| sizing | +0.06 | -0.01 | -1.73 |
| bet>call (ADVANCED bet, then A's solve facing a raise) | -0.01 | -0.53 [-1.00, -0.07] | -0.33 |
| total | +10.98 | +13.04 | -6.54 |

As designed, A's river differs from C0 only where the hero faces a bet: no `bet>check` / `check>bet` hands, and the
`same` label carries exactly 0. Its gain is the solve's bluff-catching (mostly folding where ADVANCED calls), and it
no longer pays the betting losses T1 pays (-14.25 `bet>check`, -2.33 `check>bet`, -1.73 sizing in B2). In B2 the
gains roughly add up: T1 minus C0 (-6.54) plus T1's losses in the less-aggressive, more-aggressive and sizing groups (14.58 + 2.33 + 1.73 = 18.64) is +12.1,
against +13.04 measured. By line (B2), A's gain is in single-raised pots the hero opened (`open_called_hu` +12.45
[+9.63, +15.26]); by position it is spread over BTN, CO, HJ, SB and UTG (each +2.1 to +2.9), BB +0.18.

## Controls
| id | control | required | B1 | B2 |
|---|---|---|---|---|
| K1 | decomposition sum errors; records vs the bench's x | 0 / 0 | 0 / 0 | 0 / 0 |
| K1b | independent recompute from the raw records (a second parser) vs the bench | max diff ~0 | 1.4e-14 | 2.7e-13 |
| K2 | C0 absolute, field E, 95% CI contains 0 | yes | -2.08 [-13.01, +8.84]: yes | (field I) |
| K3 | TS minus C0 upper < 0; chips outside river-ending hands; share in hands with a TS solver decision | < 0 / 0 / >= 90% | -25.46 / 0 / 100% | -43.57 / 0 / 100% |
| K4 | pairing mismatches (every treatment) | 0 | 0 of 3,637 | 0 of 3,003 |
| K5 | alignment errors; unattributed decisions (every world) | 0 / 0 | 0 / 0 | 0 / 0 |
| K6 | chip errors; unfinished hands | 0 / 0 | 0 / 0 | 0 / 0 |
| K7 | hero river checks decided by the solve: A = 0, T1 > 0 (the instrument can see one); `river_bet_advanced` A > 0, T1 = 0; A's `river_solver` > 0 | as stated | A 0, T1 1,533; 2,742 / 0; 1,203 | A 0, T1 2,222; 7,008 / 0; 1,797 |

Before the code push: the switch's unit tests (`tests/test_river_first_bet.py`, 8 tests) and the existing suites
(loss source, golden master, bench expert options, river multiway, freq range, range fit, river solver, expert bot:
168 passed, 12 skipped, the real-binary tests, as the solver path was unset), plus the script-style bot tests
(strategy, games) passed. **Mutation check:** with the switch forced to always-solver (`_expert_river_bet` returning
`solver`), 3 of the 8 new tests failed (the routing test, the environment-setting test and the bench K7 test); the
file was restored and checked with diff. The K7 count was also run on the earlier loss-source run L3 (no A world):
T1 126 and TS 120 solver checks on its first 1,500 deals, so the count can be non-zero.

## Against the written guess
| quantity | guess | measured | |
|---|---|---|---|
| A minus T1, I 50 | +12 (+-3) | +19.58 [+16.83, +22.33] | larger than guessed, outside my interval |
| A minus T1, I 100 | +9 | not run | |
| A minus C0, I 50 | +4 (+-3) | +13.04 [+10.16, +15.92] | much larger; I expected the split not to add up and it roughly did |
| A minus C0, I 100 | +8 | not run | |
| A minus C0, E 50 | +5 (+-3) | +10.98 [+8.87, +13.10] | larger |
| T1 minus C0, E 50 / I 50 | +3 / -8 | +2.34 / -6.54 | as guessed (replicates the loss-source runs on new deals) |
| TS minus C0, E 50 / I 50 | -28 / -45 | -30.24 / -49.31 | close |
| C0 absolute, E 50 | about 0 | -2.08 [-13.01, +8.84] | as guessed |
| bars | 1 pass both; 2 pass 50, fail 100; 3 pass | 1, 2 pass at 50; 3 pass; 100 bb not measured | the 100 bb part cannot be scored |
| split | almost all in facing-a-bet labels | yes: call>fold, call>bet; betting labels absent | as guessed |
| wall time | ~2.0 h for three runs | 2 h 40 min for two runs | the machine was busier and the summary was slow (deviations) |

Where I was wrong: I read the split as a set of interacting effects and discounted its sum. Measured, A minus C0 at 50
bb is close to "T1 minus C0, plus the betting losses T1 no longer pays".

## Deviations
1. **B3 not run.** B1 took 67.2 min (16:43:17 to 17:50:31 UTC, estimate 22) and B2 92.7 min (17:50:32 to 19:23:15,
   estimate 43). B3's projection (B2's time x 54/43 = 116 min) ended after the 3 h deadline (19:43:17), so it was not
   started. Observed: the worker phase ran at about half the speed of the earlier loss-source runs while other jobs shared the machine (cause not measured further),
   and the summary of B1 was slow (next item).
2. **Code change between runs.** The loss-source summary was quadratic (a default row of 20,000 zeros was built for
   every hand: `dict.setdefault` evaluates its default eagerly). B1's summary ran for about 25 to 35 minutes after its
   workers finished. f0ab76e builds each row once; the output is unchanged: old and new summaries compared equal (`==`
   on the whole result) on the first 1,500 deals of L3, and the loss-source and first-bet tests passed before its
   push (17:45:58). B1 ran at 1a6799c, B2 at f0ab76e (each run's commit is in its log line).
3. **The run script broke after B2.** I edited the runner (to add the stop-rule check before B3) while it was
   running; bash reads a script as it goes, so after B2 finished it read a broken line and exited. B2's outputs were
   already written (exit 0 at 19:23:15). The stop-rule check was then applied by hand at 19:23:37 with the same
   numbers. No results were affected.
4. The prereg's run-time estimate (~2.0 h) was wrong by more than the margin it needed; it did not cut deals.

## What this does not show
- 100 bb (B3), 25 bb, other fields, human opponents.
- The locked-calling solve (second arm, not run: the solver has no node locking).
- A held-out confirmation: any default change needs one, and the owner's decision.
