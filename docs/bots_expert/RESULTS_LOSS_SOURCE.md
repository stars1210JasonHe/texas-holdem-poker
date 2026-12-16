# Where the EXPERT bot's result against the INTERMEDIATE field comes from: results

Pre-registered in `EXPECTED_LOSS_SOURCE.md` (64c3f9d, pushed 2026-12-16 13:54:32 UTC, before any code or run for
it; its "Written ~14:00 UTC" line is a few minutes late, the push time is the record). Instrument: 786c87f (pushed
14:06:10 UTC, before the runs). Runs: 14:06 to 16:19 UTC, all at 786c87f, in the pre-registered order L3, L1, L2.
Seed 16 (new), 40 chunks, 6 workers, 20,000 deals, warm-up 400, `--loss-source`, `POKER_PFSOLVE_THREADS=2`, CPU
solver, default time cap. Raw output: `loss_l1..l3.json` / `loss_l1..l3.txt` in this folder (3979a26), with one
record per hero hand and world. The `out` path in each JSON was rewritten to the committed file name; nothing else
changed. No bot changed; no default changed.

## Verdict as written
- **Q1, absolute: the EXPERT wins against field I at both depths, by a lot.** Control C0 (river=0) against five
  INTERMEDIATE bots: **+79.1 bb/100 [+64.8, +93.4] at 50 bb, +100.3 [+78.9, +121.7] at 100 bb.** So the bar-2 "loss"
  of `RESULTS_MULTIWAY.md` / `RESULTS_FREQ_RANGE.md` is a loss **relative to ADVANCED's river only**: the river
  solve makes a winning bot win a little less (-8.2 bb/100 at 50 bb here; -0.8, not distinguishable from 0, at
  100 bb).
- **Q2, relative (T1 minus C0, field I): the leading mechanism is "less aggressive" at both depths**: the solve
  checks (or calls) where ADVANCED bets (or raises). 50 bb: -14.3 [-16.3, -12.3]; 100 bb: -13.9 [-17.4, -10.4].
  Two smaller groups also have upper < 0 at both depths: **sizing** (-3.4 / -4.3) and **more aggressive** (-2.8 /
  -2.7). Against them stands a large gain in **bluff-catch** (+10.3 / +13.1: almost all `call>fold`, the solve
  folding where ADVANCED called). The groups offset, so their shares of the total exceed 100% (at 50 bb: less
  aggressive 174% of the -8.21, sizing 41%, more aggressive 34%, bluff-catch -125%). **Leading line at 50 bb:
  `open_called_hu`** (-8.90 [-12.50, -5.29], 108% of the total); at 100 bb not resolved (-4.35 [-10.71, +2.02]).
- **Q3, the same seat played by INTERMEDIATE: no position flagged.** C0 minus REF is positive in every position at
  both depths (smallest: CO +7.5 [+2.7, +12.4] at 50 bb, +6.9 [+0.2, +13.5] at 100 bb).
- **Which component next, by the rule: the river solve's play against non-equilibrium opponents, mechanism "less
  aggressive" (missed thin value against players who call too much), with sizing second.** The preflop chart and
  ADVANCED's flop/turn are not implicated by Q2 (they play identically in both worlds), and Q3 flags no seat.

## Controls (all hold)
| id | control | required | L3 (E 50) | L1 (I 50) | L2 (I 100) |
|---|---|---|---|---|---|
| K1 | deals whose label sums differ from the total (any world, any dimension); deals whose records' T-C differs from the bench's x | 0 and 0 | 0, 0 | 0, 0 | 0, 0 |
| K2 | C0 absolute in field E, 95% CI contains 0 (known answer 0 by symmetry) | contains 0 | +1.77 [-9.04, +12.59] | n/a | n/a |
| K3 | TS minus C0: upper < 0; part outside river-ending hands; share in hands with a TS `river_solver` decision | < 0; exactly 0; >= 90% | -29.88 [-34.78, -24.97]; 0 chips; 100% | -47.94 [-53.52, -42.35]; 0 chips; 100% | (no TS, as planned) |
| K4 | pairing mismatches | 0 | 0 of 3,640 / 3,640 | 0 of 2,998 / 2,998 | 0 of 2,984 |
| K5 | hands with decisions not aligned with the log; `unattributed` EXPERT decisions | 0 and 0 | 0, 0 (every world) | 0, 0 (every world) | 0, 0 (every world) |
| K6 | chip errors, unfinished hands | 0 | 0, 0 | 0, 0 (REF too) | 0, 0 (REF too) |

K3 also held for T1 in every run (0 chips outside river-ending hands, 100% in hands with a solver decision), as it
must by construction. Second recomputation: a separate script (not committed) parses the raw record strings with its
own code and recomputes every absolute, treatment-minus-control and control-minus-reference table below (totals,
position, line, end, last, divergence, groups); the largest difference from the bench's summary is 1.2e-14 (L3),
3.1e-13 (L1), 2.6e-13 (L2) bb/100. Both pieces of code were written by the same author: the agreement checks the
arithmetic, not the label definitions; the labels are checked by the unit tests and by K3.

## Estimators
Unit: the deal (2 hero hands). For a per-deal quantity v: bb/100 = 50 x mean(v), 95% CI = 50 x (mean +- 1.96
sd/sqrt(20,000)). A label's number is its **contribution** to the total (contributions add up to the total), not a
per-hand rate. Q1: v = C0's net. Q2: v = T1 net minus C0 net (line and position are the same in both worlds; the
divergence label is one per hand). Q3: v = C0 net minus REF net (position is the same seat in both worlds). Worked
check, L1 C0 absolute: sd per deal 20.64 bb (the summary's `sd_per_deal_bb`; the recomputation gives the same CI), 1.96 x 50 x 20.64 / sqrt(20000) = 14.30, so
+79.07 +- 14.30 = [+64.77, +93.37].

## Q1: absolute results (bb/100, 95% CI)
| world | E 50 bb (L3) | I 50 bb (L1) | I 100 bb (L2) |
|---|---|---|---|
| C0 (river=0) | +1.77 [-9.04, +12.59] | **+79.07 [+64.77, +93.37]** | **+100.31 [+78.89, +121.72]** |
| T1 (river=1) | +4.89 [-5.63, +15.41] | +70.86 [+57.00, +84.71] | +99.54 [+78.34, +120.74] |
| TS (river=scrambled) | -28.10 [-38.65, -17.55] | +31.13 [+17.39, +44.88] | - |
| REF (INTERMEDIATE hero) | - | -3.16 [-14.12, +7.81] | -2.51 [-21.84, +16.83] |
| C0 minus REF (paired) | - | +82.22 [+69.97, +94.47] | +102.81 [+83.89, +121.74] |

Even the scrambled-board river (the negative control, a solve on the wrong board) wins against field I in absolute
terms (+31). REF is close to 0, as expected for an INTERMEDIATE among INTERMEDIATEs.

### C0 by position: absolute, and C0 minus REF (Q3)
| position | C0 abs, I 50 | C0 - REF, I 50 | C0 abs, I 100 | C0 - REF, I 100 | C0 abs, E 50 |
|---|---|---|---|---|---|
| BTN | +18.64 [+12.21, +25.06] | +11.83 [+6.28, +17.38] | +28.48 [+19.05, +37.91] | +20.35 [+11.71, +28.99] | +1.06 [-3.65, +5.76] |
| SB | +7.98 [+0.72, +15.25] | +19.97 [+14.23, +25.71] | +1.09 [-10.50, +12.68] | +18.68 [+8.98, +28.39] | +1.57 [-4.11, +7.26] |
| BB | +16.24 [+10.01, +22.48] | +26.26 [+21.67, +30.86] | +27.53 [+17.20, +37.86] | +39.44 [+30.85, +48.04] | -2.25 [-8.56, +4.05] |
| UTG | +11.09 [+6.31, +15.87] | +8.86 [+4.22, +13.51] | +11.28 [+4.98, +17.58] | +7.64 [+1.54, +13.74] | +2.95 [-0.63, +6.53] |
| HJ | +11.79 [+6.74, +16.84] | +7.78 [+3.14, +12.41] | +16.45 [+9.42, +23.48] | +9.85 [+3.41, +16.29] | -2.02 [-5.82, +1.78] |
| CO | +13.32 [+8.03, +18.62] | +7.52 [+2.65, +12.40] | +15.47 [+8.36, +22.59] | +6.85 [+0.21, +13.48] | +0.47 [-3.92, +4.86] |

Q3: no position has upper < 0, so no flag. The largest edges over an INTERMEDIATE in the same seat are in the
blinds (BB, then SB), not on the button.

### C0 absolute by preflop line (descriptive)
| line | I 50 | I 100 | E 50 |
|---|---|---|---|
| open_called_hu | +74.04 [+63.37, +84.70] | +86.69 [+72.19, +101.18] | +4.21 [-1.19, +9.62] |
| open_called_mw | +12.14 [+5.91, +18.38] | +19.95 [+10.76, +29.14] | -0.82 [-3.43, +1.80] |
| limp_pot | +13.02 [+8.46, +17.58] | +19.29 [+12.02, +26.55] | 0 (none) |
| called_open_hu | -3.03 [-5.22, -0.84] | -5.35 [-9.45, -1.25] | -1.89 [-7.19, +3.42] |
| called_open_mw | +0.34 [-1.71, +2.40] | +1.69 [-2.01, +5.39] | -0.59 [-4.19, +3.01] |
| **3bet_pot** | **-12.85 [-18.24, -7.46]** | **-17.28 [-26.98, -7.58]** | +6.51 [-0.81, +13.83] |
| open_won | +0.39 [+0.32, +0.45] | +0.40 [+0.33, +0.47] | +7.65 [+7.34, +7.96] |
| pf_fold | -4.97 [-5.13, -4.82] | -5.07 [-5.23, -4.92] | -14.37 [-14.63, -14.10] |
| walk, other | about 0 | about 0 | walk +1.07 |

`pf_fold` is negative by construction (blinds posted and folded); `open_won` is near 0 against field I because
INTERMEDIATE players rarely fold to an open. The one line that loses money against field I in absolute terms is
`3bet_pot`; see "Exploratory" below.

## Q2: T1 minus C0 (the river solve against ADVANCED's river)
| quantity | E 50 (L3) | I 50 (L1) | I 100 (L2) |
|---|---|---|---|
| total | +3.11 [+0.24, +5.98] | **-8.21 [-11.88, -4.55]** | -0.77 [-7.35, +5.82] |
| line `open_called_hu` | +2.32 [+0.42, +4.22] | **-8.90 [-12.50, -5.29]** | -4.35 [-10.71, +2.02] |
| line `called_open_hu` | +1.74 [-0.19, +3.66] | +0.41 [-0.15, +0.98] | +0.29 [-0.79, +1.36] |
| line `3bet_pot` | -0.94 [-2.06, +0.18] | +0.27 [-0.05, +0.59] | +3.29 [+1.94, +4.64] |
| position SB | -1.22 [-2.65, +0.21] | **-6.62 [-8.58, -4.66]** | **-5.07 [-8.92, -1.22]** |
| position BTN | +0.91 [-0.19, +2.02] | **-2.62 [-4.29, -0.95]** | **-4.49 [-7.43, -1.54]** |
| position BB | +1.17 [-0.44, +2.78] | +0.37 [-0.19, +0.93] | +0.37 [-0.75, +1.49] |
| position UTG | -0.10 [-0.89, +0.70] | +0.47 [-0.96, +1.91] | +2.96 [+0.67, +5.25] |
| position HJ | +1.22 [+0.18, +2.27] | -0.31 [-1.74, +1.13] | +3.40 [+0.82, +5.97] |
| position CO | +1.13 [+0.15, +2.10] | +0.49 [-0.92, +1.90] | +2.06 [-0.54, +4.65] |

All other lines are 0 by construction (no two-live river decision) or below 0.3 in size.

### By river divergence (where the hero's river play first differs)
Groups as pre-registered; `n` = replayed hands with that label in L1 / L2; per-hand mean = contribution x 20,000 /
50 / n.

| group / label | E 50 | I 50 | n (I 50) | per hand (I 50) | I 100 | n (I 100) |
|---|---|---|---|---|---|---|
| **less aggressive** | -6.14 [-7.70, -4.58] | **-14.31 [-16.34, -12.28]** | | | **-13.93 [-17.44, -10.41]** | |
| `bet>check` | -5.96 [-7.51, -4.42] | -14.00 [-15.99, -12.00] | 785 | -7.1 bb | -12.27 [-15.45, -9.10] | 808 |
| `bet>call` | -0.18 [-0.38, +0.03] | -0.31 [-0.69, +0.07] | 16 | | -1.65 [-3.17, -0.13] | 33 |
| **more aggressive** `check>bet` | -0.94 [-1.94, +0.07] | -2.77 [-3.82, -1.71] | 560 | -2.0 bb | -2.65 [-3.92, -1.39] | 547 |
| **sizing** | -0.86 [-1.72, -0.00] | -3.39 [-4.74, -2.03] | 790 | -1.7 bb | -4.25 [-7.35, -1.15] | 1,063 |
| **bluff-catch** | +11.03 [+9.11, +12.95] | +10.30 [+8.19, +12.41] | | | +13.11 [+10.57, +15.65] | |
| `call>fold` | +12.02 [+10.15, +13.89] | +12.12 [+10.09, +14.15] | 333 | +14.6 bb | +15.48 [+13.07, +17.89] | 321 |
| `fold>call` | -0.99 [-1.43, -0.55] | -1.82 [-2.37, -1.26] | 57 | | -2.37 [-3.16, -1.58] | 56 |
| other (`call>bet`, `fold>bet`) | -0.04 [-0.76, +0.68] | +1.61 [+0.34, +2.87] | 191 / 11 | | +7.07 [+3.43, +10.71] | 155 / 9 |
| same | +0.06 [-0.26, +0.39] | +0.34 [-0.15, +0.84] | 10,004 | | -0.12 [-0.67, +0.43] | 9,747 |

Observed:
- The solve's **gain from folding where ADVANCED calls is the same in both fields** (`call>fold` +12.0 in E, +12.1
  in I at 50 bb). What differs between the fields is the **cost of checking where ADVANCED bets**: -6.0 in E,
  -14.0 in I (per hand -4.6 bb in E, -7.1 bb in I). Against field E the fold gain outweighs it (+3.1 total);
  against field I it does not (-8.2).
- `sizing` and `check>bet` (the solve bets where ADVANCED checks) cost 2-4 bb/100 each in field I and about 1 in
  field E.
- At 100 bb the solve also gains from raising where ADVANCED only called (`call>bet` +8.9), which is why the total
  there is not distinguishable from 0 even though the less-aggressive loss is as large as at 50 bb.
- By position, the loss sits in the **SB** (the SB opens and is called; it acts first on every street after the
  flop, so it is out of position on the river) and on the **BTN**; UTG, HJ and CO are 0 or positive.

Hypothesized, not measured: ADVANCED value-bets thinner against a table it reads as loose (`value_loose`), and the
INTERMEDIATE callers pay those bets off. The solve plays the river as if the caller defended like an equilibrium
player and so checks those hands. `RESULTS_FREQ_RANGE.md` showed that a better PREFLOP range does not fix this, so
the gap is in the river behaviour assumed for the opponent (its river calling), not in its preflop range. The
fold side of the solve (`call>fold`) is worth keeping in both fields.

## Exploratory (not pre-registered; descriptive only)
1. **Divergence x position** (T1 minus C0, from the raw records): at 50 bb, `bet>check` costs in every position
   (SB -4.37 [-5.80, -2.95], BTN -3.36, HJ -2.40, CO -2.27, UTG -1.64), and `call>fold` gains in every position.
   The SB's larger total comes from its higher volume of river decisions plus `sizing` (-1.87 [-2.75, -1.00]) and
   `check>bet` (-1.52 [-2.12, -0.92]) there. At 100 bb, the SB's `sizing` (-2.89 [-5.18, -0.59]) is the largest SB
   item, and its `bet>check` is -0.57 [-3.20, +2.06].
2. **3-bet pots lose in absolute terms against field I**: C0 -12.85 bb/100 (50 bb) and -17.28 (100 bb), against
   +6.51 in field E; C0 minus REF in that line (contribution form) -13.22 and -18.28. At 50 bb, 795 C0 hands, -6.5 bb
   per hand; the hero never won a 3-bet pot before the river; by end: showdown -3.60, all-in on the turn -2.86, fold
   preflop -1.67, others smaller; by the last decision's source: river ADVANCED -4.24, preflop chart -3.82, turn
   ADVANCED -3.72, flop ADVANCED -2.20. REF's own 3-bet pots sum to about +0.4 at 50 bb. Hypothesis, not measured:
   INTERMEDIATE re-raises only for value (`bot.py _intermediate_strategy`: a raise needs strength, its preflop equity
   against one random hand, above 0.75, or above 0.62 with probability 0.4), and calls a raise whenever its equity
   beats the pot odds, so its 3-bets are strong and it rarely folds to the hero's 3-bet; the chart's continuing
   range against a 3-bet, and its own 3-bets, assume an equilibrium opponent. This is the one place where the EXPERT does worse than its own average in
   absolute terms. It is small next to the +79 / +100 total. It would need its own pre-registration: the records
   cannot tell who made the first raise in a 3-bet pot.

## Against the written guess
| quantity | guessed | observed |
|---|---|---|
| C0 absolute, E 50 (K2) | 0, CI about +-8 | +1.77, CI +-10.8 |
| C0 absolute, I 50 | +30 (+10 to +60), CI about +-10 | **+79.07** [+64.77, +93.37]: far above the guessed range |
| C0 absolute, I 100 | +35 (+10 to +70), CI about +-15 | **+100.31** [+78.89, +121.72]: above the range |
| REF absolute, I 50 / 100 | about 0 (+-10) | -3.16 / -2.51 |
| C0 minus REF, CI width | about 2/3 of C0's | 86% / 88% of C0's (+-12.3 vs +-14.3; +-18.9 vs +-21.4): pairing helps little |
| Q3 flagged positions | none; largest edges BTN and CO, smallest in the blinds | none; but the largest edges are in the **blinds** (BB, SB) and the smallest on CO: the opposite |
| T1 - C0, E 50 | +3 (+-3) | +3.11 [+0.24, +5.98] |
| T1 - C0, I 50 / I 100 | -7 (+-4) / -5 (+-7) | -8.21 [-11.88, -4.55] / -0.77 [-7.35, +5.82] |
| TS - C0, E / I | -25 / -30 | -29.88 / -47.94 |
| leading line, I 50 | `open_called_hu`, >= 80% | `open_called_hu`, 108% |
| divergence groups, I 50 | less aggr. ~-3, more aggr. ~-2.5, bluff-catch ~-1.5, sizing ~0 | less aggr. **-14.31**, more aggr. -2.77, bluff-catch **+10.30** (a gain, not a loss), sizing -3.39 |
| leading mechanism | not resolved between less and more aggressive | resolved: **less aggressive**, at both depths |
| position split of T1 - C0 | in the opening seats, little in the blinds | in the **SB** and BTN; UTG / HJ / CO about 0 or positive |
| plain verdict | EXPERT wins absolutely; loss relative to ADVANCED's river, `open_called_hu`, equilibrium river vs callers; next: the river solve's strategy against non-equilibrium opponents | as guessed in direction; the mechanism is specifically missed value (checking where ADVANCED bets), partly offset by better folds |
| wall time | ~2.0 h | 2 h 13 min (L3 18.3, L1 50.3, L2 64.1 min) |

## Deviations from the pre-registration
- None in the runs, specs, seed, deal count or order. The 3 h stop rule did not fire.
- The pre-registration's time line ("~14:00 UTC") is later than its push (13:54:32 UTC).
- Shares of the total for the Q2 groups exceed 100% because the groups have opposite signs; the rule asked for
  shares and they are reported as computed.
- At 100 bb the T1 total is not distinguishable from 0; the rule reads the groups regardless, and the leading
  group is the same as at 50 bb.
- The two exploratory analyses above were not pre-registered and carry no verdict.

## What this leads to
No default changes. By the pre-registered rule the next component is the **river solve against non-equilibrium
opponents, its betting decisions** (checking hands that ADVANCED value-bets; then sizing). The data point to a
specific next arm. It is a hypothesis to pre-register, not a measured result: a river policy that keeps the solve's
decisions when the hero faces a bet (where it gains in both fields) and uses ADVANCED's betting rule (or a solve
with the opponent's river calling locked to observed frequencies) when the hero is first to bet. Whether the gains
and losses above would add up under such a hybrid is not known: the divergence groups are first differences in one
hand, not separable policies. Second candidate, smaller and exploratory: the preflop chart's 3-bet lines against a
player who 3-bets only premium hands.

## What was not measured
- Which preflop or flop/turn component makes the EXPERT's large edge over INTERMEDIATE (Q3 cannot split it).
- Who made the first raise in a 3-bet pot (not in the records).
- Why the solve chooses differently (the divergence label says where, not why).
- 25 bb; other fields (ADVANCED, BEGINNER, mixed); human opponents.
