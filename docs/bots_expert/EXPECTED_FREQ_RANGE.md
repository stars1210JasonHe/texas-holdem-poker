# Opponent ranges from observed preflop frequencies, with an oracle-range ceiling: pre-registration

Written 2026-12-16 ~10:00 UTC, before any code or run for it. The commit and its push time are the record.
Follows `RESULTS_RANGE_FIT.md` (a63d188). Against the INTERMEDIATE field the chart range misses the opponent's
actual hand in 24-26% of solved decisions and ranks the rest low (mean tail mass 0.75, chart). 96% of those
decisions are pots where the intermediate player called the hero's open. Narrowing with ADVANCED's flop/turn rule
makes the fit worse. The verdict was "range mismatch explains bar 2", but the gain link is a correlation, and for
chart it holds only with the depths pooled. This file tests the step that file could not: **does giving the solve a
better opponent range recover the bar-2 loss?** It does so with two interventions:
- **T-freq**: a range the hero could build in real play, from the opponent's observed preflop frequencies;
- **T-oracle**: a diagnostic only. The opponent's range is computed from INTERMEDIATE's own preflop rule, which no
  real player knows. It measures how much a correct preflop range can buy at most. It is never a candidate default.

No default changes in this work, whatever the outcome.

## What changes, and what does not
Same solver, river tree, menu, accuracy target, time cap and 6-max path as `EXPECTED_MULTIWAY.md`. The hero's own
range stays the chart range. Lines other than the one below keep the chart range, for both players. No flop/turn
narrowing in either new arm.

**The line changed: the opponent called exactly one open preflop** (chart node `<Q>:vs_<P>_open_<size>`, the
opponent's action call, no later preflop raise). This is the "caller" role of `RESULTS_RANGE_FIT.md`, 96% of the
solved decisions against field I. Here the opponent's 169 class weights are replaced as follows.

### T-freq: `expert/sixmax=1/river=1/ranges=freq`
1. **Observations.** The hero counts each opponent's preflop actions at chart nodes `vs_<P>_open_<size>`: the
   opponent acts preflop when exactly one voluntary raise has been made, nobody has called it yet, and the raise
   size and seats map to a node of the 6-max chart. The action is recorded as fold, call or raise (a raise or an
   all-in above the current bet). Only actions the hero sees at the table are used: no cards, and no showdown
   information. The counts live in the hero's opponent-model memory, so they follow the bench's warm-up and snapshot
   rule (below). Per observation the hero also stores the chart's combo-weighted call share p_c and raise share p_r
   at that node.
2. **Gate: use the chart unless the observations contradict it.** Over an opponent's n observations,
   z_call = (calls - sum p_c) / sqrt(sum p_c(1 - p_c)), and z_raise likewise. **The frequency range is used if
   n >= 8 AND (|z_call| > 2 OR |z_raise| > 2)**; else the chart range, unchanged. Against a player who plays the
   chart, about 9% of opponents pass the gate by chance.
3. **The range, when gated in.** Pooled shares with a prior of 4 pseudo-observations at the chart's mean shares:
   c = (calls + 4 * mean p_c) / (n + 4), r = (raises + 4 * mean p_r) / (n + 4). The 169 classes are ranked by
   preflop equity against one random hand (`equity.preflop_equity(hole, 1)`). Each class takes the interval of
   cumulative combo share it covers in that order (6 / 4 / 12 combos of 1326 for a pair / suited / offsuit class),
   from 0 at the top. **Class weight = the fraction of its interval inside (r, r + c], with a floor of 0.02 for every
   class** (`POKER_RANGE_FLOOR`, as in the narrowing). The top r is the raising part and gets the floor. Board and
   hero cards are removed as for every range.
   The ranking is a generic one. It is close to INTERMEDIATE's own raise rule (strength = equity against one random
   hand), so it favours T-freq against this field. The oracle arm, not the ranking, carries the ceiling question.
4. The shares are pooled over nodes (seat pairs and sizes): a few dozen observations cannot support a share per
   node. INTERMEDIATE's call rule depends on pot odds and the number of players behind, so it does differ by node.
   This is a known limitation.

### T-oracle: `expert/sixmax=1/river=1/ranges=oracle` (field I only; the bench refuses it elsewhere)
At the node the opponent actually faced, the class weight = INTERMEDIATE's probability of calling with that class
(`bot.py _intermediate_strategy`, NLHE thresholds from `bot_thresholds.json` for its street and number of
opponents), computed from what was public at that decision: pot, amount to call, number of opponents, position. Per
class, with equity = `preflop_equity(hole, num_opponents)` and strength = `preflop_equity(hole, 1)` + position
bonus, clipped to [0, 1]:
- if to_call >= the opponent's chips: P(call) = 0 (an all-in call is outside this line);
- if equity > po + call_margin: P(call) = 0 if strength > big_raise, else (1 - min_raise_prob) if strength > min_raise,
  else 1;
- else if equity > po - loose_call_margin: P(call) = loose_call_prob; else 0.
Floor 0.02 as in T-freq. This copies the bot's code: the implementation includes a test showing that, for a fixed
node, sampled INTERMEDIATE decisions agree with these probabilities (per class within the binomial 99% interval
over 2,000 draws).

## Benchmark
`tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 15 --chunks 40 --workers 6 --deals 20000
--warmup 400 --range-fit`, `POKER_PFSOLVE_THREADS=2`, CPU solver. **Seed 15: new deals** (13 and 14 used before).
**Warm-up 400** hands per chunk instead of 100, so the gate has observations to read. Every world uses it,
including the control. Per opponent, 400 hands should give roughly 20-50 chart-node observations (a guess).
**Sample check before any scored run**: one chunk of warm-up only, field I and field E, at 50 bb. If the median n
per opponent is below 15 in field I, the warm-up becomes 1,000 for every run. That decision rests on n alone and
is written into the results.
Specs: C0 = `expert/sixmax=1/river=0`; T-chart = `expert/sixmax=1/river=1`; T-freq and T-oracle as above;
T-board = `expert/sixmax=1/river=scrambled`; fields E and I as in `EXPECTED_MULTIWAY.md`. `--range-fit` also
records the T-freq and T-oracle ranges at their own world's first solved decision (miss, m, IG as in
`EXPECTED_RANGE_FIT.md`). It adds **floor hit** = the actual combo's weight is at the floor. With a floor, miss is 0
by construction, so floor hit is the analogue of miss. The world records whether the gate let the frequency range in.

| run | order | options | arms |
|---|---|---|---|
| G1 | 1st | `--stack-bb 50 --field E --pairs T-chart+T-freq+T-board:C0` | M-50e, F-50e, C-board |
| G2 | 2nd | `--stack-bb 50 --field I --pairs T-chart+T-freq+T-oracle:C0` | M-50i, F-50i, O-50i |
| G3 | 3rd | `--stack-bb 100 --field E --pairs T-chart+T-freq:C0` | M-100e, F-100e |
| G4 | 4th | `--stack-bb 100 --field I --pairs T-chart+T-freq+T-oracle:C0` | M-100i, F-100i, O-100i |

M / F / O = T-chart / T-freq / T-oracle against C0. **F-M and O-M**: paired (same deals and worlds), x = per-deal
treatment net minus T-chart net, same CI formula. Expected wall time, from `RESULTS_MULTIWAY.md` (R1-R4: 37 / 58 / 40
/ 64 min) scaled by the number of treatments, plus the longer warm-up: G1 ~40, G2 ~85, G3 ~45, G4 ~95 min,
**~4.4 h**. Budget 6 h. A run still going at 6.5 h total is stopped, and its arms are reported as not run.

## Controls (else no verdict is read)
- C-board 95% CI upper < 0 (the bench sees river play); `pairing_mismatches` 0 per run; per arm: chip errors 0,
  unfinished 0, solver failures < 1% of solves, observer errors 0.
- **K-gate (field E)**: the share of T-freq solved decisions whose opponent passed the gate is <= 20% at both depths.
  EXPERT opponents play the chart preflop, so a higher share means the counts or the chart shares are broken. Only
  ~9% is expected by chance.
- **K-oracle (field I)**: floor hit of the oracle range <= 2% at both depths. The oracle range is INTERMEDIATE's call
  rule, so its actual hand should almost never sit at the floor. A higher rate means the oracle or the line mapping
  is broken.
- Unit tests before the runs: the gate fires on < 15% of 1,000 simulated chart-playing opponents and on > 80% of
  simulated INTERMEDIATE opponents, each with n = 30; the oracle sampling test above; the setting-off identity digests
  and the golden master unchanged.

## Bars and decision rule (written before any data)
- **Bar 1 (field E)**: F-50e AND F-100e 95% CI lower > 0.
- **Bar 2 (field I)**: F-50i AND F-100i 95% CI lower > 0.
- **Improvement**: F-M lower > 0 in both I runs.
- **Ceiling**: O-M lower > 0 in both I runs (a correct preflop range improves the solve); O-50i and O-100i against
  bar 2 are reported the same way.

Outcomes:
1. T-freq passes bars 1 and 2: recommend `ranges=freq` for the 6-max river solve to the owner. Defaults unchanged
   here.
2. T-freq fails bar 2, improvement met: "helps, not enough". If T-oracle passes bar 2, the next step is better
   estimation (per-node shares, more data). If T-oracle fails bar 2 too, a correct range is not enough, and the next
   step is the solve's strategy against non-equilibrium players.
3. Improvement not met, Ceiling met: the frequency estimate is the weak part. Next: estimation, not strategy.
4. Improvement not met, Ceiling not met: **a correct preflop range does not recover the loss**. The range-fit gain
   link was not causal, and range work stops. Next: the strategy question.
5. T-freq fails bar 1: not recommended in any field, whatever else holds.
Anything else: "not settled", reported as is. No bar is loosened or re-specified after seeing data.

Reported without a bar: gate-in share per run; n per opponent (median, quartiles); the observed call and raise
shares of field I against the chart's; range-fit m / floor hit / IG for chart, freq and oracle per run; gain per
role; the RESULTS_RANGE_FIT gain link recomputed per world.

## Expectation (a guess, written before any run)
- Gate-in share: E 5-12%; I > 80%. Intermediate call share facing an open about 0.45-0.60, against a chart call
  share of about 0.20-0.35.
- Range fit, field I: chart as in `RESULTS_RANGE_FIT.md` (m ~0.75); freq m 0.55-0.65 with floor hit 5-15%; oracle m
  0.48-0.55 with floor hit <= 1%.
- Gains: F-50e and F-100e close to M (the gate keeps the chart): pass bar 1. F-50i about -3, F-100i about -2, CIs
  covering 0: bar 2 fails. F-M about +5 to +8 at 50 bb, positive but uncertain at 100 bb. O-M about +8 to +12.
  O-50i / O-100i about 0, uncertain.
- So the guess is outcome 2: "helps, not enough". The uncertain parts are 100 bb and whether the oracle passes bar 2.

## What this does not measure
- Opponent ranges for lines other than "called one open" (4% of field-I decisions, chart kept).
- Learning during the scored hands: the snapshot freezes the counts after the warm-up.
- Other fields (ADVANCED, BEGINNER, humans), 25 bb, heads-up hands.
- Whether a different ranking (e.g. equity against several opponents) would fit better.
