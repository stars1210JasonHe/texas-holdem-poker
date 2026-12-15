# Exact showdown equity and outs on the table panel: results

Pre-registered in `EXPECTED_EQUITY.md` (f8294ce), before any implementation. Implementation: fb3a25e (panel) and
1fd4062 (tests). Bots are not touched; nothing under `poker_engine/` changed.

## Verdict
Correctness: all bars met. One pre-registered bar failed as written (preflop vs the Monte Carlo reference), and the
speed bar holds on a quiet machine but not on a saturated one. Shipped, with both stated here.

| Bar | Result |
|---|---|
| JS = Python exact enumeration, 300 spots (100 flop / turn / river; 200 Hold'em, 100 Short Deck) | **met**: 0 mismatches over 81,465,064 (opponent hand, board) rows; outs counts equal on all 200 flop/turn spots |
| River spots vs the settlement evaluator (a second engine evaluator) | met, 100/100 |
| River hand counted by hand (Td2h on 5c6d7h8s9c) | met: 861 / 117 / 12 of 990 |
| Turn flush draw, 9 clean outs vs an overpair (5h4h vs QsQd on Th8h2cJd) | met: 9 / 0 / 35 of 44 |
| Preflop table: 169 entries, AA vs random 85.2% +- 0.1 | met: 85.204% |
| Preflop table: each entry within 1 pp of `preflop_equity` | **FAILED: 20 of 169** (max 1.86 pp, T8s) |
| Broken evaluator makes the 300-spot test fail | met: 94/300 spots (Hold'em, trips/straight swapped), 20/300 (Short Deck, flush/full house swapped) |
| New tests fail on the code before this change | met: 10 failed, 3 passed (the 3 cannot see the JS) |
| Speed, quiet machine (flop <= 1.5 s, turn <= 0.2 s, river <= 0.05 s, no main-thread task > 100 ms) | met: worst flop 276 ms, turn 18.6 ms, river 17.3 ms; no long task |
| Speed, machine at 100% CPU from other work | **not met** in 2 of 4 runs: cold first flop up to 2.74 s, turn up to 258 ms |
| Omaha | panel unchanged, with a note that exact showdown equity is not computed |
| Full suite | 438 passed, 1 failed (the preflop bar above), 12 skipped; golden master unchanged |

## The failed preflop bar
The bar compared an exact table with `preflop_equity`, which is a 6000-sample Monte Carlo. Its standard error is about
0.65 pp, so 1 pp is about 1.5 sigma and about 20 of 169 entries are expected to miss from the reference's noise alone.
Measured: z-scores of the differences have mean -0.08 and SD 1.00, none beyond 3 sigma; 20 misses against 17.9
predicted by noise. The bar was badly chosen when it was written; it is kept in the suite as a strict expected failure
rather than loosened.

What the table was checked against instead:
- the repo's existing exact 169x169 all-in matrix (`tools/data/hu_allin_equity_169.json`, a separate numpy
  evaluator): equal on every class;
- published preflop values vs a random hand (AA 85.20, KK 82.40, QQ 79.93, JJ 77.47, AKs 67.04, AKo 65.32,
  22 50.33, 72o 34.58, 32o 32.30): equal to 0.01 pp on all 9. These reference values were recalled, not looked up.

## Choices the pre-registration did not fix
- Outs against an unknown hand: averaged over the opponent hands that beat me now, so the count can be fractional
  (one decimal); the next-card percentage is exact. Against one known hand it is the usual count.
- The preflop table is Hold'em only; Short Deck shows no preflop number.
- A browser without Web Workers computes on the main thread and will block.
- The panel's existing current-board analysis now uses the new evaluator for Hold'em and Short Deck (river took
  38-52 ms before); its reference test still passes with all five planted bugs detected.
