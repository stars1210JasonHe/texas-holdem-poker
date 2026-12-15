# EXPERT river solve with ranges narrowed by the flop and turn actions: acceptance results

Pre-registered in `EXPECTED_RANGE.md` (f95333b, pushed 2026-12-15 15:37:57 UTC, before the implementation and before
any run). Implementation: 17a9a1e (pushed before the runs). Runs: 2026-12-15 16:13-17:39 UTC (pre-registered arms
and controls), 17:39-18:16 UTC (exploratory pair, added after the pre-registered arms had been seen, outside the
bars). Seed 13, 40 chunks, 6 workers, `POKER_PFSOLVE_THREADS=2`, default time cap; all at commit 17a9a1e. Raw
output: `range_*.json` / `range_*.txt` in this folder (the `out` path in each JSON was rewritten to the committed
file name; nothing else changed).

## Verdict: bar 1 PASS, bar 2 PASS, as written. The defaults are NOT changed in this commit.
Read the caveat first. **In every pre-registered arm, the opponent plays the flop and turn exactly as the narrowing
model assumes (expert vs expert: both play ADVANCED's flop/turn rule), so N-50 +25.3 [+18.6, +32.1] and N-100 +59.6
[+48.7, +70.6] measure how well the narrowing fits a copy of the bot itself, not a player who acts differently.**
Against an opponent whose flop/turn play is different (intermediate; the exploratory pair below, not a bar) the gain
of narrowing over the chart ranges was +2.8 [-10.3, +15.8]: not distinguishable from 0.

Under `EXPECTED_RANGE.md`, bar 2 passing means "river solve on by default for EXPERT with narrowed ranges". That
change is **held**: given the self-play caveat and the exploratory result, the default decision goes to the project
owner with these numbers. It is not made automatically here. Until then: `POKER_EXPERT_RIVER` is off by default and
`POKER_EXPERT_RIVER_RANGES` defaults to `chart`, as at 17a9a1e. EXPERT's place in the menu is unchanged (it needs
EXPECTED_RIVER bar 2's S-arms, which were not run here).

## Pre-registered arms
CI = mean +- 1.96 x 50 x sd / sqrt(deals), recomputed by hand from the printed sd per deal and deal count; every
recomputed CI equals the printed one.

| arm | sides | deals | mean bb/100 | sd/deal (bb) | half-width = 1.96*50*sd/sqrt(n) | 95% CI | bar | result |
|---|---|---|---|---|---|---|---|---|
| N-50 | narrow vs chart (both river on) | 20,000 | +25.34 | 9.680 | 6.71 | [+18.6, +32.1] | lower > 0 | pass |
| N-100 | narrow vs chart (both river on) | 20,000 | +59.65 | 15.835 | 10.97 | [+48.7, +70.6] | lower > 0 | pass |
| O-50 | narrow vs river off | 20,000 | +31.34 | 9.937 | 6.89 | [+24.5, +38.2] | lower > 0 | pass |
| O-100 | narrow vs river off | 20,000 | +96.37 | 17.858 | 12.37 | [+84.0, +108.7] | lower > 0 | pass |
| C-board | scrambled river board, narrowed, vs river off | 5,000 | -73.20 | 11.315 | 15.68 | [-88.9, -57.5] | upper < 0 | valid |
| C-range | narrowed on a wrong flop/turn vs chart | 20,000 | +4.63 | 9.296 | 6.44 | [-1.8, +11.1] | upper < 0 | **not met** |

All N/O numbers are expert vs expert, so they carry the self-play caveat above.

- Bar 1 (N-50 AND N-100 lower > 0): **PASS**.
- Bar 2 (O-50 AND O-100 lower > 0): **PASS**. As the pre-registration required: this is the second treatment tested
  against the same form of bar on the same seed policy (the chart-range river solve failed it in `RESULTS_RIVER.md`).
- C-board below 0: the benchmark sees river play; the arms can be read.
- **C-range is not below 0** (+4.6 [-1.8, +11.1]). The pre-registered reading: this changes only how a FAIL of
  bar 1 would be read ("not distinguishable at this N"); bar 1 passed, so its verdict stands. The control did not
  do what it was designed to show: a narrowing computed on a wrong flop and turn did not measurably hurt compared
  with the chart ranges. A hypothesis, not measured: a wrong-board narrowing still keeps board-independent structure
  (high cards and pairs are "strong" on most boards), so it is closer to a weak generic narrowing than to a wrong
  one. For context, not a bar: N-50 minus C-range = +20.7, se sqrt(3.423^2 + 3.287^2) = 4.75, 95% CI
  [+11.4, +30.0] (different deals, unpaired): narrowing on the real flop and turn did better than on a wrong one.

## Exploratory pair (outside the bars, added after the pre-registered arms were seen)
The cell nobody listed: the ranges model is right, the opponent is wrong. The bench pairs only two sides per arm, so
this cannot be one duplicate-paired arm. It was run as two arms against `intermediate` (its flop/turn rule differs
from the ADVANCED model: other thresholds, position bonus, no read of the opponent). 50 bb, 20,000 deals each,
seed 13. The chunk seeds depend on the side strings, so the two arms play **different deals**. The difference is
unpaired, with se = sqrt(se1^2 + se2^2).

| arm | sides | deals | mean | sd/deal | 95% CI (by hand) | no_line share |
|---|---|---|---|---|---|---|
| X-50n | expert/river=1/ranges=narrow vs intermediate | 20,000 | +77.84 | 13.671 | [+68.4, +87.3] (half 9.47) | 58.1% |
| X-50c | expert/river=1 (chart) vs intermediate | 20,000 | +75.07 | 13.013 | [+66.1, +84.1] (half 9.02) | 57.7% |
| difference | narrow minus chart | | **+2.77** | se 6.67 | **[-10.3, +15.8]** | |

- **Against a non-expert opponent, the gain of narrowing over the chart ranges shrinks to a value not distinguishable
  from 0**: +2.8 [-10.3, +15.8], against +25.3 [+18.6, +32.1] in self-play at the same depth.
- Two things are mixed in this number and are not separated here (not measured): (a) the opponent does not play
  the model, so the narrowing reads it wrongly; (b) in both arms the opponent's preflop lines are off the chart in
  about 58% of river decisions (`river_no_line`, above 50%), and those rivers play ADVANCED in both arms, which
  dilutes any effect. The unpaired design is also much less precise than a duplicate-paired arm (half-width 13 vs 7).

## Validity counters (side a, the narrowed side)
| arm | river_solver | solver failures | no_line | unmapped | capped | narrowed | narrow_empty | narrow_skip | chip errors | unfinished |
|---|---|---|---|---|---|---|---|---|---|---|
| N-50 | 10,661 | 0 | 0 | 0 | 0 | 10,661 | 0 | 0 | 0 | 0 |
| N-100 | 13,094 | 0 | 0 | 0 | 0 | 13,094 | 0 | 0 | 0 | 0 |
| O-50 | 10,420 | 0 | 0 | 0 | 0 | 10,420 | 0 | 0 | 0 | 0 |
| O-100 | 12,997 | 0 | 0 | 0 | 0 | 12,997 | 0 | 0 | 0 | 0 |
| C-board | 2,565 | 0 | 0 | 0 | 0 | 2,565 | 0 | 0 | 0 | 0 |
| C-range | 10,249 | 0 | 0 | 0 | 0 | 10,249 | 0 | 0 | 0 | 0 |
| X-50n | 10,733 | 0 | 14,870 (58.1%) | 0 | 0 | 10,733 | 0 | 0 | 0 | 0 |
| X-50c | 10,729 | 0 | 14,659 (57.7%) | 1 | 0 | n/a | n/a | n/a | 0 | 0 |

- Solver failures are 0 in every arm (bar: below 1%). Chip errors 0, unfinished 0. No arm is void.
- `river_narrow_empty` is 0 in every arm, so the empty-range fallback never ran and cannot explain any result.
  `river_narrow_skip` is 0 in every arm: every flop/turn action in these runs was covered by the model.
- `river_unmapped` is 0 on every narrowed side, so the hero's own combo was never dropped from its narrowed range.

## Time per river decision (side a; wall seconds)
| arm | narrowing median / p95 / max | solve median / p95 / max |
|---|---|---|
| N-50 | 0.273 / 0.536 / 2.141 | 0.042 / 0.218 / 0.462 |
| N-100 | 0.030 / 0.458 / 0.755 | 0.084 / 0.424 / 0.726 |
| O-50 | 0.290 / 0.453 / 0.951 | 0.045 / 0.222 / 0.462 |
| O-100 | 0.032 / 0.446 / 0.970 | 0.085 / 0.420 / 0.859 |
| C-board | 0.271 / 0.387 / 0.626 | 0.041 / 0.199 / 0.340 |
| C-range | 0.332 / 0.418 / 0.654 | 0.039 / 0.204 / 0.295 |
| X-50n | 0.385 / 0.597 / 1.015 | 0.077 / 0.268 / 0.560 |

The median narrowing time is below 1 s in every arm (not a bar). At 100 bb the median is low because more
decisions reuse cached equity tables: the second river decision of a hand, and the duplicate replay with the same
board. The narrowing (pure Python) costs more than the solve itself. Throughput dropped from 20.2 to 7.8 hands/s per
worker at 50 bb (`RESULTS_RIVER.md` R-50 vs N-50; N-50 also solves on both sides).

## What was not measured
- Narrowing against any opponent other than EXPERT/ADVANCED-postflop play, beyond the one unpaired exploratory pair;
  humans in particular.
- The split of the exploratory shrinkage into model mismatch vs dilution by off-chart preflop lines.
- Why C-range did not go below 0 (the hypothesis above is untested).
- EXPECTED_RIVER bar 2's S-arms with narrowing (the menu question).
