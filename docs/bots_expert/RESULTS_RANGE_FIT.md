# How well the assumed opponent range fits the opponent's actual hand: results

Pre-registered in `EXPECTED_RANGE_FIT.md` (6e5f8e3, pushed 2026-12-16 01:55:58 UTC, before any measurement code or
run). The "Written ~00:30 UTC" line in that file is wrong: the commit and its push time are the record. Measurement
code: 552f1e0 (pushed 03:33:54 UTC, before the runs). Runs: 2026-12-16 03:34 to 05:22 UTC, all at 552f1e0, in
the pre-registered order F1-F4. Seed 14 (held out: every earlier arm used seed 13), 10,000 deals, 20 chunks,
6 workers, `POKER_PFSOLVE_THREADS=2`, CPU solver. Raw output: `rangefit_f1..f4.json` / `.txt` in this folder. The
`out` path in each JSON was rewritten to the file name; nothing else changed.

## Verdict as written: chart "range mismatch explains bar 2"; narrow "range mismatch explains bar 2". All controls hold. No default changes, no fix.
Against the INTERMEDIATE field, the solve's opponent range misses the opponent's actual hand entirely in 24-26% of
solved decisions, against 0% in the EXPERT field. The hands it does contain sit far lower in the range than the
range predicts: mean tail mass 0.75 (chart) and 0.79-0.81 (narrow), against 0.50 in the expert field, where 0.50 is
what a correct range gives. **Read the two caveats before acting on the verdict.** The decision rule's gain link,
which ties the misfit to the money lost, is met for chart only when the two depths are pooled. It also shows up for
narrow in the expert field, where the ranges fit. The misfit is large and certain; the step from misfit to loss is
weaker.

## Metric per field, depth and range type
m = tail mass (the range's weight above the actual hand + half the weight tied with it, over the total; a miss
gives 1); 0.5 = the range is the true distribution of the opponent's hand. CI: mean ± 1.96 sd/√n; share
p ± 1.96 √(p(1-p)/n). Chart metrics come from the T-chart world, narrow metrics from the T-narrow world. The chart
metric recomputed in the T-narrow world is identical on every row, since the worlds match until the first river
decision. I recomputed every number below from the per-record lists, with code separate from the bench's summary,
and every one matches the bench's printed summary.

| field | depth | range | n | miss | miss 95% CI | mean m | m 95% CI | sd m | top-half cover | IG bits (non-miss) | random-combo m |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E | 50 | chart | 1,652 | 0.000 | [0.000, 0.000] | 0.4985 | [0.4856, 0.5114] | 0.267 | 0.568 | +1.80 | 0.849 |
| E | 50 | narrow | 1,652 | 0.000 | [0.000, 0.000] | 0.5060 | [0.4922, 0.5198] | 0.286 | 0.493 | +2.75 | 0.918 |
| E | 100 | chart | 1,822 | 0.000 | [0.000, 0.000] | 0.4975 | [0.4849, 0.5100] | 0.274 | 0.557 | +1.94 | 0.857 |
| E | 100 | narrow | 1,822 | 0.000 | [0.000, 0.000] | 0.5073 | [0.4940, 0.5206] | 0.289 | 0.485 | +2.88 | 0.926 |
| I | 50 | chart | 2,641 | 0.259 | [0.243, 0.276] | 0.7487 | [0.7367, 0.7608] | 0.316 | 0.243 | -1.13 | 0.788 |
| I | 50 | narrow | 2,641 | 0.259 | [0.243, 0.276] | 0.7890 | [0.7774, 0.8006] | 0.304 | 0.200 | -1.11 | 0.917 |
| I | 100 | chart | 2,612 | 0.239 | [0.223, 0.256] | 0.7528 | [0.7406, 0.7649] | 0.317 | 0.248 | -1.53 | 0.795 |
| I | 100 | narrow | 2,612 | 0.239 | [0.223, 0.256] | 0.8083 | [0.7971, 0.8195] | 0.293 | 0.183 | -1.77 | 0.920 |

Worked check, E50 chart: se = 0.2670 / √1652 = 0.00657; 1.96 x 0.00657 = 0.0129, so the CI is [0.4856, 0.5114].
I50 chart miss: √(0.2594 x 0.7406 / 2641) = 0.00853; 1.96 x 0.00853 = 0.0167, so the CI is [0.243, 0.276].

## Controls (all hold)
| control | required | observed |
|---|---|---|
| K1 instrument: miss(E, chart) | <= 1% at both depths | 0 of 1,652 (50 bb), 0 of 1,822 (100 bb) |
| K2 ranges fit in E: mean m, 95% CI inside [0.40, 0.60] | both depths, chart and narrow | chart [0.486, 0.511] / [0.485, 0.510]; narrow [0.492, 0.520] / [0.494, 0.521] |
| K3 metric discriminates: m(random) - m(actual) in E | >= 0.10 | chart +0.351 / +0.360; narrow +0.412 / +0.419 |
| pairing_mismatches | 0 | 0 in every run (1,791 / 1,508 / 1,770 / 1,499 checked hands) |
| chip errors, unfinished hands, observer errors | 0 | 0 in every run |

Also observed in every run: solver failures 0 and capped solves 0.
In the expert field, the chart and the narrowed ranges are both calibrated: mean m is within 0.01 of 0.5. The
narrowed range is sharper (IG +2.8 against +1.8-1.9 bits), as a range should be when its model is right.

## Decision rule
D = I minus E, unpaired 95% CI.

| range | depth | D_m | D_m 95% CI | D_miss | D_miss 95% CI | mismatch |
|---|---|---|---|---|---|---|
| chart | 50 | +0.250 | [+0.233, +0.268] | +0.259 | [+0.243, +0.276] | large |
| chart | 100 | +0.255 | [+0.238, +0.273] | +0.239 | [+0.223, +0.256] | large |
| narrow | 50 | +0.283 | [+0.265, +0.301] | +0.259 | [+0.243, +0.276] | large |
| narrow | 100 | +0.301 | [+0.284, +0.318] | +0.239 | [+0.223, +0.256] | large |

Worked check, chart 50: se = √(0.00657² + (0.3159/√2641)²) = √(0.00657² + 0.00615²) = 0.00900, so
0.2502 ± 0.0176.

Gain link (field I, depths pooled, the range's own treatment world). The mean gain in bb per hand of hands whose
first solved decision has m > 0.5, minus hands with m <= 0.5, with se = √(s1²/n1 + s2²/n2):

| range | tail (m > 0.5) n, mean, sd | head (m <= 0.5) n, mean, sd | difference | se | 95% CI | rule |
|---|---|---|---|---|---|---|
| chart | 3,965, -0.675, 15.24 | 1,288, +0.504, 17.13 | -1.179 | 0.535 | [-2.227, -0.130] | upper < 0: met |
| narrow | 4,246, -0.532, 19.97 | 1,007, +3.571, 19.21 | -4.102 | 0.679 | [-5.432, -2.772] | upper < 0: met |

Both range types: mismatch large at both depths AND gain link below 0, so the rule as written gives
**"range mismatch explains bar 2"**.

### Caveat 1: the chart gain link rests on 100 bb
By depth, not part of the rule: chart 50 bb -0.06 [-1.00, +0.88] (tail n 2,000, head n 641), chart 100 bb -2.29
[-4.17, -0.42] (tail n 1,965, head n 647). The pooled upper bound, -0.13, is close to 0. At 50 bb, the misfit is
just as large but no link to the gain is visible.

### Caveat 2: the gain link is not specific to misfit for narrow
The same split in the expert field, where the ranges fit (not part of the rule):

| world | E 50 bb | E 100 bb |
|---|---|---|
| chart | +0.16 [-0.91, +1.23] | -0.09 [-2.00, +1.82] |
| narrow | -1.39 [-2.67, -0.12] | -1.48 [-3.66, +0.71] |

For chart, the link is absent where the range fits and present (pooled) where it does not, which is what "the loss
sits in the misfit hands" predicts. For narrow, a similar link already appears with a calibrated range, so the
tail/head split also separates hands by something other than misfit. The narrow gain link is therefore weak
evidence that misfit drives narrow's loss. A hypothesis only, not measured: a hand that a correct narrowed range
rates unlikely is one that played its flop and turn unusually, which is a harder river spot whatever the range.

## Where the misfit sits (reported without a bar)
By the opponent's preflop role (from the records; m is mean tail mass):

| field, depth | range | opener: n, miss, m | caller: n, miss, m | 3-bet+ pot: n, miss, m |
|---|---|---|---|---|
| E 50 | chart | 675, 0.000, 0.496 | 671, 0.000, 0.497 | 306, 0.000, 0.506 |
| E 100 | chart | 694, 0.000, 0.492 | 670, 0.000, 0.503 | 458, 0.000, 0.498 |
| I 50 | chart | 62, 0.000, 0.343 | 2,545, 0.269, 0.766 | 34, 0.000, 0.208 |
| I 100 | chart | 66, 0.000, 0.341 | 2,498, 0.250, 0.773 | 48, 0.021, 0.272 |
| I 50 | narrow | 62, 0.000, 0.431 | 2,545, 0.269, 0.805 | 34, 0.000, 0.245 |
| I 100 | narrow | 66, 0.000, 0.536 | 2,498, 0.250, 0.824 | 48, 0.021, 0.356 |

- Observed: in the intermediate field, 96% of solved decisions (2,545 of 2,641; 2,498 of 2,612) are pots where the
  INTERMEDIATE player called the hero's open. All of the misfit sits there: a quarter of those hands have weight 0
  in the chart's calling range, and the rest sit low in it (m 0.77).
- Observed: when the intermediate opened, or in a 3-bet pot, the actual hand sits higher in the range than the
  range predicts (m 0.21-0.34, small n). Inferred, not measured: those players' ranges are tighter than the
  chart's.
- Observed: in the intermediate field, narrowing makes the fit worse, not better (m 0.789 against 0.749 at 50 bb,
  0.808 against 0.753 at 100 bb; IG about the same or lower). In the expert field it makes the range sharper and
  stays calibrated. Narrowing reads the flop and turn with ADVANCED's rule, which the intermediates do not play.
- Observed: in field I the actual hands sit almost as low as a random combo (chart: 0.749 against 0.788 at 50 bb).
- Not explained: narrow fits worse than chart against field I, yet in `RESULTS_MULTIWAY.md` it lost less (N-50i
  -2.6 against M-50i -9.5). Tail mass says where the actual hand sits, not how costly the solver's resulting
  mistakes are.

## Against the written guess
| quantity | guessed | observed |
|---|---|---|
| miss, E chart | about 0 | 0.000 / 0.000 |
| mean m, E chart / narrow | 0.45-0.55 / 0.45-0.55 | 0.498-0.499 / 0.506-0.507 |
| random-combo m, E | 0.70-0.80 | 0.85-0.93 |
| miss, I chart | 10-25% | 25.9% / 23.9% |
| mean m, I chart | 0.60-0.70 | 0.749 / 0.753 |
| miss, I narrow | about the same as chart | identical (narrowing cannot restore a zero weight) |
| mean m, I narrow | 0.55-0.65 | 0.789 / 0.808 (worse than chart, not better) |
| gain link, I chart | about -1.3, se about 0.4 | -1.18, se 0.54 (pooled) |
| sample (E50, I50, E100, I100) | about 1,700 / 2,600 / 1,900 / 2,600 | 1,652 / 2,641 / 1,822 / 2,612 |
| wall time | ~1.6 h | 1 h 49 min (F1 17.5, F2 32.0, F3 22.2, F4 36.8 min) |

## What this leads to (as pre-registered)
No default changes and no fix here. For both range types the verdict is "range mismatch explains bar 2", so the
pre-registered next step is a fix design that starts from the opponent's range. That design goes to the project
owner with these data, together with the two caveats and the role table: the misfit is in the INTERMEDIATE caller's
range after the hero opens. Narrowing with ADVANCED's flop/turn model makes that range fit worse.

## What was not measured
- Whether a better-fitting range would actually recover the bar-2 loss. The gain link is a correlation between the
  misfit and the money lost in the same hands, not an intervention.
- The gain link pools two depths and treats hands as independent; the two hands of a deal share a seed.
- The folded players' cards: unknown to the solve, not used here either.
- 25 bb; fields of ADVANCED or BEGINNER bots; human opponents; decisions after the first solved one in a hand
  (the first is the one recorded).
- A mutation test showed the bench-level read-only test is not sensitive enough. An observer that drew one number
  from the global random was caught by the unit-level test, but not by the bench test over its 24 deals. The
  setting-off identity digests and the golden master were checked separately and are unchanged.
