# Held-out confirmation, second attempt at 100 bb against field I (H4)

Written before any run of this file. Basis: `RESULTS_RIVER_DEFAULT.md` (ae77e60): bars 2 and 3 passed, bar 1 (100 bb,
intermediate field) failed with A minus D0 = +12.01 [-3.03, +27.06], sd/deal 21.71 bb: under-powered for a comparison
whose arms differ from the first preflop decision. The owner chose (2026-12-17 09:48 UTC) to re-run only that cell
with three times the deals; pass → the default changes, fail → it does not.

## The run (one)
Same as H1 except the seed and the size: `tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 19
--chunks 120 --workers 6 --deals 60000 --warmup 400 --loss-source --replay-all --stack-bb 100 --field intermediate
--pairs "A+D0b:D0"`, `POKER_PFSOLVE_THREADS=2`, CPU solver, default time cap, every POKER_EXPERT_* variable unset.
A = `expert/sixmax=1/river=1/riverbet=advanced`; D0 = `expert/sixmax=0/river=0`; D0b =
`expert/sixmax=0/river=0/riverbet=solver`. **Seed 19: new deals** (13-18 were used before; H1's seed-18 data is not
pooled with this run). Time estimate: H1 took 37.9 min for 20,000 deals, so about 1 h 55 min. **Stop rule:** 3 h 30
min; if not finished by then it is stopped and reported as not run (no default change).

## Bar
**A minus D0, paired 95% CI over 60,000 deals: lower CI > 0.** Pass → the defaults change (`POKER_EXPERT_6MAX` 1,
`POKER_EXPERT_RIVER` on, `POKER_EXPERT_RIVER_BET` advanced) in a separate commit after this file's results, with the
test suites passing. Fail → no default change, and this line of work stops at "not shown at 100 bb".

## Controls (as in EXPECTED_RIVER_DEFAULT.md and its addendum)
K1 (sum errors, records vs x: 0 / 0), K1b (per-deal mean vs the bench: ~0), K4 (D0b minus D0 exactly 0 on every deal,
D0b's pairing mismatches 0; A's count reported, not judged), K5 (alignment errors, unattributed decisions: 0 / 0),
K6 (chip errors, unfinished: 0 / 0), K7 (A's solve-decided river checks 0, A's `river_bet_advanced` and
`river_solver` > 0, D0's `river_solver` 0), K8 (A's `river_solver_fail` 0). Any of these failing: no verdict.

## The guess (written before the data)
A minus D0 about +12, sd/deal about 21.7, so the half-width is about 1.96 x 50 x 21.7 / sqrt(60,000) = 8.7: expected
about +12 [+3, +21], a pass. If the true difference is below about +9 the run is likely to fail even though A is
ahead: this run can show "A is better at 100 bb", not "A is not better".
