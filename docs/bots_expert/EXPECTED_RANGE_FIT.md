# How well the assumed opponent range fits the opponent's actual hand, expert field against intermediate field: pre-registration

Written 2026-12-16 ~00:30 UTC, before any measurement code or run. Follows `RESULTS_MULTIWAY.md` (db2414f). Both
6-max river-solve treatments passed bar 1 (field of EXPERT bots) and failed bar 2 (field of INTERMEDIATE bots). The
chart-range solve lost clearly against the intermediate field: M-50i -9.5 [-13.2, -5.9], M-100i -10.1 [-16.7,
-3.4]. Its pre-registered next step was not a bigger sample but this measurement: at each solved decision, how much
weight the solver's opponent range puts on the opponent's actual hand, field I against field E. This is a
diagnosis. It changes no play and no default, and it designs no fix; the fix design goes to the project owner with
the data.

## What is measured
At the hero's **first solved river decision of a hand** (a 6-max river with two live players on a chart line; the
solve's input ranges), with the opponent's actual hole cards read **by the bench**, read-only. The bot never sees
them and the numbers never feed back into play. Per observation and per range type R (chart = the 6-max chart range
the solve used, narrow = the same range narrowed by the flop and turn actions):
- live combos = combos that touch neither the 5 board cards nor the hero's 2 hole cards; w(c) = R's weight of combo
  c, W = sum over live combos, a = the opponent's actual combo.
- **miss** = 1 if w(a) = 0: the actual hand is outside the range.
- **m (tail mass)** = (sum of w(c) over live c with w(c) > w(a) + half the sum over live c with w(c) = w(a)) / W, in
  [0, 1]. This is the total weight of the range's top part that lies above the actual hand (mid-rank for ties).
  A miss gives m = 1. **If the range is the true distribution of the opponent's hand, mean m = 0.5**, whatever the
  range's shape (the probability integral transform with mid-ranks). Above 0.5 means actual hands sit lower in the
  range than it predicts; 1 means always outside.
- **top-half cover** = share of observations with m <= 0.5 (actual hand inside the top-weighted half of the range,
  mid-rank). No calibrated value is claimed: ties of whole hand classes move it away from 0.5.
- **IG (bits)** = log2(w(a) / W x live count), over non-misses: how much better than a uniform range the range
  predicts the actual hand. Reported without a bar.
- **random-combo control**: the same m for a combo drawn uniformly from the live combos with a private RNG seeded by
  the deal (the global random is never touched).
- **gain of the hand** = the treatment hero's net minus the control hero's net in that hand, in bb (the quantity
  that summed into the bar-2 arms).

Nothing about the opponents' folded cards is used (they are unknown to the solve and not removed from its ranges).

## Runs
`tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 14 --chunks 20 --workers 6 --deals 10000 --pairs
T-chart+T-narrow:C0 --range-fit`. Same specs as `EXPECTED_MULTIWAY.md`; `POKER_PFSOLVE_THREADS=2`, CPU solver.
**Seed 14: held-out deals** (every earlier arm used seed 13). `--range-fit` is new: it records one observation per
treatment world per hand, at that world's first solved decision.

| run | options | fields |
|---|---|---|
| F1 | `--stack-bb 50 --field E` | E50 |
| F2 | `--stack-bb 50 --field I` | I50 |
| F3 | `--stack-bb 100 --field E` | E100 |
| F4 | `--stack-bb 100 --field I` | I100 |

The chart metrics come from the T-chart world and the narrow metrics from the T-narrow world. The T-narrow world also
records the chart metric of the same decision, for a paired chart-vs-narrow comparison (reported without a bar).
Sample expected (from the R1-R4 decision counts): about 1,700 (E50), 2,600 (I50), 1,900 (E100) and 2,600 (I100)
observations per world. Expected wall time about 15 + 29 + 17 + 32 min = **~1.6 h** (up to ~2.3 h if another job
slows the machine). Budget 3 h. A run still going at 2.8 h total is stopped and reported as not run.

CI: a mean m ± 1.96 sd / sqrt(n); a share p ± 1.96 sqrt(p(1-p)/n); differences between fields are unpaired (different
hands): se = sqrt(se1^2 + se2^2).

## Controls (all must hold, else no verdict is read and the instrument is fixed first)
- **K1, instrument**: miss(E, chart) <= 1% at both depths. EXPERT opponents play the chart preflop, so on a chart
  line their actual combo must have chart weight > 0; a higher rate means the card mapping or the line
  reconstruction is broken.
- **K2, ranges fit in E**: mean m(E, chart) and mean m(E, narrow) with their 95% CIs inside [0.40, 0.60] at both
  depths. In the expert field the ranges are supposed to fit: the chart is what the opponent played preflop, and the
  narrowing model is its own flop/turn rule. If E does not fit, the premise of the comparison is false and the
  I-vs-E difference measures something else. **"E clearly better than I" is the test below, not a control**:
  making it a control would assume the answer.
- **K3, the metric discriminates**: in E, at both depths and for both range types, mean m(random combo) - mean
  m(actual) >= 0.10.
- Bench validity per run: pairing_mismatches 0, chip errors 0, unfinished 0, observer errors 0.

## Decision rule, per range type R (written before any data)
Per depth, D_m = mean m(I) - mean m(E) and D_miss = miss(I) - miss(E), with unpaired 95% CIs.
- Mismatch **large** at a depth: (D_m >= 0.05 AND its CI lower > 0) OR (D_miss >= 0.05 AND its CI lower > 0).
- Mismatch **small** at a depth: D_m CI upper < 0.03 AND D_miss CI upper < 0.03.
- **Gain link** (field I, depths pooled, R's own treatment world): the mean gain of hands whose first solved
  decision has m > 0.5 minus the mean gain of hands with m <= 0.5 (unpaired se).

Verdict for R:
- **"Range mismatch explains bar 2"**: mismatch large at both depths AND gain-link 95% CI upper < 0. The loss sits
  in the hands where the range was wrong.
- **"Mismatch present, not shown to drive the loss"**: mismatch large at both depths, gain-link CI not below 0.
- **"Range mismatch does not explain bar 2"**: mismatch small at both depths (the ranges fit intermediates about as
  well as experts). The bar-2 loss then has another cause, e.g. playing an equilibrium strategy against a player who
  is far from equilibrium. That is not measured here.
- Anything else: **"not settled"**.

The verdict that matters is for chart (the clearly losing arm). Narrow is reported the same way; its bar-2 arms were
not distinguishable from 0.
Reported without a bar: IG, top-half cover, chart-vs-narrow paired m within the T-narrow world, miss and m split by
the opponent's preflop role (opener / caller / 3-bettor), and the solved-decision counts.

## Expectation (a guess, written before any run)
- E: miss(chart) about 0 (K1); mean m(chart) 0.45-0.55, mean m(narrow) 0.45-0.55; random-combo m about 0.70-0.80.
- I: miss(chart) 10-25% (intermediates reach chart lines with hands the chart never plays that way, e.g. calling an
  open with a hand the chart always 3-bets); mean m(chart) 0.60-0.70; narrow about the same miss (narrowing cannot
  restore a zero chart weight) and m 0.55-0.65.
- Gain link (I, chart): tail hands about -1.5 bb per hand, head hands about -0.2; difference about -1.3 with se about
  0.4. Low power: a real difference of -0.5 bb would likely not be seen.
- So the guess is "range mismatch explains bar 2" for chart, with the gain link the uncertain part.

## What each outcome leads to
No default changes and no fix in this work. Every outcome goes to the project owner with the data:
- "explains": the fix design starts from the opponent's range (e.g. ranges from observed preflop frequencies, or
  widening the chart range against players who leave the chart), to be pre-registered separately.
- "present, not shown to drive the loss" / "does not explain": the fix design starts elsewhere (the solve's
  strategy against non-equilibrium players), and range work alone is not recommended.
- A failed control: fix the instrument, nothing else.
