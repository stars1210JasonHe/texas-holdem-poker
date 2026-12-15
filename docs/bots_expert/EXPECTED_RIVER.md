# EXPERT with a live river solve: pre-registered acceptance (written before any implementation or run)

Written 2026-12-15 ~10:30 WEST, before the river solver is wired in and before any run with it. A3
(`RESULTS_A3.md`) failed at 50 bb with GTOpen preflop tables + ADVANCED postflop. This adds one thing: on the river,
heads-up, EXPERT solves the river subgame live with GTOpen's postflop solver (an external program; when it is
missing, times out or errors, EXPERT plays ADVANCED's river as now). Flop and turn stay ADVANCED.

Timing basis (measured outside this repo): a river subgame reaches 0.3% of the pot in 0.06-0.27 s.

## Treatment
- River tree: the pot and effective stack at the start of the river; bet 33% / 75% pot, raise 3x, all-in.
  A real bet or raise that is not on the menu is put into the tree at its exact size (re-solve from the start of
  the river).
- Ranges: both players' preflop-chart ranges for the preflop line actually played, with board cards removed.
  **Not narrowed by flop or turn actions**: a known simplification, and the main reason this may not help.
- Accuracy target 0.5% of the pot, a time cap per solve, the bot samples its action from the solved strategy for
  its own hand.

## Arms (`--variants nlhe --seed 13`)
- R-50: `--stack-bb 50 --deals 20000 --pairs expert/river=1:expert/river=0`
- R-100: `--stack-bb 100 --deals 20000 --pairs expert/river=1:expert/river=0`
- S-50 / S-100 (the A3 bar again, for the menu): `--stack-bb 50|100 --deals 40000 --pairs
  expert/river=1:advanced,expert/river=1:beginner`
- S-25 guard: `--stack-bb 25 --deals 20000 --pairs expert/river=1:advanced`
- Negative control: the river solver fed a deliberately wrong board (`expert/river=scrambled`), `--stack-bb 50
  --deals 5000 --pairs expert/river=scrambled:expert/river=0`, must come out below 0 (else the instrument cannot see
  the river component at all).

## Bars
1. **River component kept** (default on for EXPERT) only if R-50 AND R-100: 95% CI lower bound > 0.
2. **EXPERT selectable in the menu** only if 1 holds AND S-50 and S-100 pass the A3 bar (vs advanced lower bound > 0,
   vs beginner point >= 0) AND S-25 upper bound > 0.
- Validity: the counter of live river solves > 0 in every arm with river=1; solver failures (timeouts/errors)
  reported per arm and below 1% of river decisions, else the arm is void; chip errors 0; unfinished 0.

## Expectation (a guess)
Rivers are a small share of decisions and the ranges are crude, so a small effect: R-50/R-100 point estimates
around +0 to +5 bb/100 with half-widths of about 5-8, so bar 1 more likely FAILS than passes. If it fails, the next
step is range narrowing, not a bigger N.
