# Addendum to EXPECTED_RIVER.md (written after the implementation, before any acceptance run)

`EXPECTED_RIVER.md` is unchanged. The implementation exposed counters the pre-registration did not name; this file
fixes how they are read, before any seed-13 run.

- **"Solver failures" in the validity bar** = `river_solver_fail` only: timeouts, error replies, malformed replies,
  a dead process. They must stay below 1% of river decisions that reached the solver.
- **`river_no_line`** (the preflop line is not on the chart, e.g. a limp or an off-chart 3-bet size) and
  **`river_unmapped`** (the river line does not fit the tree): those decisions play ADVANCED's river by design. They
  are **reported, with no bar**. This can only make bar 1 harder to pass (the treatment is applied less often), never
  easier. If they exceed 50% of EXPERT's river decisions in an arm, the result says so in its first line.
- **`river_capped`** (stopped by the time cap): the strategy is used, as implemented; reported per arm.
- Runs are multi-threaded and time-capped, so a rerun of a seed may not reproduce bit for bit; not required.
- Settings for all arms: `POKER_PFSOLVE_THREADS=2`, `--workers 6`, `--chunks 40`, default time cap.
