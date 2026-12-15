# EXPERT with GTOpen heads-up preflop tables: results

Pre-registration: `EXPECTED_TABLES.md` (commits 367a2b6, a59ec51, before any run with a table). Tables added in
9b6c93e. Instrument as in `RESULTS.md`. Raw output: `a2_50bb_tables.*`, `b2_50bb_tables.*`, `b2_100bb_tables.*`.
Every run: 0 unfinished hands, 0 chip-conservation errors.

**Verdict: A2 FAILS as pre-registered. EXPERT stays unselectable.** The larger reported runs show EXPERT with the table
is not distinguishable from ADVANCED; the A2 point estimate was far from the larger-sample estimates (see the flaw
below).

## A2. Required arm, 50 bb reset, seed 1, N = 400 deals

| pair | bb/100 | 95% CI | sd/deal | table / ADVANCED decisions |
|---|---|---|---|---|
| expert : advanced | -83.1 | [-139.4, -26.8] | 11.5 | 535 / 1614 |
| expert : beginner | +36.0 | [+10.7, +61.2] | 5.2 | 410 / 1384 |
| expert/permuted=7 : advanced | -56.5 | [-124.8, +11.8] | 13.9 | 539 / 1719 |

PASS needs expert:advanced lower bound > 0: -139.4, **FAIL**.

### A flaw in the pre-registration

N = 400 was carried over from arm A, where it came from the pilot sd of 4.28 bb per deal **without** a table. With the
table the sd per deal is 11.5 (A2) and 11.4 (B2): the bigger 3-bet and 4-bet pots raise the variance. The plan's own
formula then gives N = (140 x 11.5 / 30)^2 = about 2,880 deals. EXPECTED_TABLES.md should have required a new pilot
for N; it did not. A2 is reported as run, and its FAIL stands under the rule as written, but at N = 400 it is
underpowered and its point estimate is not reliable (next section).

## B2. Reported, no bar, 4000 deals each

| run | pair | bb/100 | 95% CI | sd/deal | table / ADVANCED decisions |
|---|---|---|---|---|---|
| 50 bb, seed 3 | expert : advanced | +6.9 | [-10.7, +24.5] | 11.4 | 5320 / 16885 |
| 50 bb, seed 3 | expert/permuted=7 : advanced | -37.2 | [-61.5, -12.8] | 15.7 | 5345 / 17664 |
| 100 bb, seed 1 | expert : advanced | +20.2 | [-8.0, +48.3] | 18.2 | 5325 / 17112 |
| 100 bb, seed 1 | expert : beginner | +40.9 | [+30.1, +51.7] | 6.9 | 4134 / 13746 |

- 50 bb: expert minus permuted = +44.1, unpaired SE 15.3, 95% CI [+14.1, +74.1]. The benchmark sees the table's
  content: the real table is clearly better than a shuffled one.
- 50 bb: expert:advanced +6.9 vs A2's -83.1 on different deals: difference 90.0, unpaired SE 30.1 (about 3 SE).
  Inferred, not measured: with 50 bb stacks a few large pots dominate a 400-deal sample. No arm isolates it.
- Neither expert:advanced CI excludes 0. At these sample sizes EXPERT with the table is not shown to be better or
  worse than ADVANCED.
- After A2 I wrote down a guess that GTOpen's preflop ranges mismatch ADVANCED's postflop play. B2 does not support
  it; it is withdrawn.

## What a pass would need

A rerun with N from a with-table pilot (about 2,900 deals per pair at sd 11.5), on a fresh seed, with the bar
unchanged. Given B2's +6.9 at 50 bb, a lower bound above 0 at that N is unlikely.
