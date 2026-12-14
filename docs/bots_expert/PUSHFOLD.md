# Heads-up push/fold table (`poker_engine/data/pushfold_hu.json`)

Our own code (MIT), no third-party chart data. Generator: `tools/pushfold.py`; independent checker:
`tools/pushfold_check.py`; tests: `tests/test_pushfold_table.py`.

## The game

SB-vs-BB subgame, blinds 0.5 / 1.0 bb, no ante (the app has no antes; SB:BB = 0.5 at every default blind level).
The SB moves all in or folds; facing the shove the BB calls or folds. Effective stack S in bb.

**Conventions (binding):**

1. `stacks_bb` is the effective stack **including the posted blind**. At 10 bb an SB shove puts in 9.5 bb more and a
   BB call puts in 9 bb more. Payoffs to the SB: fold -0.5; shove, BB folds +1; shove, BB calls S * (2E - 1).
2. `exploitability_bb` is **NashConv in bb per hand**: the SB's best-response gain plus the BB's best-response gain,
   each against the other side's strategy, computed from the strategies exactly as stored (rounded) by the
   pure-Python best response in `tools/pushfold_check.py` (a different code path from the numpy solver).
   Target: <= 0.001 at every stack. Shipped: at most 1.0e-7 at every stack (largest 9.6e-8).

## Schema (schema 1)

```
{"schema": 1, "blinds": {"sb": 0.5, "bb": 1.0, "ante": 0},
 "stacks_bb": [1.0, 1.5, ..., 25.0],             // 49 stacks, step 0.5
 "classes": ["AA", "AKs", "AKo", ..., "32o", "22"],
 "sb_shove": {"10.0": [p_0, ..., p_168], ...},    // P(SB shoves) per class, key "%.1f"
 "bb_call":  {"10.0": [q_0, ..., q_168], ...},    // P(BB calls the shove) per class
 "exploitability_bb": {"10.0": 6.01e-08, ...},
 "meta": {generator, commit, equity, game, solver, exploitability, iterations, sb_value_bb, toy_control,
          non_monotone_threshold, non_monotone, numpy}}
```

Class order: first rank from A down to 2; within it the pair, then for each second rank from high to low the suited
class before the offsuit one: AA, AKs, AKo, AQs, AQo, ..., A2s, A2o, KK, KQs, ..., 33, 32s, 32o, 22. (The plan's
illustration "..., 32o" ends one class early: 22 is the last class in this order.) Probabilities are rounded to 6
decimals.

## Equity matrix (`tools/data/hu_allin_equity_169.json`)

Exact, combo-weighted, with card removal. For each class pair (A, B): every ordered pair of card-disjoint combos
(a in A, b in B) and every 5-card board that misses all four hole cards; `num2` sums 2 per win of a and 1 per tie;
`pairs` = n(A, B), the number of disjoint combo pairs, so E(A, B) = num2 / (2 n C(48,5)) and the deal probability
is p(A, B) = n(A, B) / (1326 * 1225). Boards are enumerated once per suit-isomorphism class (134,459 classes of
2,598,960 boards, each weighted by its size): class-level sums are invariant under suit permutation. Stored as
exact integers. Computed in 588 s on 6 processes.

Checks: the vectorised evaluator agrees with the engine's `poker_engine.equity.eval7` on 399,999 comparisons of
random 7-card hands (0 disagreements; with the wheel deliberately broken the same check reports 635);
num2(A,B) + num2(B,A) = 2 n(A,B) C(48,5) in all 28,561 cells; the fast per-board counting equals a direct
combo-by-combo matrix on 28 boards; the tests add hand-counted n(A, B) values and a Monte Carlo estimate with
`eval7` for six class pairs.

## Solver

CFR+ (regret matching+, alternating updates, linearly weighted average), per stack, until the solver's own NashConv
< 1e-7; 1,000 to 11,000 iterations, under 5 s per stack. The exploitability written to the file is then recomputed
on the rounded strategies by the independent best response.

## Positive control: the [0,1] jam-or-fold toy game

Hands uniform on [0,1], the higher hand wins, the same blinds and stacks. Closed form (derived here):

- For a BB threshold b (call iff y >= b), an SB hand x < b gets b - S(1 - b) from jamming (it wins the blinds when
  the BB folds and always loses when called) against -0.5 from folding. In equilibrium these are equal, so
  **b = (S - 0.5) / (S + 1)**, and every SB hand below b is indifferent.
- The BB at y = b must be indifferent: S(2P - 1) = -1 with P the share of the SB's jam set below b, so
  P = k = (S - 1) / (2S). The jam set is every hand above b (measure 1 - b) plus bluffs below b of measure k m:
  **m = (1 - b) / (1 - k)** (the jam frequency).
- Value to the SB: **V = -0.5 (1 - m) - 0.5 k m + b (1 - b)**.

(At S = 10: b = 0.8636, m = 0.2479, V = -0.3140.) The bluffs' location below b is not unique; b, m and V are.

Result (solver on the 200-bucket discretisation, stacks 2, 5, 10, 20): call threshold and jam frequency within
0.0021 of the closed form, value within 1e-4, allowed 2/200 = 0.01; recorded in `meta.toy_control`. An earlier
wrong derivation of mine (SB threshold above the BB's, no bluffs) gives m = 0.10 at S = 10 and fails this control.

## Non-monotone classes (reported, not smoothed)

A class is listed when its probability RISES by more than 0.01 between neighbouring stacks (as the stack grows,
ranges normally shrink). Shipped table: 16 SB classes (K9o, Q9o, Q5s, Q4s, J8o, J6s, J5s, T8o, T6s, 94s, 86o, 84s,
63s, 54s, 53s, 43s) and 1 BB class (K9s); the stacks are in `meta.non_monotone`. They are the solver's output and
stay as solved.

## How EXPERT uses it

Only in the SB-vs-BB subgame: a heads-up hand, or any hand folded to the SB with no other money in the pot. The SB
shoves or folds when the effective stack is <= the switch depth (`POKER_EXPERT_SWITCH_BB`). The default is 0 (SB push/fold
off): the pre-registered switch arms found push/fold worse at 8, 12, 16 and 20 bb (RESULTS.md). The BB facing the SB's first-action shove calls or folds from `bb_call` up to
25 bb. The stack is looked up at the nearest 0.5 bb (halves round up), clamped to [1, 25]. Mixed probabilities are
drawn with the global `random`. Every other node falls back to ADVANCED.
