# EXPERT bot level: acceptance results

Pre-registration: `EXPECTED.md` (commit 7718275 before any acceptance run; pilot sd and N added in 2af9482, still
before any seed-1 run). Code under test: 2af9482. Raw output of every run: `pilot_50bb.*`, `a_50bb.*`, `b_100bb.*`,
`c_switch_*bb.*`, `d_10bb.*` in this directory (commit e9d21e4).

**Verdict: the required arm FAILS. Per BOTS_PLAN P4 ("If PASS fails: we do not ship EXPERT as a selectable level"),
EXPERT should not be offered in the UI on this evidence.** The switch rule also fired: SB push/fold was worse at every
depth tested, so the shipped default switch depth is now 0 (SB push/fold off; the BB call chart stays).

## Instrument

`tests/bench_variant_levels.py`, duplicate heads-up NLHE: each deal is played twice with seats and hole cards
swapped on the same deck order; both stacks reset to `--stack-bb` every hand; bb/100 of the first-named side;
95% CI = mean +- 1.96 SE over deals; 20 chunks, 5 workers, seed 1 (pilot: seed 2). The chunk seeds depend on the
pair string, so two pairs in one run play different deals (all between-pair comparisons are unpaired).
`expert decisions` counts EXPERT's decision sources (push/fold SB, push/fold BB, preflop table, ADVANCED). Every run:
0 unfinished hands, 0 chip-conservation errors.

## A. Required arm, 50 bb reset, N = 400 deals (from the pilot: sd 4.28 -> N = 400)

| pair | bb/100 | 95% CI | sd/deal | EXPERT decisions (pf SB / pf BB / table / ADVANCED) |
|---|---|---|---|---|
| expert : advanced | -8.5 | [-24.1, +7.1] | 3.19 | 0 / 0 / 0 / 2136 |
| expert : beginner | +25.5 | [+5.5, +45.5] | 4.08 | 0 / 0 / 0 / 1827 |
| expert/permuted=7 : advanced (negative control) | +3.7 | [-18.8, +26.2] | 4.59 | 0 / 0 / 0 / 2023 |

- PASS needs expert:advanced CI lower bound > 0: **-24.1, FAIL.** (expert:beginner >= 0: holds, +25.5.)
- Negative control: lower bound -18.8, fails the bar as required. **It is not discriminating at this depth**, as
  predicted: the counters show neither EXPERT nor the permuted one consulted any table (no preflop table exists; 50 bb
  is above the switch; ADVANCED never shoved first at this depth). All three pairs are ADVANCED playing as ADVANCED;
  the -8.5 vs +3.7 spread between pair 1 and pair 3 is between-sample noise of two ADVANCED-vs-ADVANCED estimates
  (difference 12.2, unpaired SE 14.0).
- This was the expected outcome (EXPECTED.md, written before running). Nothing was tuned.

## B. 100 bb reset, 4000 deals (reported, no bar)

| pair | bb/100 | 95% CI | sd/deal | EXPERT decisions |
|---|---|---|---|---|
| expert : advanced | -6.3 | [-17.5, +4.9] | 7.2 | 0 / 0 / 0 / 21584 |
| expert : beginner | +31.0 | [+24.2, +37.7] | 4.3 | 0 / 0 / 0 / 17138 |
| expert : intermediate | +136.1 | [+104.5, +167.7] | 20.4 | 0 / 0 / 0 / 28659 |

EXPERT = ADVANCED here too (counters). For comparison, docs/bots_variants/RESULTS.md has ADVANCED at 100 bb:
+22.6 [+14.7, +30.6] vs beginner and +127.8 vs intermediate; both CIs overlap these.

## C. Switch point: SB push/fold (switch=99) vs SB ADVANCED (switch=0), 4000 deals each

| depth | bb/100 (push/fold side) | 95% CI | sd/deal | pf SB (a) / pf BB (b) | not worse? |
|---|---|---|---|---|---|
| 8 bb | -6.7 | [-12.8, -0.7] | 3.88 | 4000 / 2502 | no |
| 12 bb | -2.5 | [-10.9, +5.8] | 5.38 | 4000 / 2140 | no |
| 16 bb | -7.4 | [-17.4, +2.6] | 6.45 | 4000 / 1775 | no |
| 20 bb | -12.2 | [-23.5, -0.8] | 7.30 | 4000 / 1614 | no |

Rule (EXPECTED.md): default = largest depth with point estimate >= 0; if none, SB push/fold off by default (switch 0)
and the BB call chart stays. **None is not worse, so the default switch depth is now 0** (`DEFAULT_SWITCH_BB` in
`poker_engine/expert_tables.py`; still configurable with `POKER_EXPERT_SWITCH_BB` or `Bot.expert_switch_bb`). At
12 bb the CI includes 0; the rule is on the point estimate, as written. My pre-run guess ("not worse at 8 and 12")
was wrong.

Side b (switch=0) used the BB call chart against side a's shoves (1614-2502 times per arm); side a's BB chart never
fired, because the switch=0 SB (ADVANCED) never shoves as its first action at these depths.

## D. 10 bb reset, 4000 deals, and the discriminating negative control

| pair | bb/100 | 95% CI | sd/deal | EXPERT decisions |
|---|---|---|---|---|
| expert : advanced | -7.9 | [-15.2, -0.7] | 4.68 | 4000 / 0 / 0 / 13352 |
| expert/permuted=7 : advanced | -28.0 | [-36.6, -19.3] | 5.57 | 4000 / 0 / 0 / 13515 |

- expert minus permuted: **+20.0, unpaired SE 5.76, 95% CI [+8.8, +31.3]**: the negative control is clearly worse,
  so this instrument does see the chart's content. My pre-run guess "expert:advanced > 0" was wrong: it is -7.9.
- Observed: EXPERT's BB chart never fired (ADVANCED's SB never shoved first at 10 bb), so all of EXPERT's chart use
  here is as the SB. Inferred, not measured: the SB push/fold strategy is unexploitable within push/fold (value
  -0.045 bb per SB hand at 10 bb), but ADVANCED's SB earns more than that against ADVANCED's BB by limping/raising,
  so replacing it with push/fold loses that edge. This would explain both D and C; no arm isolates it.

## P6: all-in EV adjustment (reported only)

| arm / pair | raw bb/100 [CI], sd | adjusted bb/100 [CI], sd | hands adjusted |
|---|---|---|---|
| A expert:advanced | -8.5 [-24.1, +7.1], 3.19 | -8.5 [-24.1, +7.1], 3.19 | 4 |
| A permuted:advanced | +3.7 [-18.8, +26.2], 4.59 | +14.8 [-16.4, +46.0], 6.38 | 9 |
| B expert:advanced | -6.3 [-17.5, +4.9], 7.2 | -8.3 [-19.3, +2.7], 7.1 | 33 |
| B expert:intermediate | +136.1 [+104.5, +167.7], 20.4 | +142.5 [+110.3, +174.8], 20.8 | 127 |
| C 8 bb | -6.7 [-12.8, -0.7], 3.88 | -7.7 [-14.1, -1.2], 4.18 | 1787 |
| C 12 bb | -2.5 [-10.9, +5.8], 5.38 | -8.5 [-17.1, -0.0], 5.50 | 1204 |
| C 16 bb | -7.4 [-17.4, +2.6], 6.45 | -12.9 [-23.3, -2.5], 6.72 | 689 |
| C 20 bb | -12.2 [-23.5, -0.8], 7.30 | -17.6 [-29.6, -5.6], 7.76 | 464 |
| D expert:advanced | -7.9 [-15.2, -0.7], 4.68 | -12.1 [-19.8, -4.4], 4.96 | 1513 |
| D permuted:advanced | -28.0 [-36.6, -19.3], 5.57 | -25.2 [-33.1, -17.3], 5.12 | 1804 |

The adjustment lowered the sd in 2 of the 8 pairs with more than 10 adjusted hands (B expert:advanced, D permuted)
and raised it in the other 6. As noted before the run, in the duplicate format the two hands of a deal can be
adjusted unevenly, which breaks part of the cancellation the format already gives. Its point estimates are not used
for any decision. Equity per adjusted hand: `equity_vs_known`, up to 2000 sampled boards, private RNG.

## Not run

- The 6-max arm of BOTS_PLAN §2 P4 (1 expert + 5 advanced): not in this task's scope; not run.
- No arm has a preflop table (P2): when one exists, arms A and B measure something different and must be rerun.
