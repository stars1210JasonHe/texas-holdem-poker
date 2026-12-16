# Opponent ranges from observed preflop frequencies, with an oracle-range ceiling: results

Pre-registered in `EXPECTED_FREQ_RANGE.md` (4ea7e46, pushed 2026-12-16 09:47:54 UTC, before any code or run for
it). Implementation: f14f5e5 (pushed 2026-12-16 10:54:28 UTC, before the sample check and the runs). Sample check
10:54-10:58 UTC, runs 10:58 to 13:24 UTC, all at commit f14f5e5, in the pre-registered order G1, G2, G3, G4. Seed
15, 40 chunks, 6 workers, 20,000 deals, warm-up 400, `--range-fit`, `POKER_PFSOLVE_THREADS=2`, default time cap,
CPU solver. Raw output: `freq_g1..g4.json` / `freq_g1..g4.txt` in this folder (6ded511). The `out` path in each
JSON was rewritten to the committed file name; nothing else changed.

## Verdict as written: outcome 4, "a correct preflop range does not recover the loss". T-freq bar 1 PASS, bar 2 FAIL; Improvement not met; Ceiling not met. No default changes.
All controls hold, so the verdict is read. T-freq wins against the EXPERT field (F-50e +3.15 [+0.30, +6.01],
F-100e +7.08 [+1.20, +12.95]) and fails bar 2 against the INTERMEDIATE field (F-50i -9.08 [-12.91, -5.26],
F-100i -3.49 [-10.27, +3.29]). Giving the solve the frequency range does not beat giving it the chart range against
field I (F-M -1.82 [-3.83, +0.18] at 50 bb, +0.77 [-2.81, +4.34] at 100 bb). Giving it INTERMEDIATE's own preflop
call rule (the oracle) does not either: O-M -2.00 [-3.78, -0.23] at 50 bb, a measurable loss, and -0.52
[-3.71, +2.67] at 100 bb. Both new ranges fit the opponent's actual hand much better than the chart (mean tail mass
on the changed line: chart 0.769 / 0.768, freq 0.577 / 0.577, oracle 0.500 / 0.500 at 50 / 100 bb), and neither
better fit turned into money.

As pre-registered for outcome 4: the range-fit gain link of `RESULTS_RANGE_FIT.md` was not causal, range work
stops, and the next step is the strategy question (the solve's play against non-equilibrium players).
`POKER_EXPERT_6MAX` stays 0, `POKER_EXPERT_RIVER` stays off and `POKER_EXPERT_RIVER_RANGES` stays `chart`.

One reading of the rule's scope, kept separate from the verdict: the oracle is INTERMEDIATE's range at its preflop
call. Neither arm conditions the opponent's range on its flop and turn actions, so "correct preflop range" is what
was tested, which is how outcome 4 is worded. A river range that follows the intermediate's own postflop rule was
not tested (see "What was not measured"). I do not think a bar or control is mis-specified; the verdict stands as
written.

## Sample check (before any scored run)
One chunk (chunk 0) of warm-up only, 50 bb, warm-up 400, counts of the control hero (`--sample-check`, files not
committed; the same warm-up is chunk 0 of G1 / G2).

| field | n per opponent (5 opponents) | median | quartiles |
|---|---|---|---|
| E | 50, 124, 128, 198, 229 | 128 | 124 / 198 |
| I | 9, 25, 41, 78, 115 | 41 | 25 / 78 |

The field-I median, 41, is not below 15, so **every run used warm-up 400** (the rule's other branch, 1,000, did
not apply).

## Arms
x = per deal, the sum over the hero's 2 hands of (treatment hero net - control hero net) in bb. bb/100 = 50 x
mean(x). CI = mean +- 1.96 x 50 x sd / sqrt(deals). I recomputed every mean, sd and CI below from the per-deal lists
in the JSONs with my own code (separate from the bench's summary); every one matches the bench's printed value.

| arm | run | treatment vs control C0 | field | deals | mean bb/100 | sd/deal (bb) | half-width = 1.96*50*sd/sqrt(n) | 95% CI | bar | result |
|---|---|---|---|---|---|---|---|---|---|---|
| F-50e | G1 | T-freq | E | 20,000 | +3.15 | 4.119 | 2.85 | [+0.30, +6.01] | bar 1: lower > 0 | pass |
| F-100e | G3 | T-freq | E | 20,000 | +7.08 | 8.474 | 5.87 | [+1.20, +12.95] | bar 1: lower > 0 | pass |
| F-50i | G2 | T-freq | I | 20,000 | -9.08 | 5.518 | 3.82 | [-12.91, -5.26] | bar 2: lower > 0 | **fail** |
| F-100i | G4 | T-freq | I | 20,000 | -3.49 | 9.785 | 6.78 | [-10.27, +3.29] | bar 2: lower > 0 | **fail** |
| O-50i | G2 | T-oracle | I | 20,000 | -9.26 | 5.429 | 3.76 | [-13.03, -5.50] | reported as bar 2 | fail |
| O-100i | G4 | T-oracle | I | 20,000 | -4.78 | 9.781 | 6.78 | [-11.56, +2.00] | reported as bar 2 | fail |
| M-50e | G1 | T-chart | E | 20,000 | +2.89 | 4.120 | 2.86 | [+0.04, +5.75] | no bar | |
| M-100e | G3 | T-chart | E | 20,000 | +7.14 | 8.510 | 5.90 | [+1.25, +13.04] | no bar | |
| M-50i | G2 | T-chart | I | 20,000 | -7.26 | 5.390 | 3.74 | [-10.99, -3.52] | no bar | |
| M-100i | G4 | T-chart | I | 20,000 | -4.26 | 9.592 | 6.65 | [-10.91, +2.39] | no bar | |
| C-board | G1 | T-board (wrong river board) | E | 20,000 | -25.02 | 6.627 | 4.59 | [-29.61, -20.43] | upper < 0 | valid |

C0 = `expert/sixmax=1/river=0`, T-chart = `expert/sixmax=1/river=1`, T-freq = `expert/sixmax=1/river=1/ranges=freq`,
T-oracle = `expert/sixmax=1/river=1/ranges=oracle`, T-board = `expert/sixmax=1/river=scrambled`. Field E =
`expert/sixmax=1/river=0`, field I = `intermediate`.

Worked check, F-50e: mean 3.1508, sd 4.1189, n 20,000. 1.96 x 50 x 4.1189 / 141.421 = 403.65 / 141.421 = 2.854;
3.1508 - 2.854 = 0.296 and 3.1508 + 2.854 = 6.005, so the CI is [+0.30, +6.01] (6.005 rounds up from 6.0051).

### F-M and O-M per run (paired: same deals and worlds)
| run | field, depth | difference | mean bb/100 | sd/deal | half-width | 95% CI | bar | result |
|---|---|---|---|---|---|---|---|---|
| G1 | E, 50 bb | F-M | +0.26 | 0.601 | 0.42 | [-0.16, +0.67] | no bar | |
| G3 | E, 100 bb | F-M | -0.07 | 1.182 | 0.82 | [-0.89, +0.75] | no bar | |
| G2 | I, 50 bb | F-M | -1.82 | 2.898 | 2.01 | [-3.83, +0.18] | Improvement: lower > 0 | **not met** |
| G4 | I, 100 bb | F-M | +0.77 | 5.163 | 3.58 | [-2.81, +4.34] | Improvement: lower > 0 | **not met** |
| G2 | I, 50 bb | O-M | -2.00 | 2.557 | 1.77 | [-3.78, -0.23] | Ceiling: lower > 0 | **not met** |
| G4 | I, 100 bb | O-M | -0.52 | 4.597 | 3.19 | [-3.71, +2.67] | Ceiling: lower > 0 | **not met** |

Worked check, O-M at 50 bb: mean -2.0040, sd 2.5572. 1.96 x 50 x 2.5572 / 141.421 = 250.61 / 141.421 = 1.772;
[-2.0040 - 1.772, -2.0040 + 1.772] = [-3.776, -0.232] → [-3.78, -0.23].

## Decision rule, applied
- Bar 1: F-50e lower +0.30 > 0 AND F-100e lower +1.20 > 0 → **PASS**.
- Bar 2: F-50i lower -12.91, F-100i lower -10.27 → **FAIL**.
- Improvement: F-M lower -3.83 (50 bb) and -2.81 (100 bb) → **not met** (it needed both > 0).
- Ceiling: O-M lower -0.23 (50 bb) and -3.71 (100 bb) → **not met**. O-50i and O-100i against bar 2: both fail.
- Outcome 1 needs bar 2: no. Outcome 2 needs Improvement: no. Outcome 3 needs Ceiling: no. Outcome 5 needs a bar-1
  failure: no. **Outcome 4** (Improvement not met, Ceiling not met) is the only one whose conditions hold.

## Controls (all hold)
| control | required | observed | reading |
|---|---|---|---|
| C-board (G1, wrong river board fed to the solve) | 95% CI upper < 0 | -25.02 [-29.61, -20.43] | met: the bench sees river play |
| pairing_mismatches, G1 | 0 | 0 of 3,642 checked hands (per treatment) | run valid |
| pairing_mismatches, G2 | 0 | 0 of 3,029 | run valid |
| pairing_mismatches, G3 | 0 | 0 of 3,589 | run valid |
| pairing_mismatches, G4 | 0 | 0 of 3,037 | run valid |
| per arm (11 arms): chip errors, unfinished hands, observer errors | 0 | 0 in every arm | valid |
| per arm: solver failures | < 1% of solves | 0 in every arm | valid |
| K-gate, G1 (E, 50 bb) | gate-in share of T-freq solved decisions <= 20% | 353 / 3,716 = 9.5% | met |
| K-gate, G3 (E, 100 bb) | <= 20% | 288 / 4,172 = 6.9% | met |
| K-oracle, G2 (I, 50 bb) | oracle floor hit <= 2% | 0 of 5,066 | met |
| K-oracle, G4 (I, 100 bb) | <= 2% | 0 of 4,941 | met |

K-gate counts every solved river decision of the T-freq world whose opponent's counts passed the gate (any line),
from the world's `river_range_gate_in` / `river_solver` counters. The same share over the range-fit records (first
solved decision per hand): 309 / 3,201 = 9.7% (G1), 232 / 3,538 = 6.6% (G3). Worked check: 353 / 3,716 = 0.0950.
K-oracle is taken over the range-fit records on the changed line (the oracle range is only built there).

## Validity counters (treatment side; decisions counted only in the hands replayed in that world)
| arm | river_solver | solver failures | capped | river_6max_hu | no_line | changed line | gate in | range replaced |
|---|---|---|---|---|---|---|---|---|
| M-50e | 3,717 | 0 | 0 | 4,116 | 399 | n/a | n/a | n/a |
| F-50e | 3,716 | 0 | 0 | 4,115 | 399 | 1,436 | 353 | 138 |
| C-board | 3,689 | 0 | 0 | 4,088 | 399 | n/a | n/a | n/a |
| M-50i | 5,704 | 0 | 0 | 10,495 | 4,791 | n/a | n/a | n/a |
| F-50i | 5,715 | 0 | 0 | 10,506 | 4,791 | 5,511 | 5,645 | 5,491 |
| O-50i | 5,716 | 0 | 0 | 10,507 | 4,791 | 5,512 | n/a | 5,512 |
| M-100e | 4,171 | 0 | 0 | 4,701 | 530 | n/a | n/a | n/a |
| F-100e | 4,172 | 0 | 0 | 4,702 | 530 | 1,453 | 288 | 111 |
| M-100i | 5,709 | 0 | 0 | 10,608 | 4,899 | n/a | n/a | n/a |
| F-100i | 5,720 | 0 | 0 | 10,619 | 4,899 | 5,470 | 5,638 | 5,456 |
| O-100i | 5,719 | 0 | 0 | 10,618 | 4,899 | 5,469 | n/a | 5,469 |

"Changed line" = solved decisions where the opponent called exactly one open preflop (`river_range_line`); "gate in"
= the opponent passed the gate on any line; "range replaced" = the opponent's chart range was replaced (on the line
and, for T-freq, gated in). In field I the changed line is 96% of solved decisions (5,511 / 5,715), in field E 39%
(1,436 / 3,716).

## Gate-in share and n per opponent (reported without a bar)
| run | gate-in share, solved decisions | gate-in share, range-fit records | n per opponent at the snapshot: median, quartiles (min, max), 200 opponents |
|---|---|---|---|
| G1 (E, 50) | 353 / 3,716 = 9.5% | 309 / 3,201 = 9.7% | 131, 114.75 / 212.25 (37, 268) |
| G2 (I, 50) | 5,645 / 5,715 = 98.8% | 5,191 / 5,246 = 99.0% | 38.5, 27.75 / 83 (8, 127) |
| G3 (E, 100) | 288 / 4,172 = 6.9% | 232 / 3,538 = 6.6% | 126, 106 / 204.75 (37, 259) |
| G4 (I, 100) | 5,638 / 5,720 = 98.6% | 5,088 / 5,149 = 98.8% | 38, 27 / 82 (8, 121) |

n per opponent = the control hero's counts of each field opponent after the 400 warm-up hands, one entry per
opponent and chunk (5 x 40). Quartiles by linear interpolation. Worked check, G2: the 100th and 101st of the 200
sorted values are 38 and 39, median 38.5.

Observed, not investigated further: the bench seats the field in a fixed order around the hero, so each field
opponent occupies only two of the six seats over a chunk. Per opponent, n and the call share therefore depend on
its seat pair (in the field-I sample check, one opponent called 41 of 41 times facing an open, all from the big
blind by that seating, and two never called). The gate reads pooled counts per opponent, as pre-registered.

## Observed preflop shares facing one open, against the chart's (warm-up counts, pooled over all opponents)
| run | observations | call share | chart call share at the same nodes | raise share | chart raise share |
|---|---|---|---|---|---|
| G1 (E, 50) | 30,034 | 0.1487 | 0.1496 | 0.0946 | 0.0969 |
| G2 (I, 50) | 10,918 | 0.4165 | 0.1972 | 0.0217 | 0.1059 |
| G3 (E, 100) | 28,907 | 0.1718 | 0.1747 | 0.0921 | 0.0934 |
| G4 (I, 100) | 10,741 | 0.4184 | 0.2237 | 0.0222 | 0.1032 |

"Chart share at the same nodes" = mean of the chart's combo-weighted call (raise) share over the nodes where the
observations were made. EXPERT opponents match the chart (as they should: the K-gate premise); INTERMEDIATE
opponents call about twice as often and raise about a fifth as often. Worked check, G2: 4,547 calls / 10,918 =
0.4165; sum of chart call shares 2,152.6 / 10,918 = 0.1972.

## Range fit (first solved decision per hand and world)
m = tail mass of the actual hand in the range the solve used (0.5 = the range is the true distribution; a miss
gives 1). Floor hit = the actual hand's class weight is at the floor 0.02 (the analogue of miss when the range has a
floor; not defined for the chart). IG = mean information gain in bits over non-misses. "Line" = records where the
opponent called exactly one open (the only line the new arms change). Chart metrics from the T-chart world, freq
from the T-freq world (the range the solve used: the frequency range when gated in, else the chart), oracle from the
T-oracle world. "freq built" = the frequency range built whether or not the gate let it in.

| run | range | records | miss | mean m [95% CI] | floor hit | IG (bits) |
|---|---|---|---|---|---|---|
| G1 (E, 50) | chart, line | 1,310 | 0.000 | 0.508 [0.492, 0.523] | n/a | +1.55 |
| G1 (E, 50) | freq used, line | 1,310 | 0.000 | 0.531 [0.515, 0.547] | 63 / 126 gated in = 50.0% | +1.32 |
| G1 (E, 50) | freq built, line | 1,310 | 0.000 | 0.752 [0.737, 0.766] | 655 / 1,310 = 50.0% | -0.75 |
| G3 (E, 100) | chart, line | 1,341 | 0.000 | 0.510 [0.494, 0.525] | n/a | +1.60 |
| G3 (E, 100) | freq used, line | 1,341 | 0.000 | 0.525 [0.510, 0.541] | 44 / 99 gated in = 44.4% | +1.44 |
| G3 (E, 100) | freq built, line | 1,341 | 0.000 | 0.734 [0.720, 0.749] | 620 / 1,341 = 46.2% | -0.59 |
| G2 (I, 50) | chart, line | 5,066 | 0.272 | 0.769 [0.760, 0.777] | n/a | -1.24 |
| G2 (I, 50) | freq used, line | 5,066 | 0.000 | 0.577 [0.569, 0.586] | 1,002 / 5,048 gated in = 19.8% | -0.60 |
| G2 (I, 50) | oracle, line | 5,066 | 0.000 | 0.500 [0.497, 0.502] | 0 / 5,066 = 0.0% | +0.08 |
| G4 (I, 100) | chart, line | 4,941 | 0.261 | 0.768 [0.759, 0.777] | n/a | -1.52 |
| G4 (I, 100) | freq used, line | 4,941 | 0.000 | 0.577 [0.568, 0.586] | 990 / 4,928 gated in = 20.1% | -0.60 |
| G4 (I, 100) | oracle, line | 4,941 | 0.000 | 0.500 [0.497, 0.502] | 0 / 4,941 = 0.0% | +0.09 |

All records (every line): G1 chart m 0.502, freq 0.512; G3 chart 0.495, freq 0.500; G2 chart 0.752 (miss 0.263),
freq 0.567, oracle 0.492; G4 chart 0.750 (miss 0.251), freq 0.566, oracle 0.492. Worked check, G2 freq floor hit:
1,002 / 5,048 = 0.1985. In G1 the freq floor hit is exactly 50% in both rows (655 / 1,310 and 63 / 126); I checked
the raw records and found no pairing or pattern behind it (it differs by seat: BB 473 hits / 516 not, SB 143 / 132),
and in G3 it is 46.2%, so I read it as chance.

Readings (observed): against field E the gate keeps the chart for most decisions, and where it lets the frequency
range in by chance, that range fits worse than the chart (m 0.73 against 0.51). Against field I both new ranges fit
much better than the chart (m 0.577 and 0.500 against 0.769; the chart misses the actual hand 26-27% of the time,
the floor keeps both new ranges at miss ~0). The oracle range is, by m, the true distribution of the caller's hand.
Its IG of only +0.08 bits says that this distribution is close to uniform: INTERMEDIATE callers, mostly in the big
blind, call with nearly every class (inferred from IG and m, not measured class by class).

## Gain per role and the gain link, per world (reported without a bar)
Gain = the hero's net in that world minus the control, bb per hand, over the range-fit records. Gain link = mean
gain where chart m > 0.5 minus mean gain where chart m <= 0.5, as in `RESULTS_RANGE_FIT.md`, recomputed per world.

| run | world | caller (n, gain) | opener (n, gain) | 3bet+ (n, gain) | gain link [95% CI] |
|---|---|---|---|---|---|
| G1 | M | 1,310, -0.083 | 1,255, +0.682 | 636, +0.645 | -0.21 [-0.94, +0.53] |
| G1 | F | 1,310, -0.005 | 1,255, +0.682 | 636, +0.645 | -0.23 [-0.97, +0.51] |
| G1 | C-board | 1,310, -3.514 | 1,255, -3.535 | 636, -1.523 | +0.19 [-0.97, +1.35] |
| G2 | M | 5,066, -0.575 | 97, -0.198 | 83, +0.370 | +0.27 [-0.39, +0.94] |
| G2 | F | 5,066, -0.719 | 97, -0.198 | 83, +0.370 | +0.48 [-0.19, +1.14] |
| G2 | O | 5,066, -0.734 | 97, -0.198 | 83, +0.370 | +0.34 [-0.33, +1.01] |
| G3 | M | 1,341, +0.412 | 1,279, +1.341 | 918, +0.643 | -0.32 [-1.69, +1.05] |
| G3 | F | 1,341, +0.392 | 1,279, +1.341 | 918, +0.643 | -0.18 [-1.54, +1.19] |
| G4 | M | 4,941, -0.593 | 100, +0.393 | 108, +10.972 | -0.66 [-1.89, +0.57] |
| G4 | F | 4,941, -0.531 | 100, +0.393 | 108, +10.972 | -1.17 [-2.40, +0.06] |
| G4 | O | 4,941, -0.635 | 100, +0.393 | 108, +10.972 | -0.77 [-2.02, +0.48] |

The opener and 3bet+ rows are identical across M, F and O in every run: those lines keep the chart range in every
world, so the worlds play them the same way. This is a check that the new arms change only the caller line. In
field I the caller line carries the loss in every world, and the better-fitting ranges lose slightly more there at
50 bb (M -0.575, F -0.719, O -0.734 bb per hand). No gain link is distinguishable from 0 in any world.

## Run time
| run | start (UTC) | end (UTC) | wall | pre-registered estimate |
|---|---|---|---|---|
| sample check E / I | 10:54:37 | 10:55:27 / 10:57:43 | 0.8 / 2.3 min | n/a |
| G1 | 10:58:19 | 11:15:30 | 17.2 min | ~40 min |
| G2 | 11:15:31 | 11:57:43 | 42.2 min | ~85 min |
| G3 | 11:57:44 | 12:26:32 | 28.8 min | ~45 min |
| G4 | 12:26:33 | 13:24:24 | 57.9 min | ~95 min |

Total 2 h 26 min, against an estimate of ~4.4 h and a stop rule at 6.5 h; no run was stopped. Other unrelated
jobs were running on the same machine during G2 (seen in the process list at about 11:57 UTC; not checked during
the other runs), so wall times are not a
clean speed measurement.

## Against the written guess
| quantity | guessed | observed |
|---|---|---|
| n per opponent after 400 warm-up hands | roughly 20-50 | median 131 / 126 (E), 38.5 / 38 (I) |
| gate-in share, E | 5-12% | 9.5% / 6.9% |
| gate-in share, I | > 80% | 98.8% / 98.6% |
| intermediate call share facing an open | 0.45-0.60 | 0.417 / 0.418 |
| chart call share at the same nodes | 0.20-0.35 | 0.197 / 0.224 |
| chart m, field I | ~0.75 | 0.769 / 0.768 (line), 0.752 / 0.750 (all) |
| freq m, field I | 0.55-0.65 | 0.577 / 0.577 |
| freq floor hit, field I | 5-15% | 19.8% / 20.1% |
| oracle m, field I | 0.48-0.55 | 0.500 / 0.500 |
| oracle floor hit | <= 1% | 0.0% / 0.0% |
| F-50e, F-100e | close to M, pass bar 1 | F-M +0.26 / -0.07; pass |
| F-50i, F-100i | about -3 / about -2, CIs covering 0 | -9.08 [-12.91, -5.26] / -3.49 [-10.27, +3.29] |
| F-M, field I | +5 to +8 at 50 bb; positive, uncertain at 100 bb | -1.82 [-3.83, +0.18] / +0.77 [-2.81, +4.34] |
| O-M, field I | +8 to +12 | -2.00 [-3.78, -0.23] / -0.52 [-3.71, +2.67] |
| O-50i, O-100i | about 0, uncertain | -9.26 / -4.78 |
| outcome | 2, "helps, not enough" | 4, "a correct preflop range does not recover the loss" |
| wall time | ~4.4 h | 2 h 26 min |

The guess got the fit right and the money wrong: the ranges improved as expected, and the gains did not follow.

## Implementation checks (f14f5e5, before the runs)
- Tests: the full suite passed (524 passed, 13 skipped, 1 xfailed; the skips are tests that need the solver binary
  or numpy). The solver-binary tests (`test_river_multiway.py`, `test_river_solver.py`, `test_range_fit.py`) passed
  separately with the binary (86 passed). `test_freq_range.py` (24 tests) includes the pre-registered ones: the gate
  fires on fewer than 150 of 1,000 simulated chart-playing opponents and on more than 800 of 1,000 simulated
  INTERMEDIATE opponents (real INTERMEDIATE decisions at 15 chart nodes), each with n = 30; the oracle agrees with
  2,000 sampled INTERMEDIATE decisions per class within the exact binomial 99% interval at a node where all four
  call probabilities (0, 0.3, 0.6, 1) occur.
- Setting-off identity: seeded EXPERT hands (heads-up 300 hands, 6-handed EXPERT field 150, mixed field 150), with
  `POKER_EXPERT_6MAX` off and on, give the same digests as 4ea7e46 (off: 007af84d562cb5ef / a67d3d397c04e8c9 /
  f6f838f9a3dc81c9; on: 007af84d562cb5ef / 13c6826f308b40f1 / 11086770dc72c0df). The golden master test passed.
  These digests use an in-process fake solver, so they check that play and the random stream are unchanged; they
  cannot see a change in the ranges sent to a solver.
- Positive controls for the tests: making the counting draw one number from the global random made the
  random-state test fail; setting the gate threshold to |z| > 0.5 made the by-hand gate test and the chart-opponent
  gate test fail. Both mutations were reverted before the commit.
- Tests that failed during development, all before the commit: an exact float comparison in the band-weight test
  (changed to approx); a wrong branch assumption in the oracle-branch test (72o at pot 70 / to call 40 is a loose
  call, 0.3); a replacement test that passed vacuously because the hero was not to act (fixed so that the hero
  decides); the oracle sampling test at a node that has only two of the four branches (moved to the small blind
  facing a button open); `test_range_fit.py` failed once with a KeyError because the bench wrote the range-fit
  records only when warm-up counts were present (bench fixed).

## What was not measured
- An opponent range that follows the intermediate's flop and turn actions. Both new arms change only the preflop
  range; the river solve receives it without postflop conditioning. Outcome 4 covers correct preflop ranges, not
  correct river ranges.
- Per-node or per-seat shares for T-freq (pooled per opponent, as pre-registered); a different equity ranking.
- Lines other than "called one open" (4% of field-I solved decisions; chart kept); learning during the scored
  hands (counts frozen at the snapshot).
- Other fields (ADVANCED, BEGINNER, humans), 25 bb, heads-up hands.
- Why the better-fitting ranges lose slightly more at 50 bb in field I. The difference is small (F-M CI covers 0;
  O-M is -2.00 [-3.78, -0.23]) and was not investigated. Hypothesis only: a flatter, wider assumed range makes the
  solve bet or call more against a player whose postflop continuing range is narrower than its preflop range.
