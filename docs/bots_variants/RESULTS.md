# Bots in Short Deck and PLO: results against EXPECTED.md

Code: commit 4dd4c62 (thresholds from 1c7a103; EXPECTED.md committed before these runs). Raw outputs in this
folder: `a1_after.txt`, `a1_before.txt`, `c1_inverted.txt`, `instrument_before.txt`, `instrument_after.txt`.

## Instrument (what the bots compute and do), before -> after

Random-deal distributions (`poker_engine/bot_thresholds_derivation.json`): preflop equity vs 1 is compressed in
SD and PLO (p10-p90 NLHE 0.368-0.617, SD 0.399-0.588, PLO 0.422-0.586); postflop equity vs N random hands is
nearly the same in all three variants (flop vs 1: NLHE 0.245-0.799, SD 0.297-0.727, PLO 0.265-0.773). So the
percentile mapping moved the PREFLOP thresholds down by 0.02-0.10 (SD/PLO advanced open/3-bet, intermediate
raise sizes, beginner scale), the beginner's postflop hand-class ladder up one class (PLO: fold one pair to a bet),
and the postflop equity thresholds only by sampling-noise amounts (mostly within +-0.05; PLO multiway flop -0.05
to -0.12).

Six-bot tables, 400 hands, seed 20261214 (same seed and tables before and after; the deals diverge once bot choices differ; the NLHE run is byte-identical before/after):

| | VPIP | WTSD | hand showdown | hands with a bet/raise |
|---|---|---|---|---|
| NLHE | 32.4% | 31.6% | 27.5% | 80.8% |
| SD before -> after | 43.8% -> 43.3% | 41.2% -> 40.7% | 38.2% -> 39.8% | 72.2% -> 76.0% |
| PLO before -> after | 27.8% -> 29.2% | 56.2% -> 52.2% | 48.8% -> 44.2% | 66.2% -> 69.0% |

Per level and street (instrument_*.txt): PLO beginner facing a flop bet folds 92.8% after (50.0% before);
PLO advanced preflop facing a bet folds 67.0% (74.0% before); SD advanced preflop facing folds 72.2% (82.9%).
Showdown anatomy (observed, same runs): in PLO after, 67% of showdowns had NO postflop bet at all (NLHE 55%):
the remaining PLO excess is mostly checked-down hands, not calls. The beginner level never bets postflop in any
variant (0.0-0.8% open-bet rate, NLHE included; its bet threshold is quads+ in NLHE).

## A1 level ordering (duplicate heads-up, 4000 deals = 8000 hands per pair, seed 1), bb/100 [95% CI]

| variant | adv vs int | int vs beg | adv vs beg | ORDER | STRICT |
|---|---|---|---|---|---|
| NLHE | +127.8 [+94.7, +160.9] | +13.8 [+4.8, +22.8] | +22.6 [+14.7, +30.6] | PASS | PASS |
| SD after | +183.2 [+145.3, +221.1] | +26.4 [+16.7, +36.1] | +9.9 [-0.2, +19.9] | **FAIL** (adv:beg CI lower -0.2) | PASS |
| PLO after | +163.3 [+132.3, +194.3] | +15.8 [+6.6, +25.0] | +32.3 [+26.3, +38.3] | PASS | PASS |
| SD before | +166.1 [+132.0, +200.2] | +37.5 [+27.2, +47.7] | +17.1 [+6.2, +28.0] | PASS | PASS |
| PLO before | +147.2 [+118.0, +176.4] | +20.1 [+6.4, +33.8] | +40.8 [+31.6, +50.0] | PASS | PASS |

vs the expectation: SD expected to pass ORDER, it fails by 0.2 bb/100 on the adv:beg lower bound (all three point
estimates are positive and both steps of the chain are significant). PLO passes as expected. NLHE passes (I
expected it might fail; the pilot was too small). The before arm already passed ORDER in SD and PLO: the
threshold change did not create the ordering, and none of the after-minus-before differences is significant
(e.g. SD adv:beg -7.2, unpaired SE ~7.6).

## A2 showdown / VPIP vs the pre-registered criteria

| criterion | before | after | result |
|---|---|---|---|
| PLO VPIP > 27.8% | 27.8% | 29.2% | pass |
| PLO VPIP inside 30-50% | | 29.2% | **fail** |
| PLO WTSD < 56.2% | 56.2% | 52.2% | pass (one 400-hand run per arm, no significance test: weak) |
| PLO WTSD <= 45% | | 52.2% | **fail** |
| PLO hand showdown < 48.8% | 48.8% | 44.2% | pass |
| SD VPIP inside 32-60% | 43.8% | 43.3% | pass |
| SD WTSD <= 41.2% and inside 25-45% | 41.2% | 40.7% | pass (essentially unchanged) |

Matches the written guess for PLO WTSD (not confident it reaches 45%); PLO VPIP rose less than guessed (29.2% vs
32-38%).

## Controls

- C1 inverted advanced thresholds (2000 deals): adv vs int NLHE -1005 [-1105, -906], SD -595 [-692, -497],
  PLO -939 [-1032, -846] -> ORDER fails in every variant: red, as required. (Inverted advanced still beats the
  passive beginner, +119/+120/+123: the adv:beg cell alone would not have caught it.)
- C2 the A2 criteria applied to the before numbers: PLO VPIP 27.8% < 30% and WTSD 56.2% > 45% -> red.
- NLHE unchanged: golden master and NLHE-unchanged tests pass, baseline not re-recorded; the NLHE instrument run
  is byte-identical before/after; with SD and PLO set to null the SD and PLO runs are byte-identical to the
  pre-change runs.

## Not done / open

- SD ORDER fails by a hair; PLO WTSD and VPIP stay outside the stated bands. Observed cause for PLO: checked-down
  showdowns (67% of showdowns, no postflop bet). Hypothesis, not tested: the passive beginner (never bets
  postflop) and absolute-equity call decisions dominate; fixing that means changing betting logic (e.g. beginner
  bet thresholds, equity vs a betting range instead of random hands), not more threshold mapping.
- PLO band has no fetched source (stated reason only).
- The source read for Short Deck (cardquant) says Triton keeps straight > trips and "6+" sites use trips >
  straight, the opposite of this repo's label "Triton: trips > straight". Not changed here; flagging it.
