# EXPERT river solve in 6-max hands that are heads-up on the river: acceptance results

Pre-registered in `EXPECTED_MULTIWAY.md` (f4c52fe, pushed 2026-12-15 19:51:36 UTC, before the implementation and
before any run). Implementation: 2e6619c (pushed 2026-12-15 20:49:21 UTC, before the runs). Runs: 2026-12-15 20:49
to 2026-12-16 00:08 UTC, all at commit 2e6619c, in the pre-registered order R1, R2, R3, R4. Seed 13, 40 chunks,
6 workers, `POKER_PFSOLVE_THREADS=2`, default time cap, CPU solver. Raw output: `multiway_r1..r4.json` /
`multiway_r1..r4.txt` in this folder. The `out` path in each JSON was rewritten to the committed file name; nothing
else changed.

## Verdict as written: T-chart bar 1 PASS, bar 2 FAIL; T-narrow bar 1 PASS, bar 2 FAIL. Neither treatment is recommended. No default changes.
Both treatments win against a field of EXPERT copies (the self-play analogue) and fail against a field of
INTERMEDIATE bots. Under the pre-registration that reads as "self-play only", and bar 2 decides. The chart-range
solve does measurably worse than ADVANCED's river against the INTERMEDIATE field: M-50i -9.5 [-13.2, -5.9] and
M-100i -10.1 [-16.7, -3.4]. The narrowed solve against that field is not distinguishable from 0: N-50i -2.6
[-7.2, +2.0] and N-100i +4.0 [-4.5, +12.5]. `POKER_EXPERT_6MAX` stays 0, `POKER_EXPERT_RIVER` stays off and
`POKER_EXPERT_RIVER_RANGES` stays `chart`. The controls held: C-board is below 0, there were 0 pairing mismatches in
every run, and every arm is valid.

Pre-registered next step, since both treatments fail bar 2: do not run a bigger sample. First measure how wrong
the assumed opponent range is against non-chart players: at each solved decision, the weight the solver's opponent
range puts on the opponent's actual hand, field I against field E, on held-out hands.

## Arms
x = per deal, the sum over the hero's 2 hands of (treatment hero net - control hero net) in bb. bb/100 = 50 x
mean(x). CI = mean +- 1.96 x 50 x sd / sqrt(deals). Two separate recomputations match the bench's printed CI on every
arm:
- the mean and sd recomputed from the per-deal list in each JSON (separate code from the bench's summary);
- the half-width recomputed by hand from the printed sd and deal count (the column below).

These numbers are not comparable with the heads-up files: this is a gain against a field, not one bot against
another.

| arm | run | treatment vs control C0 | field | deals | mean bb/100 | sd/deal (bb) | half-width = 1.96*50*sd/sqrt(n) | 95% CI | bar | result |
|---|---|---|---|---|---|---|---|---|---|---|
| M-50e | R1 | T-chart | E | 20,000 | +3.81 | 4.385 | 3.04 | [+0.77, +6.85] | bar 1: lower > 0 | pass |
| M-100e | R3 | T-chart | E | 20,000 | +14.34 | 8.404 | 5.82 | [+8.51, +20.16] | bar 1: lower > 0 | pass |
| M-50i | R2 | T-chart | I | 20,000 | -9.52 | 5.286 | 3.66 | [-13.18, -5.86] | bar 2: lower > 0 | **fail** |
| M-100i | R4 | T-chart | I | 20,000 | -10.07 | 9.607 | 6.66 | [-16.72, -3.41] | bar 2: lower > 0 | **fail** |
| N-50e | R1 | T-narrow | E | 20,000 | +13.81 | 5.121 | 3.55 | [+10.26, +17.36] | bar 1: lower > 0 | pass |
| N-100e | R3 | T-narrow | E | 20,000 | +28.83 | 10.169 | 7.05 | [+21.79, +35.88] | bar 1: lower > 0 | pass |
| N-50i | R2 | T-narrow | I | 20,000 | -2.57 | 6.621 | 4.59 | [-7.16, +2.02] | bar 2: lower > 0 | **fail** |
| N-100i | R4 | T-narrow | I | 20,000 | +4.01 | 12.258 | 8.49 | [-4.49, +12.50] | bar 2: lower > 0 | **fail** |
| C-board | R1 | T-board (wrong river board) | E | 20,000 | -23.42 | 6.846 | 4.74 | [-28.17, -18.68] | upper < 0 | valid |

C0 = `expert/sixmax=1/river=0`, T-chart = `expert/sixmax=1/river=1`, T-narrow = `expert/sixmax=1/river=1/ranges=narrow`,
T-board = `expert/sixmax=1/river=scrambled`. Field E = `expert/sixmax=1/river=0`, field I = `intermediate`.

- **T-chart**: bar 1 PASS (M-50e AND M-100e lower > 0); bar 2 **FAIL** (both I arms are below 0) → "self-play
  only", not recommended.
- **T-narrow**: bar 1 PASS (N-50e AND N-100e lower > 0); bar 2 **FAIL** (neither I arm has lower > 0) → "self-play
  only", not recommended.
- The rule choosing between chart and narrow applies only if both treatments pass both bars. Neither did, so it is
  not applied.

### N minus M per run (paired: same deals; reported without a bar)
| run | field, depth | N minus M bb/100 | sd/deal | 95% CI |
|---|---|---|---|---|
| R1 | E, 50 bb | +10.00 | 4.307 | [+7.02, +12.99] |
| R2 | I, 50 bb | +6.95 | 5.519 | [+3.13, +10.78] |
| R3 | E, 100 bb | +14.50 | 8.523 | [+8.59, +20.41] |
| R4 | I, 100 bb | +14.07 | 10.791 | [+6.59, +21.55] |

The narrowed ranges beat the chart ranges in every run, against both fields. Against field I that is mostly a
smaller loss than the chart ranges' loss, not a gain over ADVANCED.

## Controls
| control | required | observed | reading |
|---|---|---|---|
| C-board (R1, wrong river board fed to the solve) | 95% CI upper < 0 | -23.42 [-28.17, -18.68] | met: the bench sees river play |
| pairing_mismatches, R1 | 0 | 0 of 3,660 checked hands (per treatment) | run valid |
| pairing_mismatches, R2 | 0 | 0 of 3,061 | run valid |
| pairing_mismatches, R3 | 0 | 0 of 3,606 | run valid |
| pairing_mismatches, R4 | 0 | 0 of 3,055 | run valid |

The pairing check also fired where it should in the test suite (`test_river_multiway.py`: a treatment that differs
before the river, replayed in all worlds, gives mismatches > 0; identical worlds give 0).

## Validity counters (treatment side; decisions counted only in the hands replayed in that world)
| arm | river_solver | solver failures | river_6max_hu | no_line | unmapped | capped | narrowed | narrow_empty | narrow_skip | river_multiway | chip errors | unfinished |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| M-50e | 3,785 | 0 | 4,189 | 404 (9.6%) | 0 | 0 | n/a | n/a | n/a | 57 | 0 | 0 |
| N-50e | 3,793 | 0 | 4,197 | 404 (9.6%) | 0 | 0 | 3,793 | 0 | 0 | 57 | 0 | 0 |
| C-board | 3,798 | 0 | 4,202 | 404 (9.6%) | 0 | 0 | n/a | n/a | n/a | 57 | 0 | 0 |
| M-50i | 5,689 | 0 | 10,413 | 4,723 (45.4%) | 1 | 0 | n/a | n/a | n/a | 178 | 0 | 0 |
| N-50i | 5,736 | 0 | 10,460 | 4,723 (45.2%) | 1 | 0 | 5,736 | 0 | 0 | 178 | 0 | 0 |
| M-100e | 4,236 | 0 | 4,834 | 598 (12.4%) | 0 | 0 | n/a | n/a | n/a | 60 | 0 | 0 |
| N-100e | 4,249 | 0 | 4,847 | 598 (12.3%) | 0 | 0 | 4,249 | 0 | 0 | 60 | 0 | 0 |
| M-100i | 5,755 | 0 | 10,566 | 4,811 (45.5%) | 0 | 0 | n/a | n/a | n/a | 188 | 0 | 0 |
| N-100i | 5,807 | 0 | 10,618 | 4,811 (45.3%) | 0 | 0 | 5,807 | 0 | 0 | 188 | 0 | 0 |

- Every arm is valid: river_solver > 0, solver failures 0 (below 1%), chip errors and unfinished hands 0 over the
  control and treatment worlds of each arm. The control side made 0 solver decisions in every arm.
- `no_line` (in % of river_6max_hu) is below the 50% flag in every arm. In field I it is about 45%: the
  intermediates' limps and cold calls leave no chart line, and those rivers play ADVANCED in both worlds.
- `river_multiway` here counts only the 3+-player river decisions in the hands replayed in the treatment world.
  The full count is the control-world exposure below.

## Exposure: the hero's 6-max river decisions (control world, all 40,000 hero hands per run)
| run | hero river decisions | two live players | three or more | hands replayed (two-live decision) | new path, T-chart | new path, T-narrow |
|---|---|---|---|---|---|---|
| R1 (E, 50) | 4,434 | 4,073 (91.9%) | 361 (8.1%) | 3,601 | 85.4% | 85.5% |
| R2 (I, 50) | 11,580 | 10,418 (90.0%) | 1,162 (10.0%) | 9,741 | 49.1% | 49.5% |
| R3 (E, 100) | 5,004 | 4,630 (92.5%) | 374 (7.5%) | 4,099 | 84.7% | 84.9% |
| R4 (I, 100) | 11,767 | 10,576 (89.9%) | 1,191 (10.1%) | 9,756 | 48.9% | 49.3% |

"New path" = the treatment's `river_solver` over the hero's 6-max river decisions: the share of 6-max rivers that
are heads-up AND solved, as pre-registered. Its numerator comes from the treatment world and its denominator from
the control world. After the first changed decision, the treatment world can have a different number of river
decisions, so the share is approximate (inferred, not measured, to within a few decisions). In C-board it is
85.7%. Rivers with three or more live players were never sent to the solver.

## Time per decision (treatment side)
| arm | solves: n, median / p95 / max (s) | narrowing: n, median / p95 / max (s) |
|---|---|---|
| M-50e | 3,659, 0.043 / 0.390 / 0.831 | n/a |
| N-50e | 3,739, 0.042 / 0.368 / 1.137 | 3,793, 0.791 / 1.544 / 2.766 |
| C-board | 3,662, 0.042 / 0.388 / 1.036 | n/a |
| M-50i | 5,587, 0.076 / 0.483 / 1.090 | n/a |
| N-50i | 5,731, 0.072 / 0.462 / 1.101 | 5,736, 0.937 / 1.509 / 2.375 |
| M-100e | 4,147, 0.075 / 0.649 / 1.789 | n/a |
| N-100e | 4,209, 0.072 / 0.635 / 1.977 | 4,249, 0.850 / 1.509 / 2.863 |
| M-100i | 5,681, 0.154 / 0.834 / 1.987 | n/a |
| N-100i | 5,805, 0.143 / 0.812 / 2.313 | 5,807, 0.876 / 1.457 / 2.420 |

Narrowing took a median of 0.8-0.9 s per decision. The pre-registration assumed ~0.3 s, taken from
`RESULTS_RANGE.md`, whose heads-up arms have medians of 0.03-0.39 s (`range_*.txt`). This was not investigated.
Hypotheses only: another job shared the machine during these runs; per-board equity tables may be reused less across
the hands of a 6-max chunk.

## Run time
| run | start (UTC) | end (UTC) | wall | pre-registered estimate |
|---|---|---|---|---|
| R1 | 2026-12-15 20:49:27 | 21:26:04 | 36.6 min | ~22 min |
| R2 | 21:26:15 | 22:23:58 | 57.7 min | ~50 min |
| R3 | 22:24:11 | 23:04:34 | 40.4 min | ~26 min |
| R4 | 23:04:35 | 2026-12-16 00:08:20 | 63.8 min | ~55 min |

Total 3 h 19 min, against an estimate of ~2.6 h (up to ~4 h under contention). Shrink rule after R2: 36.6 + 57.7 +
1.2 x 36.6 + 1.1 x 57.7 = 201.7 min (3.4 h), which is below 6 h, so R3 and R4 ran the full 20,000 deals.

## Against the written guess
| quantity | guessed | observed |
|---|---|---|
| two live players, share of hero 6-max river decisions | ~90% | 89.9-92.5% |
| new path share, field E | 75-85% | 84.7-85.5% |
| new path share, field I | 20-35% | 48.9-49.5% |
| sd/deal (E50, E100, I50, I100), T-chart | 4 / 7 / 3 / 5 | 4.4 / 8.4 / 5.3 / 9.6 |
| M-50e / M-100e / M-50i / M-100i | +1 / +4 / 0 / +1 | +3.8 / +14.3 / -9.5 / -10.1 |
| N-50e / N-100e / N-50i / N-100i | +4..+10 / +10..+20 / 0..+3 / 0..+5 | +13.8 / +28.8 / -2.6 / +4.0 |
| C-board | -15..-40 | -23.4 |

The guess got the direction of both bars right: bar 1 more even, bar 2 more likely to fail. It did not foresee
that the chart-range solve would lose clearly against the INTERMEDIATE field.

## Implementation checks (2e6619c, before the runs)
- `tests/test_river_multiway.py` (25 tests + 1 real-binary test) copied into a checkout of f4c52fe: 25 failed, 1
  skipped. 24 failed on missing names (the 6-max code did not exist) and 1 on a behaviour assertion (the 6-max chart
  was not read with the setting on). At 2e6619c: all pass, and the real-binary test passes with the CPU solver.
- Full suite at 2e6619c without the solver binary: 489 passed, 13 skipped (12 need the solver binary, 1 needs
  numpy), 1 xfailed. With the binary, `test_river_multiway.py` + `test_river_solver.py`: 75 passed.
- Setting off: the golden master was identical (484 of 484 hands). Seeded EXPERT hands with the river solve and
  narrowing on (a fake in-process solver) were also identical to f4c52fe: 300 heads-up hands (182 solved river
  decisions), 150 hands with 6 EXPERT bots, and 150 with 3 EXPERT and 3 INTERMEDIATE. Positive control: with
  `POKER_EXPERT_6MAX=1` both 6-handed records changed, and the heads-up record did not.

## What was not measured
- **Why the chart-range solve loses against field I** (observed: -9.5 and -10.1). Hypothesis, not measured: an
  INTERMEDIATE player who takes a chart line (e.g. calls an open) holds a range different from the chart's, so the
  solver plays a strategy that is good against the wrong range. The pre-registered next step above measures
  exactly this, and has not been run.
- Rivers with three or more live players (about 8-10% of the hero's 6-max river decisions) are not solved and were
  not attempted: the solver is two-player only.
- 25 bb; fields of ADVANCED or BEGINNER bots; mixed fields; humans; hands dealt to 3-5 players.
- 6-max chart preflop against ADVANCED preflop: both worlds use the chart, so its effect is not in these numbers.
- The narrowing time per decision (above) was not profiled.
