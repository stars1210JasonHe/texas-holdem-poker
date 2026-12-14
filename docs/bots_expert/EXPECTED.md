# EXPERT bot level: pre-registered acceptance (written before the acceptance runs)

Committed before any acceptance run below. Code under test: commit 66ac7ed (EXPERT = push/fold in the SB-vs-BB
subgame + ADVANCED elsewhere; benchmark with reset depth, side options and the all-in column) on branch
`wip-bots-expert`. No preflop table (`poker_engine/data/preflop_*.json`) exists at that commit: EXPERT plays
ADVANCED preflop above the push/fold depth. Anything run before this file existed is listed under "Already seen".

Instrument for every arm: `python tests/bench_variant_levels.py OUT.json --variants nlhe --chunks 20 --workers 6`
plus the arguments given per arm (duplicate heads-up NLHE: each deal is played twice with seats and hole cards
swapped and the same board; both stacks reset to `--stack-bb` big blinds every hand; bb/100 of the first-named side;
95% CI = mean +- 1.96 SE over deals). Each run's text output and JSON are saved next to this file.

## Already seen (not acceptance)

- P1 (the push/fold table): exploitability <= 1e-7 bb at every stack by the independent best response; toy-game
  control passes (docs/bots_expert/PUSHFOLD.md).
- A smoke run of the new benchmark options (seed 1, 30 deals per pair, 10 bb reset, NOT an acceptance run, and its
  deals overlap the seed-1 deals of arm D below): expert:advanced -15.0 [-105.7, +75.7], expert/permuted=7:advanced
  -111.8 [-218.0, -5.6], expert/switch=20:expert/switch=0 -3.5 [-55.0, +48.0] bb/100; EXPERT's SB used the chart in
  all 30 of its SB hands. Too small to mean anything; listed because I saw it.
- The golden master (tests/golden_master.py, 100 games) is byte-identical to tests/golden/nlhe_baseline.jsonl with
  EXPERT added.

## What EXPERT is at each depth (by construction, checked by the decision counters the benchmark prints)

- At 50 bb and 100 bb reset, heads-up: the SB's effective stack (50 / 100 bb) is above the switch depth (12 bb), and
  the BB never faces a first-action SB shove of <= 25 bb (ADVANCED's SB never shoves as its first action at these
  depths; any later all-in comes after the BB has acted). With no preflop table, **EXPERT therefore plays exactly
  ADVANCED at every decision** at these depths: expert:advanced is ADVANCED against ADVANCED (only the random draws
  differ). Expected counters: pushfold_sb = pushfold_bb = preflop_table = 0.
- At 8-20 bb reset the chart acts: as SB on every hand up to the switch depth, and as BB when an SB shoves first.

## Pilot (for N; not acceptance)

`--stack-bb 50 --pairs expert:advanced --deals 500 --seed 2` (seed != 1).
N = ceil((140 x sd / 30)^2) deals per pair, rounded up to a multiple of 20 (the chunk count), with sd = the pilot's
sd per deal and Δ = 30 bb/100 (the smallest edge worth shipping, fixed in BOTS_PLAN v0.2 §6.7 before any run).

Pilot result (`pilot_50bb.txt`, `pilot_50bb.json`): **sd = 4.28 bb per deal -> (140 x 4.28 / 30)^2 = 398.8 -> N = 400 deals** per pair (filled in from the pilot, committed before arm A). The pilot also read: expert:advanced -5.1 [-23.9, +13.6] bb/100; decision counters pushfold_sb 0, pushfold_bb 0, preflop_table 0, advanced 2707 (EXPERT played ADVANCED at every decision, as stated above); all-in adjusted -1.2 [-21.0, +18.6] with sd 4.5, larger than the raw 4.3. At N = 400 the expected 95% half-width is about 21 bb/100.

## A. Required arm: 50 bb reset (the app's default room depth)

`--stack-bb 50 --seed 1 --deals N --pairs expert:advanced,expert:beginner,expert/permuted=7:advanced`

- **PASS** = expert:advanced 95% CI lower bound > 0 AND expert:beginner point estimate >= 0.
- Negative control in the same run: `expert/permuted=7` (every table lookup reads the row of another class;
  `poker_engine.expert_tables.permutation(7)`) must FAIL the same bar (its CI lower bound vs advanced must not be > 0).
- **Expectation (written before running): FAIL.** EXPERT is ADVANCED at this depth (above), so expert:advanced
  estimates 0: point near 0, CI lower bound below 0. expert:beginner should be positive (ADVANCED beat BEGINNER at
  100 bb: +22.6 [+14.7, +30.6], docs/bots_variants/RESULTS.md). The negative control is identical to EXPERT at this
  depth, so it fails the bar too, but at 50 bb it is **not discriminating** (it cannot be: no table is consulted);
  the discriminating negative control is arm D. A FAIL here is a legitimate result and is reported as such; nothing
  is tuned toward it. Per BOTS_PLAN §2 P4, a FAIL means EXPERT is not shipped as a selectable level on this evidence.

## B. Reported: 100 bb reset

`--stack-bb 100 --seed 1 --deals 4000 --pairs expert:advanced,expert:beginner,expert:intermediate`
No bar. Expectation: as arm A (EXPERT = ADVANCED): expert:advanced near 0; expert:beginner and expert:intermediate
near the ADVANCED numbers of RESULTS.md (+22.6 and +127.8).

## C. Switch point: push/fold SB above vs below each depth

For D in 8, 12, 16, 20: `--stack-bb D --seed 1 --deals 4000 --pairs expert/switch=99:expert/switch=0`
(switch=99: the SB pushes or folds at this depth; switch=0: the SB plays ADVANCED; both use the BB call chart when
the other shoves first).

- "Push/fold is not worse at D" = point estimate >= 0 bb/100 for the switch=99 side. The CI is reported.
- **Rule:** the default switch depth becomes the largest D in {8, 12, 16, 20} that is not worse. If none is, SB
  push/fold is switched off by default (switch 0) and the BB call chart stays.
- Expectation (a guess, not a measurement): not worse at 8 and 12; I have no basis for 16 and 20.

## D. Short-stack arm and the discriminating negative control: 10 bb reset

`--stack-bb 10 --seed 1 --deals 4000 --pairs expert:advanced,expert/permuted=7:advanced`
No pass bar for EXPERT here (reported). The negative control is discriminating only if it is visibly worse than
EXPERT in the same run: reported as expert:advanced minus permuted:advanced, with an unpaired SE.
Expectation (guess): expert:advanced > 0; permuted:advanced clearly < 0 (it shoves trash and folds good hands).

## P6: all-in EV adjustment

Every arm also prints `allin_adjusted` (the same bb/100 with the result of each hand where both players are all in
before the river replaced by its expectation). Reported only; the raw number is the acceptance number. Note added
before running: the adjustment is applied per hand, and in a duplicate deal only one of the two hands may be
adjusted, which can break the cancellation the duplicate format already gives; the adjusted sd may therefore be
larger, not smaller. Whether it is, is part of what is reported.

## Order

1. Commit this file. 2. Pilot (seed 2). 3. Write sd and N above, commit. 4. Arms A, B, C, D with seed 1.
5. RESULTS.md with every arm, CI, the negative controls and the instrument.
