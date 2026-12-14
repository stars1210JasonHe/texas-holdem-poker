# PLO building blocks: how to wire them in

Two standalone modules; nothing in the engine calls them yet. Written on branch `wip-plo` (base ffdf949) without touching
`table.py`, `app.py`, templates, `hand_evaluator.py` or `equity.py`.

- `poker_engine/omaha.py`: Omaha hand evaluation (2 hole + 3 board) and PLO bot equity
- `poker_engine/pot_limit.py`: pot-limit bet/raise bounds
- tests: `tests/test_omaha.py`, `tests/test_pot_limit.py` (plain pytest, collected by `python -m pytest tests`)

## 1. Settlement: `omaha.py`

```python
evaluate_omaha(hole_cards: list[Card], community_cards: list[Card]) -> tuple[HandRank, list[int]]
compare_omaha(hole1, hole2, community_cards) -> int        # 1 / 0 / -1
best_omaha_hand(hole, board) -> ((HandRank, kickers), five_cards)   # five_cards = 2 hole + 3 board used
describe_omaha(hole, board) -> str                          # existing wording, e.g. '三条9'
```

`evaluate_omaha` returns the same shape as `HandEvaluator.evaluate_hand`, so the rest of the showdown code
(`HandEvaluator.compare_hands`, `HandEvaluator.hand_to_string`) works unchanged. It runs `HandEvaluator._evaluate_cards`
on each of the 60 combinations and keeps the max. Needs exactly 4 hole cards and 3–5 board cards and raises
`ValueError` otherwise. A 2-card NLHE hand passed by mistake therefore raises instead of being scored.

**The dangerous site is `table.py` L1042 and L1051** (`HandEvaluator.evaluate_hand(p.hole_cards, self.community_cards)`).
With 4 hole cards that call does not fail. It picks the best 5 of all 9 cards (hold'em rules) and pays the wrong
winner. In the 10k-deal differential, hold'em rules gave a different winner on 1416 of 10000 deals. Switch both
to `variant.evaluate(...)` → `evaluate_omaha` for PLO.

## 2. Bot equity: `omaha.py`

```python
plo_equity_vs_random(hole, board, num_opponents, iterations=1000, rng=None, dead_cards=())
    -> {'equity', 'win', 'tie', 'lose', 'stderr', 'samples'}    # equity_vs_random's keys + stderr, samples
plo_equity_vs_known(hole, opponent_holes, board, max_boards=2000, rng=None, dead_cards=()) -> float
plo_preflop_equity(hole, num_opponents, iterations=6000) -> float   # cached per suit-isomorphic hand
omaha_value(hole, board) -> int     # fast comparable value, higher wins; same order as evaluate_omaha
value_to_hand(int) -> (HandRank, kickers)
```

Board may have 0, 3, 4 or 5 cards. These mirror `equity.equity_vs_random`, `equity_vs_known` and `preflop_equity`, so
the bot change is a dispatch on the variant:

| bot.py site | NLHE call | PLO call |
|---|---|---|
| L351–353 `_evaluate_preflop_hand` | `preflop_equity(hole, 1)` | `plo_preflop_equity(hole, 1)`. The 0.30/0.55 scaling is NLHE-calibrated. PLO preflop equities are flatter (AAKK ds vs 1 ≈ 0.70), so re-derive it. |
| L357–359 `_preflop_win_rate` | `preflop_equity` | `plo_preflop_equity` |
| L363–365 `_improved_monte_carlo` | `equity_vs_random` | `plo_equity_vs_random(...)['equity']` |
| L450–456 god bot | `equity_vs_known`, filter `len(p.hole_cards) == 2` | `plo_equity_vs_known`, filter on `variant.hole_cards` |
| **L146** basic bot | `HandEvaluator.evaluate_hand(hole, board)` | `evaluate_omaha`. NOT caught by the grep pattern. Unguarded: hold'em rules on 9 cards. |
| **L217, L277–280** | `preflop_equity(...)`, `equity_vs_random(..., 1500)` called directly | the PLO calls. NOT caught by the grep pattern: no length guard. `preflop_equity` silently uses only `hole[0], hole[1]`, and `equity_vs_random` would run `eval7` on 9 cards. Both give a number, and both are wrong. |
| table.py L754 analysis panel | `equity_vs_random` | `plo_equity_vs_random` |

`table.py` L15 imports `equity_vs_random` for the analysis panel, so that one switches too.

### Speed (measured 2026-12-14, this machine, pure Python, AAKK ds)

Evaluator throughput, 2000 random 4+5 deals:

| path | hands/s |
|---|---|
| settlement (`HandEvaluator._evaluate_cards` × 60) | ~2 400 |
| `equity.eval7` × 60 (considered as the 5-card scorer) | ~3 600 (1.5×, not worth it) |
| lookup table × 60 (`omaha_value`, used by all equity functions) | ~115 000 |

`plo_equity_vs_random`, ms per call:

| board | opponents | 500 it | 1000 it |
|---|---|---|---|
| preflop | 1 / 3 / 5 | 9 / 16 / 35 | 17 / 39 / 54 |
| flop | 1 / 3 / 5 | 8 / 22 / 22 | 16 / 30 / 61 |
| turn | 1 / 3 / 5 | 16 / 15 / 21 | 29 / 30 / 43 |
| river | 1 / 3 / 5 | 7 / 19 / 22 | 13 / 52 / 48 |

The worst case is 61 ms per decision at 1000 iterations, inside the ~300 ms budget. NLHE bots use 1000–1500, so PLO
needs no reduction. `plo_preflop_equity` takes ~150 ms the first time per suit class at 6000 iterations, then ~0.1 ms
(lru_cache, 8192 entries). Standard error at 1000 iterations is ~0.015, also returned as `stderr`.

## 3. Pot limit: `pot_limit.py`

```python
pot_limit_max_raise_to(pot_total, current_bet, player_bet=0) -> int
    # = current_bet + pot_total + (current_bet - player_bet)
max_raise_to(pot_before_street, bets_in_front: list[int], player_bet=0) -> int   # the plan's form, same rule
max_bet(pot) -> int                                                              # empty street: the pot
min_raise_to(current_bet, last_raise_size, min_bet) -> int                       # = Table.min_raise_to rule
pot_limit_bounds(pot_total, current_bet, player_bet, player_stack, last_raise_size, min_bet)
    -> {'min_to', 'max_to', 'all_in_to', 'to_call'}
clamp_raise_to(amount, bounds) -> int
```

What the table passes, all already on the table:
`pot_total = self.pot` (it already contains this street's bets, `_commit_chips` adds them),
`current_bet = self.current_bet`, `player_bet = player.current_bet`, `player_stack = player.chips`,
`last_raise_size = self.last_raise_size`, `min_bet = self.min_bet()`.

Where it goes in `Table._execute_action` (L316–404) under PLO:
- BET / RAISE: compute `b = pot_limit_bounds(...)`. With `strict=True` (human), reject `amount > b['max_to']`
  ("最大下注 $max"). With `strict=False` (bot), `amount = clamp_raise_to(amount, b)`. Today the non-strict path only
  clamps upward.
- **ALL_IN (L362–365) commits the whole stack unchecked.** Under pot limit an all-in larger than `b['max_to']` is
  illegal. Humans: reject, or convert to a raise to `max_to`. Bots: convert. This matters because `bot._raise` and
  `bot._bet` (bot.py L87–105) return `ALL_IN` whenever the target reaches the stack, and the strategies size raises as
  `pot + call_amount` (L326/330) or `(pot + call) * 0.75`, so deep-stacked PLO bots would shove over the limit.
- `get_game_state` / the bot state (L430, L857): add `'max_raise_to': b['max_to']` next to `min_raise_to`, so
  bots and the UI can see the cap. The UI raise slider needs it as its max.
- Who may raise at all (already acted and only facing an incomplete all-in raise) stays the existing NLHE logic
  (L381). The pot-limit functions give amounts only.
- A player whose stack is below the call gets `min_to = max_to = all_in_to < current_bet` from `pot_limit_bounds`.
  That is a call for less, which the table's CALL path already handles.

Checked against PokerKit's `PotLimitOmahaHoldem` (0.7.8) on random hands with random stacks: 4649 decisions, 0
(min, max) mismatches.

## 4. Hard-coded 2-hole-card sites (to become `variant.hole_cards`)

Plan's pinned pattern, run on this branch (base ffdf949). A control line `if len(p.hole_cards) == 2:` matches it (1 hit).

`len\([^)]*hole[^)]*\)\s*[!=]=\s*2|deal_cards\(2\)` over `*.py` outside `tests/`: **14 hits**
- app.py 280, 298, 1335, 1426, 1594. These are +3 from the plan's 6a45ad6 numbers 277/295/1332/1423/1591, same sites.
- bot.py 351, 357, 363, 450
- table.py 124 (`_participants`: with 4 cards it returns nobody, so action order breaks silently), 171
  (`deal_cards(2)`), 563, 748, 1041

Not matched by that pattern but must change:
- equity.py L155 `len(h) == 2` (opponent holes in `equity_vs_known`). For PLO the god bot calls `plo_equity_vs_known`
  instead, so L155 only needs `variant.hole_cards` if `equity_vs_known` stays shared.
- templates/table.html L356 `myHoleCards.length === 2` and L1550 `cards.length === 2`, plus any 2-card layout CSS.
- bot.py L146, L217, L277–280 (above). These have no length check at all, so no pattern can find them.
- table.py L1042/L1051 settlement (section 1).

## 5. What is not here

- No `Variant` object. Integration and the action-order test on a real PLO table come with the Variant work.
- The bot strategy thresholds (preflop scaling, equity cut-offs) are NLHE-tuned. The Gate 2 bot-sanity run (bets/raises
  ≥ half the NLHE rate) is what shows whether they need PLO values.
- Equity for 5-card PLO or Omaha hi-lo is not covered. `HOLE_CARD_COUNT = 4` is enforced on purpose.
