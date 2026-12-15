# EXPERT with GTOpen heads-up preflop tables: pre-registered rerun (written before any run with a table)

Written 2026-12-15 ~02:10 WEST, before any benchmark run with a preflop table present. Arms A and B of `EXPECTED.md`
measured EXPERT without a table (EXPERT = ADVANCED at 50 / 100 bb); `EXPECTED.md` said they must be rerun once a table
exists. This file is that rerun. Bars, N and the negative control are unchanged from `EXPECTED.md`; nothing below was
chosen after seeing a with-table result.

## Treatment

Add to `poker_engine/data/`: `preflop_hu_25bb.json`, `preflop_hu_50bb.json`, `preflop_hu_100bb.json` generated
outside this repo with GTOpen (commit 3785ce5a, Apache-2.0; GTOpen version and settings are recorded in each file's `meta`;
differences from our tree: no limp node, 5-bet = all-in only, heads-up lines only). Code otherwise as at the commit that adds
them (default switch depth 0, from arm C).

Checks already run on these files (not acceptance):
- pre-registered sanity S1/S4/S5/S6 with negative controls: all pass (the generation folder's `sanity.py --selftest`).
- the consumer's own `validate_preflop` accepts all three; a corrupted control copy is rejected.
- GTOpen's 10 bb push/fold run scored by our independent best response (`tools/pushfold_check.py`): NashConv
  5.7e-5 bb per hand, game value -0.04537 vs ours -0.04537. Controls: our 10.0 row 6.0e-8; our 12.0 row at S = 10:
  0.023; GTOpen rows shuffled: 1.16.

## A2. Required arm, rerun: 50 bb reset

`--stack-bb 50 --seed 1 --deals 400 --pairs expert:advanced,expert:beginner,expert/permuted=7:advanced`

- **PASS** = expert:advanced 95% CI lower bound > 0 AND expert:beginner point estimate >= 0 (same bar as A).
- Negative control: `expert/permuted=7` must FAIL the bar. With a table consulted it is now expected to be
  discriminating; reported as expert:advanced minus permuted:advanced with an unpaired SE.
- Counters must show `preflop_table` > 0 for EXPERT; if they show 0, the run is void (the table was not loaded).
- **Expectation (a guess):** small positive point estimate, CI lower bound below 0 at N = 400 (half-width about
  16-21 bb/100), so FAIL is the more likely outcome. I have no measurement of how far ADVANCED's preflop is from
  equilibrium. If FAIL: EXPERT stays unselectable, as now.

## B2. Reported, no bar

- `--stack-bb 50 --seed 3 --deals 4000 --pairs expert:advanced,expert/permuted=7:advanced` (a fresh seed, for a
  tighter estimate; reported only, it cannot turn A2 into a PASS).
- `--stack-bb 100 --seed 1 --deals 4000 --pairs expert:advanced,expert:beginner`

## Decision rule

EXPERT becomes selectable in the UI only if A2 passes. Otherwise the UI commits stay out of what is pushed.
