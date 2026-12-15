# EXPERT river solve with ranges narrowed by the flop and turn actions: pre-registered acceptance

Written 2026-12-15 ~15:40 UTC, before the narrowing is implemented and before any run with it.
`RESULTS_RIVER.md` (ef3e103) failed bar 1 of `EXPECTED_RIVER.md`: river solve on vs off, expert vs expert, seed 13,
20,000 deals: 50 bb +2.4 [-4.1, +8.9] (fail), 100 bb +16.3 [+5.1, +27.6] (pass). That pre-registration named the next
step if it failed: narrow the ranges by the flop and turn actions before the river solve, not a bigger sample. This
file pre-registers that step. `EXPECTED_RIVER.md`, its addendum and the river treatment (tree, menu, accuracy target,
time cap, sampling of the bot's own action) are unchanged; only the two ranges given to the solver change.

## Treatment: what is narrowed, by what, from which table

The current river solve gives the solver both players' preflop-chart ranges for the preflop line played (169 class
weights, board cards removed). The narrowed version keeps that as the prior and multiplies every two-card combo's
weight by a likelihood for each flop and turn action its owner actually took (from the table's per-hand action log),
under a model of how the player chose that action.

**The model is ADVANCED's flop/turn rule** (`poker_engine/bot.py`, `_advanced_strategy`), which is exactly how EXPERT
plays the flop and turn (EXPERT only differs from ADVANCED preflop and, with the solver, on the river). Its
**source table is `poker_engine/bot_thresholds.json`, `base.advanced`** (as loaded by `poker_engine.bot_thresholds`
for nlhe, heads-up, the street of the action): `value` 0.60, `value_loose` 0.55, `loose_table_tightness` 0.40,
`big_value` 0.80, `semibluff_min` 0.30, `semibluff_prob` 0.15, `semibluff_prob_late` 0.30, `raise_equity` 0.75,
`margin_base` 0.03, `margin_depth` 0.05, `bluffraise_max` 0.15, `bluffraise_aggression` 0.6, `bluffraise_prob` 0.05,
`mc_iterations` 1500.

For each combo c and each street board B (the flop, then flop+turn), e(c) = c's equity against one random hand on B
(what ADVANCED estimates by Monte Carlo): **exact** on the turn (all river cards x all opponent hands); on the flop
from 98 runouts (every turn card, two river cards each drawn with a private RNG seeded from the flop; per runout,
every opponent hand), with its standard error. The global `random` is not touched.

ADVANCED compares a noisy estimate with the thresholds, so the step is smoothed: S(x) = P(estimate * f >= x) =
Phi((e*f - x) / (f * sigma)), sigma^2 = e(1-e)/1500 + (standard error of e)^2, f = 1 when no bet is faced, else
ADVANCED's read of the bettor, f = clip(0.85 - 0.3(tightness - 0.5) + 0.2(aggression - 0.5), 0.6, 1.0).

Per action of a player P on the flop or turn (heads-up: the dealer is `late`, the big blind `early`; pot, amount to
call, P's stack and SPR are rebuilt from the action log, blinds and starting stacks):
- **No bet faced, P checks**: weight x (1 - P(bet)); **P bets** (any size, including all in): weight x P(bet), where
  P(bet) = S(v) + q_semi * (S(0.30) - S(v)), v = 0.55 if P reads the other player's tightness below 0.40 else 0.60,
  q_semi = 0.30 for the dealer, 0.15 for the big blind. So a check removes most hands at or above v (a set on a dry
  flop, e ~ 0.9, keeps 2%: see the floor), and keeps semi-bluff-zone hands at 0.85 / 0.70.
- **Facing a bet, P calls**: weight x max(0, S(po + m) - S(0.75)), po = to_call / (pot + to_call), m = 0.03 +
  0.05 * min(SPR, 10) / 10: hands below the calling threshold and hands strong enough to raise lose weight.
- **Facing a bet, P raises** (any size, including all in): weight x (S(0.75) + q_bluff * (1 - S(min(0.15, po + m))));
  q_bluff = 0.05 only on the turn, for the dealer, when P reads the other player's aggression above 0.6, else 0.
- **Facing a bet of P's whole stack or more, P calls**: weight x S(po).
- **Floor**: every factor is at least 0.02 (setting `POKER_RANGE_FLOOR`, default 0.02), because the model can be wrong
  (the other player may not play ADVANCED on the flop/turn, reads differ, bet sizes are ignored). "Removed" below
  therefore means down-weighted to 2% per contradicting action.
- **Not covered** (that action does not narrow, counted in `river_narrow_skip`): a fold, an action whose type cannot
  be classified, an action when the log cannot be rebuilt into pot/stack/to-call. Bet and raise **sizes are not used**.
- P's reads of the other player (tightness, aggression) are ADVANCED's `_opponent_profile` statistics: for the
  opponent's range, the hero's statistics as the opponent counts them (the hero keeps the same counts on itself,
  which needs the table to report a bot's own actions to it, a counting-only change); for the hero's own range, the
  hero's counts of the opponent. Both read at the river decision, not at the time of the flop/turn action.
- After narrowing, each range is rescaled so its largest combo weight is 1 (the solver output is invariant to a
  range's scale) and sent per combo. **Empty-range fallback**: if a player's narrowed live weight (combos not
  touching the board) is below 1e-9, that player gets the chart range back, counted in `river_narrow_empty`.

Bench options: `expert/river=1/ranges=narrow` (this treatment), `ranges=chart` (the current river solve, the default),
`ranges=scrambled` (negative control below: the narrowing computed on a wrong flop and turn, 4 cards drawn with a
private RNG from the cards not on the real board). App setting `POKER_EXPERT_RIVER_RANGES` = chart | narrow (default
chart until the bars below say otherwise).

## Arms (`tests/bench_variant_levels.py`, `--variants nlhe --seed 13 --chunks 40 --workers 6`, `POKER_PFSOLVE_THREADS=2`)
Same seed policy and deal counts as `RESULTS_RIVER.md` (the chunk seeds depend on the side strings, so the deals
differ from those runs).
- **N-50**: `--stack-bb 50 --deals 20000 --pairs expert/river=1/ranges=narrow:expert/river=1` (narrowed vs current)
- **N-100**: the same at `--stack-bb 100`
- **O-50**: `--stack-bb 50 --deals 20000 --pairs expert/river=1/ranges=narrow:expert/river=0` (narrowed vs river off)
- **O-100**: the same at `--stack-bb 100`
- **C-board** (negative control, as in EXPECTED_RIVER): `--stack-bb 50 --deals 5000 --pairs
  expert/river=scrambled/ranges=narrow:expert/river=0` (the solve fed a wrong river board)
- **C-range** (negative control for the narrowing itself): `--stack-bb 50 --deals 20000 --pairs
  expert/river=1/ranges=scrambled:expert/river=1` (ranges narrowed on a wrong flop/turn vs the chart ranges)

CI for every arm: mean +- 1.96 x 50 x sd / sqrt(deals), sd = the printed standard deviation per deal in bb; recomputed
by hand from the printed sd and deal count in the results.

## Bars (same form as EXPECTED_RIVER bar 1)
1. **Narrowing kept as the river treatment** (`ranges=narrow` becomes the default whenever the river solve is on)
   only if N-50 AND N-100: 95% CI lower bound > 0.
2. **River solve on by default for EXPERT, with narrowed ranges**, only if O-50 AND O-100: 95% CI lower bound > 0.
   (EXPERT's place in the menu needs EXPECTED_RIVER bar 2's S-arms; they are not run here, so the menu is not
   changed by any outcome.)
- **Controls**: C-board must have its upper bound < 0, else no arm can be read (the benchmark does not see river
  play). C-range with upper bound < 0 means the benchmark can tell a wrong narrowing from the chart ranges at
  20,000 deals; if C-range is not below 0, a FAIL of bar 1 is read as "not distinguishable at this N", while a PASS
  of bar 1 still stands.
- **Validity, per arm**: `river_solver` > 0 in every arm with the solve on, and `river_narrowed` > 0 in every arm
  with `ranges=narrow|scrambled`; solver failures (`river_solver_fail`) below 1% of decisions that reached the
  solver; chip errors 0; unfinished 0; else the arm is void. Reported without a bar: `river_narrow_empty` (flagged
  in the first line if above 1% of narrowed decisions), `river_narrow_skip`, `river_no_line` share (flagged if above
  50%, as in the addendum), `river_unmapped`, `river_capped`, and time per river decision: narrowing seconds and
  solve seconds, median / p95 / max (a median narrowing time above 1 s is noted as a problem for live play, not a
  bar).
- No bar is loosened or re-specified after seeing data; if one proves mis-specified, the results say so and keep
  the verdict as written.

## What each outcome leads to
- Bar 2 passes: river solve on by default for EXPERT with `ranges=narrow` (`POKER_EXPERT_RIVER` default on,
  `POKER_EXPERT_RIVER_RANGES` default narrow). Caveat to state: this is the second treatment tested against the
  same form of bar on the same seed policy.
- Bar 1 passes, bar 2 fails: `ranges=narrow` becomes the river treatment; the river solve stays off by default.
- Both fail: nothing changes by default; `ranges=narrow` stays an option. The next step is not a bigger sample:
  first check how far the opponent's real flop/turn choices match the model (likelihood of the actions actually
  taken, instrumented, against a held-out set of hands), then use bet sizes in the likelihood; a turn+river solve
  only after that.
- Bar 1 fails, bar 2 passes: same as "bar 2 passes" (bar 2 is the default-on rule), with the note that narrowing was
  not shown to beat the chart ranges directly.

## Expectation (a guess)
In expert vs expert the model is close to exact (the opponent plays this rule up to Monte Carlo noise and reads), so
the narrowing should help, most where flop/turn lines are long (100 bb). Guess: N-50 +2 to +8 bb/100, N-100 +5 to
+15, half-widths 6-11; O-50 +4 to +10, O-100 +15 to +30. Bar 1 more likely fails at 50 bb than passes; bar 2 about
even. C-range clearly below 0 (a wrong narrowing gives the solver wrong ranges), C-board as before (~ -50).
