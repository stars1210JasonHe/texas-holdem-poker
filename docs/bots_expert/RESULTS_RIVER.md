# EXPERT with a live river solve: acceptance results

Pre-registered in `EXPECTED_RIVER.md` (58bedb6) and `EXPECTED_RIVER_ADDENDUM.md` (7d0a286), both before any run.
Runs: 2026-12-15 10:18-12:06 UTC, seed 13, 40 chunks, 6 workers, 2 solver threads each. Raw output:
`river_*.json` / `river_*.txt` in this folder.

## Verdict: FAIL. The river solver stays off by default; EXPERT stays unselectable.
Bar 1 needs R-50 AND R-100 lower bounds > 0. R-50 does not meet it.

| arm | result (bb/100) | 95% CI | bar | |
|---|---|---|---|---|
| R-50 river on vs off (20,000 deals) | +2.4 | [-4.1, +8.9] | lower > 0 | **fail** |
| R-100 river on vs off (20,000 deals) | +16.3 | [+5.1, +27.6] | lower > 0 | pass |
| S-50 vs advanced (40,000 deals) | +5.8 | [-0.3, +11.9] | lower > 0 | fail |
| S-50 vs beginner | +36.6 | [+33.8, +39.5] | point >= 0 | pass |
| S-100 vs advanced | +12.6 | [+3.2, +22.0] | lower > 0 | pass |
| S-100 vs beginner | +43.1 | [+39.7, +46.4] | point >= 0 | pass |
| S-25 vs advanced (20,000 deals) | +2.7 | [-2.9, +8.2] | upper > 0 | pass |
| Negative control: scrambled board (5,000 deals) | -49.0 | [-64.3, -33.7] | < 0 | valid |

Bar 2 (menu) is not reached because bar 1 fails; S-50 vs advanced would also miss it.

## Validity
- Live river solves in every river=1 arm (9,306 to 20,993 per arm); solver failures 0 in all arms; chip errors 0;
  unfinished 0. Time-capped solves 0.
- The negative control is far below 0, so the benchmark sees the river component.
- `river_no_line` (preflop line not on the chart; those rivers play ADVANCED): 0 in the expert-vs-expert arms.
  Share, as no_line / (river_solver + no_line), against the other bots: S-50 advanced 42.5%, **S-50 beginner 60.6%**, S-100
  advanced 41.0%, **S-100 beginner 58.2%**, S-25 advanced 47.9%. The two beginner arms exceed 50%: there, most rivers
  were played by the old rules, not the solver.
- Each CI was recomputed as mean +- 1.96 x 50 x sd / sqrt(deals) from the printed sd and deal count; all match.
- Solve time per river decision: medians 0.02-0.36 s, worst case 1.24 s.

## Reading
- Against itself, the solver helps at 100 bb (+16.3, significant) and is not distinguishable from zero at 50 bb.
- The pre-registration expected bar 1 to fail and named the next step if it did: narrow the ranges by the flop and
  turn actions, not a bigger sample. Not done here.
- Not comparable with A3 (`RESULTS_A3.md`, seed 11): different seed, different pre-registration.
