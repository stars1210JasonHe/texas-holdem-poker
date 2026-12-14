# Bots in Short Deck and PLO: pre-registered acceptance (written before the acceptance runs)

Committed before any acceptance run below. Code under test: commit 1c7a103 (per-variant threshold table) on
branch `wip-bots-variants`. Anything run before this file existed is listed under "Already seen".

## Already seen (not acceptance)

- Instrument, BEFORE the change (`docs/bots_variants/instrument_before.txt`, 400 six-bot hands per variant,
  seed 20261214): VPIP NLHE 32.4% / SD 43.8% / PLO 27.8%; WTSD 31.6% / 41.2% / 56.2%; hand showdown rate
  27.5% / 38.3% / 48.8%.
- Random-deal strength distributions (`poker_engine/bot_thresholds_derivation.json`): preflop equity vs 1 is
  compressed in SD (p10-p90 0.399-0.588) and PLO (0.422-0.586) vs NLHE (0.368-0.617); postflop equity vs N random
  hands is close to NLHE's in both variants (e.g. flop vs 1: NLHE 0.245-0.799, SD 0.297-0.727, PLO 0.265-0.773).
- Variance pilot, seed 999 (NOT the acceptance seed), 150 duplicate deals per pair, new thresholds:
  adv-int NLHE +197 [-8, +403], SD +237 [+52, +422], PLO +232 [+60, +404];
  int-beg NLHE -8 [-77, +60], SD +29 [-12, +70], PLO +30 [+7, +53];
  adv-beg NLHE -12 [-79, +55], SD +44 [+2, +87], PLO +10 [-18, +38] (bb/100, 95% CI).
  SD per deal: adv-int 21-26 bb, int-beg 3-9 bb, adv-beg 3-8 bb. CPU 0.2-0.6 s per deal.

## A1. Level ordering per variant (bot vs bot)

Method: `python tests/bench_variant_levels.py OUT --deals 4000 --chunks 20 --seed 1` (duplicate heads-up, 100 bb
reset each hand; each deal = 2 hands with seats and cards swapped; bb/100 of the first-named level; 95% CI =
mean +- 1.96 SE over deals). Pairs: advanced:intermediate, intermediate:beginner, advanced:beginner. 4000 deals
gives a 95% half-width of about 1.96 * sd / sqrt(4000) / 2 * 100: ~8 bb/100 at sd 5, ~13 at sd 8.6, ~40 at sd 25.

Criteria, per variant:
- **ORDER (the acceptance criterion):** adv:int point estimate >= 0 AND int:beg point estimate >= 0 AND
  adv:beg 95% CI lower bound > 0.
- STRICT (reported, not required): the 95% CI lower bound > 0 for adv:int AND for int:beg.

Expectation: SD and PLO pass ORDER, and I expect STRICT too for SD and PLO. NLHE is reported as a reference: its
bots are unchanged by this work (golden master), and the pilot suggests int:beg and adv:beg are near 0 in heads-up
NLHE, so NLHE may FAIL ORDER; if it does, that is a property of the existing NLHE bots, not of this change.

Before arm (exploratory, no criterion): the same run for SD and PLO with
`POKER_BOT_THRESHOLDS=<{"variants": {"short_deck": null, "plo": null}}>` (the bots as they were before), so the
after-vs-before difference per pair can be reported.

## A2. Showdown rate / VPIP move toward plausible ranges

Method: `python tests/instrument_bot_decisions.py OUT --hands 400 --seed 20261214` (same seed and tables as the
before reading). VPIP = share of dealt player-hands with a voluntary preflop call/bet/raise; WTSD = share of
player-hands that saw the flop and reached showdown; hand showdown rate = share of hands ending in a showdown.

Plausible ranges, with sources or stated reasons:
- NLHE 6-max: winning regulars VPIP ~22-26, recreational players 35-60 (poker-reflex.com/tools/vpip-pfr-range);
  WTSD ~25-27 for balanced players, 30+ for most recreational players (blackrain79.com, "What is a Good WTSD").
  Our bot pool mixes beginner/intermediate/advanced/god and measures VPIP 32.4%, WTSD 31.6% in NLHE: a
  recreational-ish pool, so the bands below are for this pool, not for regulars.
- Short Deck: the ante + button-blind structure gives the first player ~7:1 to limp, open-limping is standard and
  most players enter pots with weak hands; many multiway pots (cardquant.com, "Short Deck Poker Strategy: The
  Fundamentals"). So SD VPIP above the NLHE pool's is expected. Band: VPIP 32-60%, WTSD 25-45%.
- PLO: no source fetched for PLO HUD numbers. Stated reason: preflop equities are measured to be compressed
  (above), so more starting hands are playable than in NLHE, hence VPIP should not be BELOW the NLHE pool's;
  pot-limit betting caps bet sizes, so somewhat more showdowns than NLHE are plausible, but not twice as many.
  Band: VPIP 30-50%, WTSD 25-45%.

Criteria (move toward the band):
- PLO: VPIP after > 27.8% (before) and inside 30-50%; WTSD after < 56.2% (before) and <= 45%; hand showdown rate
  after < 48.8%.
- SD: VPIP inside 32-60%; WTSD after <= 41.2% (before) and inside 25-45%.
Expectation (a guess): PLO VPIP rises to ~32-38% (advanced and intermediate preflop thresholds drop by 0.02-0.10);
PLO WTSD falls but I am NOT confident it reaches 45%: the beginner's postflop fold/call ladder moves up one hand
class, but intermediate/advanced calls are pot-odds decisions with absolute equity and are deliberately not
remapped. SD: VPIP stays ~40-50%, WTSD ~35-41%.

## Controls (each must turn its check red)

- C1 inverted thresholds: `tests/control_profiles.py` writes `inverted.json` (the advanced level's hand-strength
  thresholds replaced by 1 - t, in base and every variant). Rerun A1 pairs advanced:intermediate and
  advanced:beginner with 2000 deals, seed 1. Expected: ORDER fails in every variant (adv:int < 0 or adv:beg CI
  not above 0).
- C2 the A2 check against the before reading: the before numbers themselves must fail the A2 criteria for PLO
  (WTSD 56.2% > 45%, VPIP 27.8% < 30%), showing the criteria can fail.
- NLHE unchanged: `tests/test_golden_master.py` and `tests/test_variant_nlhe_unchanged.py` pass with the
  baseline not re-recorded.
