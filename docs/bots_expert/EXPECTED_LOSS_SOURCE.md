# Where the EXPERT bot's result against the INTERMEDIATE field comes from: pre-registration

Written 2026-12-16 ~14:00 UTC, before any code or run for it. The commit and its push time are the record.
Follows `RESULTS_FREQ_RANGE.md` (6324256): a correct preflop range for the opponent, even the oracle one, does not
recover the river solve's loss against the INTERMEDIATE field. This file does not change any bot. It measures
**where the money goes**, so that the next fix is aimed at a component that the data point to.

## What the earlier numbers are, and what they are not
Every 6-max number so far (`RESULTS_MULTIWAY.md`, `RESULTS_RANGE_FIT.md`, `RESULTS_FREQ_RANGE.md`) is a
**treatment minus control** difference: per deal, the hero's net in the river-solve world minus the hero's net in
the control world `expert/sixmax=1/river=0`, over the same cards and the same opponent-model memory. "-7.3 bb/100
against field I" means that the river solve does 7.3 bb/100 worse than the control's own river play (ADVANCED's
river rule) against that field. It says nothing about whether the EXPERT bot wins or loses against the field. The
control's absolute result has never been recorded: the bench computes the control hero's net per hand and only
keeps the difference. Heads-up, EXPERT beats INTERMEDIATE by +136 bb/100 (`RESULTS.md`, a different game: two
players, duplicate deals). For 6-max this file measures it for the first time.

So there are two questions, and this file keeps them apart:
- **Q1, absolute.** Does the control EXPERT (river=0) win or lose against five INTERMEDIATE bots, and in which
  positions, lines and streets does its money come and go?
- **Q2, relative.** The river-solve loss (treatment minus control): in which lines, positions and river spots is it
  lost, and by what kind of river decision (more bets, fewer bets, different sizes, different calls and folds)?

Plus a reference for Q1:
- **Q3, the same seat played by INTERMEDIATE.** Control minus a world where the hero seat is an INTERMEDIATE bot
  (same cards, same seats, same opponents). Its expected absolute result is about 0 (five copies of itself), so
  control minus this reference is a lower-variance estimate of the EXPERT's edge, split by position.

## By construction, before any data
- A river-only treatment (`river=1`, `river=scrambled`) plays exactly as the control until the hero's first river
  decision (the pairing check verifies it). So **all of a treatment-minus-control difference is made on the river**,
  in hands where the control hero faced a river decision with two live players. The Q2 decomposition by street is
  therefore trivial; the informative splits are by line, position and the kind of river divergence.
- In a field of EXPERT copies (field E), the control hero is a copy of every opponent, and the hero sits in every
  seat equally often. **Its absolute expectation is exactly 0** by symmetry. This is the known answer for the Q1
  instrument (control K2 below).

## The instrument (new, off by default)
`tests/bench_variant_levels.py --seats 6 --loss-source` records one record per hero hand and world: the hero's net
in chips, and four labels. Nothing in play changes; with the option off the bench behaves exactly as now.
1. **position**: BTN, SB, BB, UTG, HJ, CO (from the button of the hand).
2. **line** (preflop, from the action log; blinds are not actions):
   `walk` (everyone folded to the hero's big blind), `pf_fold` (the hero folded preflop without putting in chips
   voluntarily), `limp_pot` (no raise preflop), `open_won` (the hero made the only raise, everyone folded),
   `open_called_hu` / `open_called_mw` (the hero made the only raise and was called; two / three or more players
   saw the flop), `called_open_hu` / `called_open_mw` (one raise, by someone else; the hero called), `3bet_pot`
   (two or more raises and the hero put chips in voluntarily), `other` (anything else; expected rare).
3. **end** (from the hero's side): `fold_<street>` (the hero folded on that street), `won_<street>` (everyone else
   folded on that street), `showdown` (betting ended on the river with two or more players), `allin_<street>`
   (betting ended before the river with two or more players: an all-in run-out).
4. **last**: the street and source of the hero's last decision: `<street>:<source>`, source one of
   `preflop_table`, `pushfold`, `advanced`, `river_solver` (from which EXPERT counter the decision incremented), the
   bot level for a non-EXPERT hero (`intermediate`), `none` when the hero made no decision (a walk), or
   `unattributed` (an EXPERT decision that incremented none of them: expected 0).
5. For river-only treatments, per hand, the **river divergence**: the hero's river actions in the control and in
   the treatment world, compared in order; the label is the first pair that differs: `C>T` with C and T one of
   check, bet (a bet or a raise, or an all-in above the current bet), call, fold; `sizing` when both bet and the
   amounts differ; `same` when the hero's river actions are identical (a difference can then come only from the
   opponents' later play, through the shared random). Grouped for the verdict:
   - **more aggressive**: `check>bet` (the solve bets where ADVANCED checked: bluffs and thin bets);
   - **less aggressive**: `bet>check`, `bet>call` (ADVANCED bet or raised, the solve did not);
   - **bluff-catch**: `call>fold`, `fold>call` (and `fold>bet`, `call>bet`, `bet>fold` if they occur: listed apart);
   - **sizing**: `sizing`;
   - **same**.

Every hand's net goes to exactly one label per dimension, so **per deal, the labels' sums equal the deal's total
exactly** (integer chips). The bench counts every deal where they do not (must be 0), and every deal where the
records' treatment-minus-control sum differs from the bench's own `x` (must be 0).

A treatment world is not played in hands the control hero ended without a two-live river decision (unless it is a
pairing-check deal); there its record is the control's (identical play, checked on the pairing-check deals).

`--reference SPEC` (new, off by default; 6 seats): one more world whose hero is SPEC, played on every hand (it
differs from the control before the river, so it is not pairing-checked), from the same seed, seat and
opponent-model memory. Its hero inherits the control hero's opponent-model memory and the field's memory of the
control hero, so its expectation is close to 0 but not exactly 0 (reported). Reported: control minus reference.

### Estimators
Unit: the deal (2 hero hands). For any per-deal quantity v (a total, or one label's sum, with 0 for deals without
that label): bb/100 = 50 x mean(v), 95% CI = 50 x (mean +- 1.96 sd / sqrt(deals)). A label's value is its
contribution to the total in bb/100 (contributions add up to the total), not a per-hand rate.
- Q1: v = control hero net per deal (and per label).
- Q2: v = treatment net minus control net per deal (and per label). Position and line are identical in both worlds
  (a clean split). End and last can differ between the worlds; per label, v = (treatment's net in hands where the
  treatment has the label) minus (control's net in hands where the control has it). The divergence label is one
  per hand, shared.
- Q3: v = control net minus reference net per deal; per position (a clean split, the seat is the same); per line,
  end and last in the contribution form above (descriptive only: the two heroes take different lines).
No correction for the number of labels. The verdict reads only the pre-declared quantities below; everything else is
descriptive. A second, separate recomputation of the verdict tables from the raw per-hand records (not the bench's
summary code) goes into the results.

## Runs
`tests/bench_variant_levels.py --variants nlhe --seats 6 --seed 16 --chunks 40 --workers 6 --deals 20000
--warmup 400 --loss-source`, `POKER_PFSOLVE_THREADS=2`, CPU solver, default time cap. **Seed 16: new deals** (13, 14
and 15 used before). One bench at a time.
C0 = `expert/sixmax=1/river=0`, T1 = `expert/sixmax=1/river=1`, TS = `expert/sixmax=1/river=scrambled`, REF =
`intermediate`; field E = `expert/sixmax=1/river=0`, field I = `intermediate`.

| run | order | options | worlds |
|---|---|---|---|
| L3 | 1st | `--stack-bb 50 --field E --pairs T1+TS:C0` | C0, T1, TS |
| L1 | 2nd | `--stack-bb 50 --field I --pairs T1+TS:C0 --reference intermediate` | C0, T1, TS, REF |
| L2 | 3rd | `--stack-bb 100 --field I --pairs T1:C0 --reference intermediate` | C0, T1, REF |

L3 runs first because it carries the known-answer check (K2) and is the shortest.
**Run time estimate** from the per-hand cost of the G1-G4 runs (worker seconds, river solves excluded: 0.070 field E
50 bb, 0.130 field I 50 bb, 0.163 field I 100 bb; solves 160 / 660 / 1,480 worker seconds per treatment): L3 ~15
min, L1 ~48 min, L2 ~53 min, **~2.0 h in all**, under the 3 h budget, so the deal count is not cut. TS is left out of
L2 (it saves ~10 min; one field-I positive control is enough). **Stop rule:** if the total wall time passes 3 h,
the running bench is stopped and the results report the runs that finished.

## Controls
| id | control | required | if it fails |
|---|---|---|---|
| K1 | decomposition sums: deals where the labels' sums differ from the total, any world, any dimension; deals where the records' treatment-minus-control differs from the bench's x | 0 and 0 in every run | the instrument is wrong: no verdict, fix, re-run |
| K2 | known answer: C0 absolute in field E (L3), 95% CI | contains 0 | Q1 numbers are flagged unreliable (a 1-in-20 chance even if correct); Q2 stands |
| K3 | positive control: TS minus C0 (L3, L1) | upper CI < 0; the part in hands whose end is not `showdown`, `won_river` or `fold_river` in either world is exactly 0; at least 90% of the TS loss sits in hands where the TS hero made a `river_solver` decision | the street or source labelling is wrong: no Q2 verdict |
| K4 | pairing mismatches | 0 in every run | as in earlier files: the run is invalid |
| K5 | decision/log alignment: hero hands where the number of recorded hero decisions differs from the hero's entries in the action log; `unattributed` EXPERT decisions | 0 and 0 | the `last` label is unreliable: the `last` split is not read |
| K6 | chip errors, unfinished hands | 0 | the run is invalid |

## Decision rule (written before any data)
**Q1 (absolute, per depth, field I):** C0 bb/100 lower CI > 0 → "EXPERT wins against field I"; upper < 0 → "EXPERT
loses against field I"; else "not resolved". If it wins at both depths, the bar-2 "loss" of the earlier files is a
loss **relative to ADVANCED's river only**, and that is how it will be stated.

**Q2 (relative, T1 minus C0, field I, per depth):** the divergence group with the most negative contribution, if its
upper CI < 0, is the **leading mechanism**; if two or more groups have upper < 0, all are named with their shares of
the total. The same for the line split (the **leading line**). If no group has upper < 0, the mechanism is "not
resolved" at that depth.

**Q3 (C0 minus REF, field I, per depth):** positions with upper CI < 0 are flagged as "EXPERT does worse than an
INTERMEDIATE bot in this seat". With no flag, Q3 says the EXPERT's edge holds in every position measured.

**Which component next** (the plain verdict):
- Q1 wins and Q2 has a leading mechanism → the river solve's play against non-equilibrium opponents, named by
  mechanism: more aggressive → its bets and bluffs into players who call; less aggressive → missed thin value;
  bluff-catch → its calls and folds against their bets; sizing → bet sizing. Preflop chart and ADVANCED flop/turn
  are not implicated by Q2 (they play identically in both worlds).
- Any Q3 position flagged → that position's preflop chart / ADVANCED play is named as a second candidate, with the
  caveat that Q3 cannot separate the components (the two heroes differ in every decision).
- Q1 loses → the absolute splits (line, end, last) of C0 against field I are read for the largest negative
  contributions, compared with the same splits in field E (descriptive; no bar), and the verdict names the
  component whose label carries them, marked as a hypothesis.

## Written guess (before any data)
| quantity | guess |
|---|---|
| C0 absolute, field E 50 bb (K2) | 0, CI about +-8 |
| C0 absolute, field I 50 bb | +30 bb/100 (anything from +10 to +60), CI about +-10 |
| C0 absolute, field I 100 bb | +35 bb/100 (+10 to +70), CI about +-15 |
| REF absolute, field I 50 / 100 bb | about 0 (within +-10) |
| C0 minus REF, field I 50 / 100 bb | about the same as C0 absolute, with a CI about 2/3 as wide |
| Q3 flagged positions | none; the largest edges on BTN and CO, the smallest in the blinds |
| T1 minus C0, field E 50 bb | +3 (CI +-3) |
| T1 minus C0, field I 50 / 100 bb | -7 (CI +-4) / -5 (CI +-7) |
| TS minus C0, field E / I 50 bb | -25 / -30 |
| leading line of T1 minus C0, field I 50 bb | `open_called_hu`, with at least 80% of the loss |
| divergence groups of T1 minus C0, field I 50 bb (share of the loss) | less aggressive ~45% (about -3 bb/100), more aggressive ~35% (about -2.5), bluff-catch ~20% (about -1.5), sizing ~0, same ~0 |
| leading mechanism | not resolved between less and more aggressive at 50 bb (each CI about +-2.5); i.e. two groups each near the edge |
| position split of T1 minus C0 | the loss in the opening seats (UTG to BTN), little in the blinds |
| plain verdict guessed | EXPERT wins against field I in absolute terms; the loss is relative to ADVANCED's river, in pots where an INTERMEDIATE called the hero's open, from the solve playing an equilibrium river against players who call too much; next component: the river solve's strategy against non-equilibrium opponents, not the preflop chart and not ADVANCED's flop/turn |
| wall time | ~2.0 h |

## What this will not measure
- Which preflop or flop/turn component causes any Q3 deficit: the reference hero differs from the EXPERT in every
  decision. Splitting that needs component-swap arms (a later file).
- Opponent fields other than INTERMEDIATE and EXPERT; 25 bb; human opponents.
- Bet sizing outside the river: the flop and turn sizes are ADVANCED's in every world here.
- Causation inside Q2's groups: a group says where the two worlds' river play first differs, not why the solve
  chose differently.
