# EXPERT acceptance A3: results (FAIL)

Pre-registration: `EXPECTED_A3.md`, pushed (5bad51a) before any A3 run. Code at that commit. Seed 11, `--chunks 40
--workers 8`. Raw output: `a3_50.*`, `a3_100.*`, `a3_25.*`, `a3_ctrl.*` in this folder. Runs 07:15Z to 08:11Z
2026-12-15.

| arm | pair | deals | bb/100 | 95% CI | sd/deal | bar | result |
|---|---|---|---|---|---|---|---|
| A3-50 | expert vs advanced | 40000 | -1.5 | [-7.6, +4.5] | 12.3 | lower bound > 0 | **fail** |
| A3-50 | expert vs beginner | 40000 | +36.4 | [+33.4, +39.4] | 6.2 | point >= 0 | pass |
| A3-100 | expert vs advanced | 40000 | +9.6 | [+0.6, +18.6] | 18.4 | lower bound > 0 | pass |
| A3-100 | expert vs beginner | 40000 | +40.4 | [+36.8, +43.9] | 7.2 | point >= 0 | pass |
| A3-25 | expert vs advanced | 20000 | +6.0 | [+0.4, +11.6] | 8.1 | upper bound > 0 | pass |
| control | expert/permuted=7 vs advanced | 10000 | -37.0 | [-52.7, -21.3] | 16.0 | must fail | fails (valid) |

Validity: `preflop_table` > 0 for EXPERT in every arm (53280 / 53380 / 26564 / 13401 decisions vs advanced);
chip errors 0 and unfinished hands 0 everywhere; the scrambled-table control fails the bar. Every CI was recomputed
from the file's sd and deal count (50 x sd / sqrt(deals) x 1.96) and matches the printed one.

## Verdict
**FAIL**: A3-50 does not pass (CI lower bound -7.6). The decision rule needs all three arms, so EXPERT stays
unselectable. A3-100 and A3-25 passing does not change that.

## Against the expectation
`EXPECTED_A3.md` guessed "close to a coin flip, leaning FAIL" and A3-100 more likely to pass than A3-50. Both held.
B2's 50 bb point estimate (+6.9 on seed 3) was not reproduced on seed 11 (-1.5); the two CIs overlap.

## What this does and does not say
- At 50 bb, EXPERT (GTOpen preflop tables + ADVANCED postflop) is not measurably better than ADVANCED: the CI
  excludes an edge above +4.5 bb/100.
- At 100 bb and 25 bb a small positive edge is measured (lower bounds +0.6 and +0.4), each from one seed.
- The tables matter: the same bot with the table rows scrambled loses 37 bb/100.
- Postflop play is ADVANCED's in every arm, so these results say nothing about a solver-based postflop.
