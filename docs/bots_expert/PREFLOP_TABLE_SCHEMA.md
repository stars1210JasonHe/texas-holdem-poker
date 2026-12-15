# Optional preflop tables for EXPERT (schema 1)

EXPERT reads `poker_engine/data/preflop_<game>_<depth>bb.json` when present (`game` in {`hu`, `6max`}, `depth` an
integer number of big blinds, e.g. `preflop_hu_50bb.json`). With no file it plays ADVANCED preflop above the
push/fold depth. Loader and validation: `poker_engine/expert_tables.py`; a file that fails validation is ignored
(the bot says so once on stdout and plays ADVANCED).

The repository ships 6-max tables (25, 50 and 100 bb) in `poker_engine/data/6max/`. They are read only with
`POKER_EXPERT_6MAX=1` (default off; bench option `expert/sixmax=1`); a depth found in `poker_engine/data/` itself
takes precedence. With the setting on and the river solve on, EXPERT also solves 6-max rivers that only two players
reach (docs/bots_expert/EXPECTED_MULTIWAY.md). The solver is two-player only: a river with three or more live
players is never solved.

## File

```
{"schema": 1,
 "game": "hu",                       // must match the file name
 "depth_bb": 50,                     // must match the file name
 "blinds": {"sb": 0.5, "bb": 1.0, "ante": 0},
 "classes": ["AA", "AKs", "AKo", ..., "32o", "22"],   // the 169 classes, same order as pushfold_hu.json
 "nodes": {
   "SB:open":            {"actions": ["fold", "call", "raise_2.5", "allin"], "probs": [[...4 numbers...] x 169]},
   "BB:vs_SB_open_2.5":  {"actions": ["fold", "call", "raise_7.5", "allin"], "probs": [...]},
   "SB:vs_BB_3bet_7.5":  {"actions": ["fold", "call", "raise_17.25", "allin"], "probs": [...]},
   "BB:vs_SB_4bet_17.25":{"actions": ["fold", "call", "allin"], "probs": [...]},
   "BB:vs_SB_open_allin":{"actions": ["fold", "call"], "probs": [...]}
 },
 "meta": {...free: generator, solver commit, settings...}}
```

- `probs[i]` is the strategy of class `classes[i]`: one probability per entry of `actions`, each in [0, 1], summing
  to 1 within 0.001.
- Action labels: `fold`, `check`, `call`, `allin`, `raise_<x>` where x is the total this street ("raise to") in big
  blinds (`raise_2.5` = raise to 2.5 bb). A raise below the engine's minimum is raised to the minimum; a raise that
  needs the whole stack becomes all in; a raise the player may not make (facing an incomplete all-in) becomes a call.

## Node keys

`<hero>:open` - hero is first in: every player before hero folded, nobody limped.
`<hero>:vs_<villain>_open_<size>` - hero has not acted (blinds: only posted), facing exactly one raise to `size` bb
from `villain`; everyone else folded or has not acted; no caller.
`<hero>:vs_<villain>_3bet_<size>` - hero opened from the table, `villain` re-raised to `size` bb, no one else in.
`<hero>:vs_<villain>_4bet_<size>` - hero 3-bet from the table, `villain` re-raised to `size` bb.
`<size>` = `allin` when the villain is all in; otherwise a number in bb (`2.5`, `7.5`, `17.25`).

Positions: `hu` = `SB` (the button) and `BB`; `6max` = `UTG`, `HJ`, `CO`, `BTN`, `SB`, `BB`.

## Mapping a real hand onto the table

- A `hu` table is used only when the hand was dealt to exactly 2 players, a `6max` table only for exactly 6.
- Depth: effective stack = min(hero's stack, the largest live opponent's stack), both including chips already in
  this street, in bb; the file with the nearest depth is used only within a factor 1.5 (a 50 bb table serves
  34-75 bb), else ADVANCED.
- Sizes: the observed raise snaps to the nearest size of the same node kind within a factor 1.5, else ADVANCED.
- No node (a limp, a caller, a squeeze, a folded raiser's money in the pot, 5-bets, any spot after hero's
  non-table action), postflop, other variants: ADVANCED.
- The SB-vs-BB push/fold chart has priority at stacks <= the switch depth.
