# Exact showdown equity and outs on the table panel: pre-registered acceptance

Written 2026-12-15, before any implementation. Asked for by the project owner: hand ranks and probabilities are
exact maths, so show them exactly.

## What exists
`static/js/hand_analysis.js` shows, on the current board only: my best hand, how many of the opponent's possible hole
hands I beat or tie now, and their hand-class distribution. It does not deal the remaining board.

## What is added (phase 1: the panel only; no bot changes)
1. **Showdown equity vs one unknown opponent hand**, exact, on the flop, turn and river: enumerate every opponent
   hole hand from the unseen cards and every remaining board; report win / tie / lose and equity
   (win + tie/2). Hold'em and Short Deck. Omaha: listed separately below.
2. **Outs** on the flop and turn: the unseen cards that move me from behind to ahead or tied, counted against the
   opponent hands that beat me now, shown as a count plus the next-card probability. Hold'em and Short Deck.
3. Preflop: the exact 169-class value vs one random hand from a table generated once by enumeration (committed with
   the script that made it).
- Runs off the main thread (Web Worker or chunked) if it would block the page for more than 100 ms.

## Bars
- **Correctness, against an independent implementation:** the repo's Python engine (`poker_engine/equity.py`,
  `hand_evaluator.py`), which this change does not touch. On 300 random spots (100 flop, 100 turn, 100 river, fixed
  seed; Hold'em 200, Short Deck 100) the JS win/tie/lose counts equal the Python exact enumeration's counts exactly.
- **Known answers** (each written as a test):
  - River: a fixed hand where the counts can be checked by hand.
  - Turn, heads-up vs a known hand: a flush draw with 9 clean outs vs an overpair = 9/44 to win.
  - Preflop table: AA vs a random hand within 0.1 percentage point of 85.2% (a widely published value); the table has
    169 entries; each entry within 1 pp of the repo's existing `preflop_equity` (Monte Carlo) value.
- **Controls:** a deliberately broken evaluator (one hand-class order swapped) must make the 300-spot comparison fail;
  the test must fail on the code before this change.
- **Speed, measured in headless Chromium on this machine:** flop result shown within 1.5 s, turn within 0.2 s, river
  within 0.05 s; the page stays responsive (no main-thread task over 100 ms while computing).
- Existing tests: full suite passes; the golden master (bots) unchanged, since bots are not touched.

## Omaha
Exact enumeration on an Omaha flop is too large (C(45,4) opponent hands x 990 boards ~ 147 million). Omaha keeps
today's panel; this is reported, not faked.

## Phase 2 (separate pre-registration, not now)
Bots switching from 1,000-sample Monte Carlo to exact heads-up equity changes their play and needs its own benchmark.
