# EXPERT river solve in 6-max hands that are heads-up on the river: pre-registered acceptance

Written 2026-12-15 ~20:00 UTC, before the 6-max path is implemented and before any run with it.
`RESULTS_RANGE.md` (a06eb93): the narrowed river solve passed its bars in expert-vs-expert play (N-50 +25.3
[+18.6, +32.1]), but against an `intermediate` opponent the gain of narrowing over the chart ranges was +2.8
[-10.3, +15.8], not distinguishable from 0, and that arm had no bar. This file therefore puts a bar on an arm whose
other seats are NOT expert. `EXPECTED_RIVER.md`, its addendum and `EXPECTED_RANGE.md` are unchanged: same solver,
same river tree and menu, same accuracy target and time cap, same narrowing model; only where the solve may run
changes.

## Scope: what is new, and what stays ADVANCED
Today the river solve runs only in hands dealt to exactly two players (`poker_engine/river_solver.py`: "a pot that
became heads-up from 6-max plays ADVANCED"). New: **hands dealt to exactly 6 players in which exactly two players are
live on the river**.
- **The solver is two-player only** (GTOpen's postflop solver takes one OOP range and one IP range). A river with
  three or more live players is not solved and plays ADVANCED's river, as now. No attempt is made to solve a
  multi-way pot or to reduce it to two players.
- Hands dealt to 3, 4 or 5 players: ADVANCED (there is no chart for them).
- **Ranges: the 6-max preflop chart** for each player's seat and the preflop line actually played (the product of the
  chart probabilities of the actions that player took, per class, board cards removed), as the heads-up solve does
  with the heads-up chart. Seats: UTG, HJ, CO, BTN, SB, BB (`PREFLOP_TABLE_SCHEMA.md`).
- **A chart line** in 6-max: every player other than the two finalists only folds preflop (no third player puts in
  more than a blind, so the flop and turn are heads-up), and the finalists' actions follow chart nodes: the opener is
  first in (`<P>:open`), the other faces that one raise (`<Q>:vs_<P>_open_<size>`), then 3-bet and 4-bet nodes as in
  the heads-up solve. Anything else (a limp, a cold call followed by a third player, a squeeze, a folded raiser's
  money in the pot, a 5-bet, a multi-way flop that later became heads-up) has no chart range: counted in
  `river_no_line`, ADVANCED for that decision.
- River tree as in `EXPECTED_RIVER.md`: pot at the start of the river (now including dead money from folded
  players), effective stack = the smaller of the two finalists' stacks, OOP = the finalist who acts first after the
  flop (the one nearer the button's left).
- The folded players' cards are unknown and are not removed from the ranges (the chart itself was solved with
  GTOpen's card-removal model).

**The 6-max chart** (`preflop_6max_25bb.json`, `_50bb`, `_100bb`) was generated outside this repo with GTOpen at the
same commit as the heads-up tables (3785ce5a, Apache-2.0): open 2.5 bb from every seat, 3-bet 3x, 4-bet 2.3x,
all-in always offered, no limp, 5-bet all-in only; only heads-up lines are exported (95 nodes per file); total
best-response gap 0.0087 bb (50 bb, stopped on its 2 h budget), 0.0058 bb (100 bb, same), 0.0048 bb (25 bb), against
GTOpen's UI target of 0.005 bb; 14-38 nodes per file are flagged low-reach (not converged per GTOpen's README).
The generation side's pre-registered sanity checks, extraction check and validation with this repo's loader passed;
the repo's own loader validation is re-run as a test in step 2. The probabilities are added as generated; only the
free-text `meta.generator` field is reworded, as was done for the heads-up tables.

## Setting
`POKER_EXPERT_6MAX` = 0 | 1, **default 0**; bench option `expert/sixmax=1`. With 1:
1. EXPERT reads the 6-max charts (shipped in `poker_engine/data/6max/`) in hands dealt to exactly 6 players
   (preflop, through the existing table code path; heads-up behaviour unchanged);
2. when the river solve is on (`POKER_EXPERT_RIVER`, default off), it also solves 6-max rivers as above.
With 0 (default): exactly today's behaviour (6-max charts not read, 6-max rivers ADVANCED). The two parts are one
setting because the solve's ranges assume both players played the chart; a solve on top of ADVANCED preflop would
feed the hero a range it did not play.
Narrowing: the existing `POKER_EXPERT_RIVER_RANGES` = chart | narrow (**default chart**, i.e. narrowing off) applies
to the 6-max solve too. No default changes in this work, whatever the outcome.

## Narrowing in 6-max (`ranges=narrow`)
The model, thresholds, floor and fallbacks of `EXPECTED_RANGE.md`, with only what 6-max forces:
- the flop and turn are heads-up (a chart line has no third player), so ADVANCED's thresholds for one opponent apply;
- pot odds and SPR use the real pot, including dead money from folded players;
- ADVANCED's position with two players left is `late` for the button and `early` for everyone else
  (`Table._position_of`), so q_semi = 0.30 and the bluff-raise term apply only to a finalist who is the button; a
  finalist in position who is not the button (e.g. CO vs BB) uses 0.15 and no bluff-raise, exactly as ADVANCED plays;
- reads: as in the heads-up narrowing (the hero's counts of the opponent; the hero's counts of itself).

## Benchmark: 6-max paired replay (new, built and tested in step 2)
The bench today plays heads-up duplicate deals only; it cannot seat six players. Step 2 extends
`tests/bench_variant_levels.py` with `--seats 6`:
- 6 seats, every stack reset to `--stack-bb` before every hand, seat 0 the button. One hero seat; the other five are
  the field (`--field`, one side spec for all five).
- **A deal** = one deck seed played with the hero in seat s and again in seat s+3 (s = deal index mod 3, so the hero
  sits in every position equally often). Each of these two hands is played once per world: the control world (hero =
  the control spec) and each treatment world (hero = a treatment spec), with the same global random seed at the start
  of the hand and the same opponent-model memory (below). The worlds are therefore identical until the hero's first
  river decision that the treatment changes.
- **Result per deal** x = sum over its 2 hands of (treatment hero's net - control hero's net), in bb.
  bb/100 = 50 x mean(x) = the treatment's gain per 100 hero hands. **CI = mean +- 1.96 x 50 x sd / sqrt(deals)**, sd =
  the standard deviation of x: the same formula as every earlier file. Not comparable with the heads-up numbers
  (another bench, another unit: a gain against a field, not one bot against another).
- Opponent-model memory: per chunk, 100 warm-up hands in the control world (not scored), then a snapshot of every
  bot's opponent statistics, restored before every scored hand in every world: reads reflect the field's type but do
  not drift apart between worlds.
- **Replay only where a treatment can differ**: treatment worlds are played only for hands in which the control
  hero faced a river decision with exactly two live players (a superset of the hands where the solve can act; before
  that decision the worlds are identical by construction); other hands add 0 to x. Check: every 10th deal is played
  in all worlds regardless, and in every hand where the control hero had no such decision the treatment world must
  equal the control world exactly (hero net and the full action log); differences are counted as
  `pairing_mismatches`. The test suite shows this check fires on a treatment that differs before the river. In this
  mode a treatment may differ from the control only in the `river` and `ranges` options (the bench refuses others).
- Chunk seeds depend on the seed, the chunk index, the variant, the field and the control spec, not on the
  treatments: all treatments of a run play the same deals, so treatment differences are paired.

## Arms
All runs: `tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 13 --chunks 40 --workers 6`,
`POKER_PFSOLVE_THREADS=2`, default time cap, CPU only. Specs:
- control **C0** = `expert/sixmax=1/river=0`;
- **T-chart** = `expert/sixmax=1/river=1` (chart ranges), **T-narrow** = `expert/sixmax=1/river=1/ranges=narrow`,
  **T-board** = `expert/sixmax=1/river=scrambled` (the solve fed a wrong river board, as C-board before);
- field **E** = `expert/sixmax=1/river=0` (five EXPERT bots, solve off: their flop and turn play IS the narrowing
  model: the self-play analogue); field **I** = `intermediate` (five INTERMEDIATE bots: other preflop, another
  flop/turn rule, no reads: not self-play). ADVANCED is not used as the non-expert field because its flop/turn rule is
  the narrowing model.

| run | order | command options | arms |
|---|---|---|---|
| R1 | 1st | `--stack-bb 50 --deals 20000 --field E --pairs T-chart+T-narrow+T-board:C0` | M-50e, N-50e, C-board |
| R2 | 2nd | `--stack-bb 50 --deals 20000 --field I --pairs T-chart+T-narrow:C0` | M-50i, N-50i |
| R3 | 3rd | `--stack-bb 100 --deals 20000 --field E --pairs T-chart+T-narrow:C0` | M-100e, N-100e |
| R4 | 4th | `--stack-bb 100 --deals 20000 --field I --pairs T-chart+T-narrow:C0` | M-100i, N-100i |

(M = T-chart vs C0, N = T-narrow vs C0; e/i = field.) Reported with no bar: N minus M per run (paired, same deals).

**Deal counts and expected run time, written before any run.** Basis, measured on the parent commit's code with a
throwaway script outside the repo (no river solve, no treatment, 400 hands per setting, 4 processes in parallel,
the 6-max charts from a temporary data folder): 6 EXPERT bots 10.5 hands/s per process at 50 bb, 9.0 at 100 bb;
EXPERT + 5 INTERMEDIATE 3.5 at both depths. Two live players on the river in 0.28 (E) / 0.57 (I) of hands, three or
more in 0.02 / 0.05. Per river decision, from `RESULTS_RANGE.md`: solve ~0.05 s, narrowing ~0.3 s (median).
Estimate per deal (2 control hands, replays, the 10% full-replay check): R1 ~0.39 s, R2 ~0.9 s, R3 ~0.43 s,
R4 ~1.0 s; on 6 workers: R1 ~22 min, R2 ~50 min, R3 ~26 min, R4 ~55 min, **total ~2.6 h**; up to ~4 h if another
job slows the machine by half. Budget: about 6 h. **Shrink rule (time only, fixed now)**: after R2, if R1 + R2
measured wall time + 1.2 x R1 + 1.1 x R2 exceeds 6 h, R3 and R4 run with 10,000 deals instead of 20,000 and the
results say so. A run still going at 6.5 h total wall time is stopped; its arms are reported as not run and any bar
needing them is "not reached".

## Bars (per treatment T = chart or narrow; same form as `EXPECTED_RIVER.md` bar 1)
1. **Self-play analogue (field E)**: T-50e AND T-100e: 95% CI lower bound > 0.
2. **Non-expert field (field I)**: T-50i AND T-100i: 95% CI lower bound > 0.
- **Controls**: C-board must have its 95% CI **upper bound < 0**, else no arm can be read (the benchmark does not see
  river play) and every bar is "not reached". `pairing_mismatches` must be 0 in each run, else that run is void.
- **Validity, per arm**: `river_solver` > 0 on the treatment side; solver failures (`river_solver_fail`) below 1% of
  decisions that reached the solver; chip errors 0 and unfinished hands 0 over the hands of that arm's worlds; else
  the arm is void, and a bar needing a void arm is "not reached".
- **Reported without a bar**: how many of the hero's 6-max river decisions had exactly two live players, how many
  took the new path (`river_solver` over the hero's 6-max river decisions: the share of 6-max rivers that are
  heads-up AND solved), `river_no_line` (flagged in the results' first line if above 50% of the hero's heads-up
  6-max river decisions, as in the addendum), `river_unmapped`, `river_capped`, `river_narrow_empty` (flagged above
  1% of narrowed decisions), `river_narrow_skip`, solve and narrowing time per decision (median / p95 / max), N minus
  M per run.
- No bar is loosened or re-specified after seeing data; if one proves mis-specified, the results say so and keep the
  verdict as written.

## What each outcome leads to
**No outcome changes a default in this work**: `POKER_EXPERT_6MAX` stays 0, `POKER_EXPERT_RIVER` off,
`POKER_EXPERT_RIVER_RANGES` chart. The results go to the project owner with a recommendation:
- T passes bars 1 AND 2: T is recommended for 6-max rivers whenever the river solve is enabled. If both treatments
  pass both bars, narrow is recommended only if N minus M has lower bound > 0 in both I-runs; else chart (simpler).
- T passes bar 1 but fails bar 2: "self-play only"; T is not recommended. Bar 2 decides; bar 1 alone never does.
- T fails bar 1: T is not recommended in any field.
- Both treatments fail bar 2: the next step is not a bigger sample. First measure how wrong the assumed opponent
  range is against non-chart players: at each solved decision, the weight the solver's opponent range puts on the
  opponent's actual hand, field I against field E, on held-out hands; only then consider ranges built from the
  opponent's observed preflop frequencies.
- C-board not below 0: nothing can be read; the instrument is fixed before anything else.

## Expectation (a guess, written before any run)
- Exposure: about 90% of the hero's 6-max river decisions have two live players in both fields; the share that takes
  the new path (also a chart line) about 75-85% in field E and 20-35% in field I (intermediates limp and cold-call).
- sd per deal: about 4 bb (E, 50), 7 (E, 100), 3 (I, 50), 5 (I, 100): half-widths about 2.8 / 4.9 / 2.1 / 3.5.
- T-chart: M-50e +1, M-100e +4, M-50i 0, M-100i +1 (bb/100): bar 1 more likely fails (50 bb), bar 2 likely fails.
- T-narrow: N-50e +4 to +10, N-100e +10 to +20, N-50i 0 to +3, N-100i 0 to +5: bar 1 about even, bar 2 more likely
  fails than passes.
- C-board: -15 to -40, clearly below 0.

## Not covered by this pre-registration
6-max chart preflop vs ADVANCED preflop (not measured: both worlds use the chart); 25 bb; fields of ADVANCED or
BEGINNER bots; mixed fields; humans; any solve of a pot with three or more players.
