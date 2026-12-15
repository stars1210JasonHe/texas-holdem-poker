"""EXPERT river solve: ranges narrowed by the flop and turn actions (poker_engine/river_ranges.py,
docs/bots_expert/EXPECTED_RANGE.md).

- equities against one random hand: a known answer (AA on four deuces), the turn against a brute-force count, the
  flop within its own standard error of a brute-force count; the global random is not touched;
- the action model: hand-checked values of action_prob, and the model against ADVANCED itself (its real decisions,
  repeated with different seeds, on turn spots), with a wrong-threshold model as a control that must disagree;
- narrowing on known lines: a check removes the strong hands (down to the floor), keeps air, and keeps a
  semi-bluff-zone hand at 1 - q; a call removes both ends; a line not covered by the model does not narrow; a log
  that cannot be rebuilt does not narrow; an empty narrowed range falls back to the chart range;
- the bot: the request carries the narrowed ranges and the counters move; the scrambled control narrows on a wrong
  flop/turn; the setting and the bench option; a bot counts its own actions.
"""
import math
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from poker_engine import bot_thresholds, river_ranges as rr, river_solver  # noqa: E402
from poker_engine.bot import BotLevel  # noqa: E402
from poker_engine.equity import FULL_DECK, eval7  # noqa: E402
from poker_engine.player import PlayerAction  # noqa: E402
from test_expert_bot import BB, act, new_table, quiet  # noqa: E402
from test_river_solver import FakeClient, cards, flow, parse_range, tables, to_river  # noqa: E402,F401

BOARD = '2c7d9hTs3c'
CHECKS = [[('bb', PlayerAction.CHECK, 0), ('sb', PlayerAction.CHECK, 0)]] * 2


def combo(s):
    return tuple(sorted((rr.cint(s[:2]), rr.cint(s[2:]))))


def ints(s):
    return [rr.cint(s[i:i + 2]) for i in range(0, len(s), 2)]


def brute_equity(hole, board):
    """Equity of `hole` vs one random hand on a 3- or 4-card board, by plain enumeration (no card-removal algebra)."""
    rest = [c for c in FULL_DECK if c not in hole and c not in board]
    need = 5 - len(board)
    total = n = 0.0
    for i in range(len(rest)):
        for j in range(i + 1, len(rest)):
            opp = (rest[i], rest[j])
            others = [c for c in rest if c not in opp]
            if need == 1:
                runs = [(c,) for c in others]
            else:
                runs = [(others[a], others[b]) for a in range(len(others)) for b in range(a + 1, len(others))]
            for ro in runs:
                full = list(board) + list(ro)
                me, op = eval7(list(hole) + full), eval7(list(opp) + full)
                total += 1.0 if me > op else (0.5 if me == op else 0.0)
                n += 1
    return total / n


# ---------- equities ----------

def test_known_answer_aces_on_four_deuces():
    # AA on 2c2d2h2s: quad deuces with an ace kicker; the opponent ties only with an ace (in hand or on the river).
    # River not an ace (44 of 46): opponents from 45 cards, C(43,2) = 903 of 990 lose, 87 tie. River an ace: all tie.
    e, se2 = rr.equity_table(tuple(ints('2c2d2h2s')))[combo('AhAs')]
    assert e == pytest.approx((44 * (903 + 87 / 2) / 990 + 2 * 0.5) / 46, abs=1e-12) and se2 == 0.0


@pytest.mark.parametrize('hole', ['AsAh', '8c6c', '4s3s', 'KhQc'])
def test_turn_equity_equals_brute_force(hole):
    board = ints('2c7d9hTs')
    assert rr.equity_table(tuple(board))[combo(hole)][0] == pytest.approx(brute_equity(ints(hole), board), abs=1e-12)


def test_flop_equity_within_its_standard_error():
    board = ints('2c7d9h')
    e, se2 = rr.equity_table(tuple(board))[combo('KhQc')]
    exact = brute_equity(ints('KhQc'), board)
    assert 0 < se2 < 0.03 ** 2
    assert abs(e - exact) < 4 * math.sqrt(se2), (e, exact, math.sqrt(se2))


def test_equities_do_not_touch_the_global_random():
    rr.equity_table.cache_clear()
    state = random.getstate()
    rr.equity_table(tuple(ints('Ks8d4c')))
    assert random.getstate() == state


# ---------- the action model ----------

T_FLOP = bot_thresholds.View('nlhe', 'advanced', 'flop', 1)
T_TURN = bot_thresholds.View('nlhe', 'advanced', 'turn', 1)
NEUTRAL = {'tightness': 0.5, 'aggression': 0.5}


def ctx(**kw):
    c = {'to_call': 0, 'pot': 100, 'chips': 950, 'bb': BB, 'dealer': False, 'street': 'flop', 'read': NEUTRAL}
    c.update(kw)
    return c


def test_action_prob_hand_checked_values():
    # no bet faced, e exactly at the value threshold 0.60: P(bet) = 1/2 + q (1 - 1/2), q = 0.15 (big blind)
    assert rr.action_prob('bet', 0.60, 0.0, ctx(), T_FLOP) == pytest.approx(0.5 + 0.15 * 0.5, abs=1e-9)
    assert rr.action_prob('bet', 0.60, 0.0, ctx(dealer=True), T_FLOP) == pytest.approx(0.5 + 0.30 * 0.5, abs=1e-9)
    # a loose read (tightness < 0.40) moves the threshold to 0.55: e = 0.55 is now the midpoint
    loose = {'tightness': 0.3, 'aggression': 0.5}
    assert rr.action_prob('bet', 0.55, 0.0, ctx(read=loose), T_FLOP) == pytest.approx(0.575, abs=1e-9)
    # far from every threshold: air checks, the nuts bet, a semi-bluff-zone hand bets with q
    assert rr.action_prob('check', 0.10, 0.0, ctx(), T_FLOP) == pytest.approx(1.0, abs=1e-9)
    assert rr.action_prob('bet', 0.95, 0.0, ctx(), T_FLOP) == pytest.approx(1.0, abs=1e-9)
    assert rr.action_prob('bet', 0.45, 0.0, ctx(), T_FLOP) == pytest.approx(0.15, abs=1e-9)
    # facing 50 into 150 (pot includes the bet), stack 950: po = 50/200, m = 0.03 + 0.05 * min(950/150, 10)/10;
    # neutral read f = 0.85: e = 0.60 -> e f = 0.51, between po + m = 0.3117 and 0.75: calls
    c = ctx(to_call=50, pot=150)
    assert rr.action_prob('call', 0.60, 0.0, c, T_FLOP) == pytest.approx(1.0, abs=1e-9)
    assert rr.action_prob('raise', 0.60, 0.0, c, T_FLOP) == pytest.approx(0.0, abs=1e-9)
    assert rr.action_prob('call', 0.99, 0.0, c, T_FLOP) == pytest.approx(0.0, abs=1e-9)     # e f >= 0.75 raises
    assert rr.action_prob('raise', 0.99, 0.0, c, T_FLOP) == pytest.approx(1.0, abs=1e-9)
    assert rr.action_prob('call', 0.20, 0.0, c, T_FLOP) == pytest.approx(0.0, abs=1e-9)     # folds
    # exactly at the call threshold: e f = po + m -> 1/2
    e_mid = (0.25 + 0.03 + 0.05 * (950 / 150) / 10) / 0.85
    assert rr.action_prob('call', e_mid, 0.0, c, T_FLOP) == pytest.approx(0.5, abs=1e-9)
    # turn, dealer, aggressive read: a bluff-raise share q = 0.05 for hands below 0.15 (e f)
    aggro = {'tightness': 0.5, 'aggression': 0.7}
    assert rr.action_prob('raise', 0.05, 0.0, ctx(to_call=50, pot=150, dealer=True, street='turn', read=aggro),
                          T_TURN) == pytest.approx(0.05, abs=1e-9)
    assert rr.action_prob('raise', 0.05, 0.0, ctx(to_call=50, pot=150, dealer=True, street='flop', read=aggro),
                          T_FLOP) == pytest.approx(0.0, abs=1e-9)
    # facing a bet of the whole stack: call iff e f > po
    # po = 950/2050 = 0.463: e = 0.80 (e f = 0.68) calls, e = 0.40 (0.34) folds
    assert rr.action_prob('call', 0.80, 0.0, ctx(to_call=950, pot=1100, chips=950), T_FLOP) == pytest.approx(1.0)
    assert rr.action_prob('call', 0.40, 0.0, ctx(to_call=950, pot=1100, chips=950), T_FLOP) == pytest.approx(0.0)


class Shifted:
    """A thresholds view with one value moved: the wrong model of the control."""

    def __init__(self, view, name, delta):
        self.view, self.name, self.delta = view, name, delta

    def __getitem__(self, k):
        return self.view[k] + (self.delta if k == self.name else 0)


def _turn_spot(hole_bb, hole_sb, facing):
    """Two ADVANCED bots at a heads-up 50 bb table on the turn 2c7d9hTs after a 2.5 bb open, a call and a flop
    check-check. facing: the BB bets 60 first and the SB is to act. Returns (table, actor)."""
    t, (sb, bb) = new_table(2, [50, 50], [BotLevel.ADVANCED, BotLevel.ADVANCED])
    sb.hole_cards, bb.hole_cards = cards(hole_sb), cards(hole_bb)
    act(t, sb, PlayerAction.RAISE, 50)
    act(t, bb, PlayerAction.CALL)
    flow(t)
    act(t, bb, PlayerAction.CHECK)
    act(t, sb, PlayerAction.CHECK)
    flow(t)
    t.community_cards = cards('2c7d9hTs')
    if facing:
        act(t, bb, PlayerAction.BET, 60)
        return t, sb
    return t, bb


def _observed_vs_model(hole, facing, n=300, view=T_TURN):
    t, me = _turn_spot(hole if not facing else 'QhJh', hole if facing else 'QhJh', facing)
    other = next(p for p in t.hand_players if p is not me)
    gs = t._bot_game_state(me)
    counts = {}
    for s in range(n):
        random.seed(10_000 + s)
        with quiet():
            a, _ = me._advanced_strategy(gs)
        kind = {PlayerAction.CHECK: 'check', PlayerAction.BET: 'bet', PlayerAction.CALL: 'call',
                PlayerAction.RAISE: 'raise', PlayerAction.ALL_IN: 'raise', PlayerAction.FOLD: 'fold'}[a]
        counts[kind] = counts.get(kind, 0) + 1
    e, se2 = rr.equity_table(tuple(ints('2c7d9hTs')))[combo(hole)]
    c = {'to_call': 60 if facing else 0, 'pot': gs['pot_size'], 'chips': me.chips, 'bb': BB,
         'dealer': me.is_dealer, 'street': 'turn', 'read': me._opponent_profile(other.id)}
    kinds = ('call', 'raise') if facing else ('bet',)
    return {k: (counts.get(k, 0) / n, rr.action_prob(k, e, se2, c, view)) for k in kinds}, n


# turn equities: Qc7h 0.610 (at the 0.60 value threshold: the smoothing matters), 4c2h 0.454 (semi-bluff zone),
# Qc6h 0.291 (just under semibluff_min), KcKd 0.803 (bets); facing 60 into 160 with f = 0.825: Qs8s 0.395
# (e f at the call threshold 0.325), Tc6h 0.762 (calls)
MODEL_CASES = [('Qc7h', False), ('4c2h', False), ('Qc6h', False), ('KcKd', False), ('Qs8s', True), ('Tc6h', True)]


def _agree(obs, n):
    return all(abs(f - p) <= 4 * math.sqrt(max(p * (1 - p), 0.01) / n) + 0.03 for f, p in obs.values())


@pytest.mark.parametrize('hole,facing', MODEL_CASES)
def test_model_matches_advanced(hole, facing):
    obs, n = _observed_vs_model(hole, facing)
    assert _agree(obs, n), obs


def test_wrong_model_is_caught():
    # the same comparison with the value threshold moved by +0.05 (and raise_equity by -0.1) must disagree somewhere
    bad = Shifted(Shifted(T_TURN, 'value', 0.05), 'raise_equity', -0.1)
    results = [_observed_vs_model(h, f, view=bad) for h, f in MODEL_CASES]
    assert not all(_agree(obs, n) for obs, n in results), results


# ---------- narrowing on known lines ----------

def _narrow(t, sb, bb, floor_value=None, log=None):
    w = river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'], t.hand_players, BB,
                                    sb.expert_tables)
    reads = {'SB': sb._opponent_profile(bb.id), 'BB': bb._opponent_profile(sb.id)}
    log = [e for e in t.hand_actions if e['stage'] in ('flop', 'turn')] if log is None else log
    return rr.narrow(w, log, t.hand_players, BB, ints(BOARD), reads, floor_value=floor_value), w


def test_check_check_removes_strong_hands_and_keeps_air(tables):
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    (w, info), chart = _narrow(t, sb, bb)
    assert info == {'skipped': 0, 'empty': [], 'actions': 4}
    for who in ('SB', 'BB'):
        r = w[who]
        # a set on the flop (e ~ 0.96) and the turn: down to the floor twice; air (e < 0.3) keeps its weight;
        # As6h sits in the semi-bluff zone on both streets: x (1 - q) twice (q = 0.15 big blind, 0.30 dealer)
        assert r[combo('9s9d')] / r[combo('4s3s')] == pytest.approx(0.02 ** 2, rel=1e-4)
        q = 0.30 if who == 'SB' else 0.15
        assert r[combo('As6h')] / r[combo('4s3s')] == pytest.approx((1 - q) ** 2, rel=1e-3)
        assert max(r.values()) == 1.0
        assert not any(c in (k[0], k[1]) for k in r for c in ints(BOARD))


def test_bet_and_call_on_the_flop(tables):
    post = [[('bb', PlayerAction.BET, 60), ('sb', PlayerAction.CALL, 0)],
            [('bb', PlayerAction.CHECK, 0), ('sb', PlayerAction.CHECK, 0)]]
    t, sb, bb = to_river(tables, board=BOARD, post=post)
    (w, info), _ = _narrow(t, sb, bb)
    assert info['skipped'] == 0 and info['actions'] == 4
    bbw, sbw = w['BB'], w['SB']
    # the BB bet the flop: air (4s3s, e 0.16 flop) is down to the floor, a set keeps the bet; on the turn the set
    # checks (floor) and the air checks (1)
    assert bbw[combo('4s3s')] / bbw[combo('9s9d')] == pytest.approx(1.0, rel=1e-4)
    # the SB called: the set (would raise) and the air (would fold) both lose; As6h (flop e 0.45, a call; turn e 0.42,
    # a check from the semi-bluff zone, x 0.7) keeps most of it
    assert sbw[combo('9s9d')] < 0.001 and sbw[combo('4s3s')] < 0.03
    assert sbw[combo('As6h')] > 0.5


def test_action_not_covered_does_not_narrow(tables):
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    log = [dict(e) for e in t.hand_actions if e['stage'] in ('flop', 'turn')]
    assert log[0]['player'] == bb.id and log[0]['stage'] == 'flop'
    log[0]['action'] = 'straddle'                      # an action type the model cannot classify
    (w, info), _ = _narrow(t, sb, bb, log=log)
    assert info['skipped'] == 1 and info['actions'] == 3
    r = w['BB']
    assert r[combo('9s9d')] / r[combo('4s3s')] == pytest.approx(0.02, rel=1e-4)     # only the turn check narrowed


def test_log_that_cannot_be_rebuilt_does_not_narrow(tables):
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    sb.total_bet += 40                                 # the commitments no longer add up
    (w, info), chart = _narrow(t, sb, bb)
    assert info['actions'] == 0 and info['skipped'] == 4
    r = w['BB']
    assert r[combo('9s9d')] == r[combo('4s3s')] == 1.0  # chart weights (BB calls 0.5 each), rescaled to max 1


def test_empty_range_falls_back_to_the_chart(tables):
    t, sb, bb = to_river(tables, board='Ac7d9hTs3c', post=CHECKS)
    w = {'SB': [0.0] * 169, 'BB': [1.0] * 169}
    w['SB'][rr.class_of(combo('AsAh'))] = 1.0          # SB holds only AA: top set on an ace-high flop
    reads = {'SB': NEUTRAL, 'BB': NEUTRAL}
    log = [e for e in t.hand_actions if e['stage'] in ('flop', 'turn')]
    out, info = rr.narrow(w, log, t.hand_players, BB, ints('Ac7d9hTs3c'), reads, floor_value=0.0)
    assert info['empty'] == ['SB']                      # AA never checks twice under the model: empty
    assert out['SB'] == {combo('AsAh'): 1.0, combo('AsAd'): 1.0, combo('AhAd'): 1.0}
    out, info = rr.narrow(w, log, t.hand_players, BB, ints('Ac7d9hTs3c'), reads)     # with the floor: not empty
    assert info['empty'] == [] and out['SB'][combo('AsAh')] == 1.0


def test_range_string_per_combo():
    s = rr.range_string({combo('AhKh'): 1.0, combo('2c2d'): 0.25, combo('7s2h'): 1e-12})
    assert parse_range(s) == {'AhKh': 1.0, '2c2d': 0.25}


# ---------- the bot ----------

def test_request_carries_narrowed_ranges_and_counts(tables):
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    c = FakeClient(pick=0)
    random.seed(3)
    r = river_solver.decide(bb, t._bot_game_state(bb), client=c, ranges='narrow')
    assert r is not None and bb.expert_stats['river_solver'] == 1
    assert bb.expert_stats['river_narrowed'] == 1 and bb.expert_stats['river_narrow_skip'] == 0
    assert bb.expert_stats['river_narrow_empty'] == 0 and len(bb.river_range_times) == 1
    oop, ip = parse_range(c.calls[0]['spot']['range_oop']), parse_range(c.calls[0]['spot']['range_ip'])
    assert oop['9s9d'] / oop['4s3s'] == pytest.approx(0.0004, rel=1e-3)
    assert ip['9s9d'] / ip['4s3s'] == pytest.approx(0.0004, rel=1e-3)
    # chart mode: the same request as before narrowing existed (both nines and the air at the chart weight)
    c2 = FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), client=c2)
    oop2 = parse_range(c2.calls[0]['spot']['range_oop'])
    assert oop2['9d9s'] == oop2['4s3s'] == 0.5 and bb.expert_stats['river_narrowed'] == 1


def test_empty_fallback_is_counted(tables, monkeypatch):
    monkeypatch.setenv('POKER_RANGE_FLOOR', '0')
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    # the SB's chart range made of sets only (99 is a set on 2c7d9h): it never checks the flop under the model
    sb.expert_tables = bb.expert_tables = tables
    real = river_solver.preflop_ranges

    def only_nines(*a, **k):
        w = real(*a, **k)
        w['SB'] = [0.0] * 169
        w['SB'][rr.class_of(combo('9s9d'))] = 1.0
        return w
    monkeypatch.setattr(river_solver, 'preflop_ranges', only_nines)
    c = FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), client=c, ranges='narrow')
    assert bb.expert_stats['river_narrow_empty'] == 1
    assert sorted(parse_range(c.calls[0]['spot']['range_ip'])) == ['9c9d', '9s9c', '9s9d']   # the chart range


def test_scrambled_ranges_use_a_wrong_flop_and_turn(tables):
    real = ints(BOARD)
    hero = ints('QsQd')
    state = random.getstate()
    s = rr.scrambled_streets(real, hero)
    assert random.getstate() == state and s == rr.scrambled_streets(real, hero)
    assert len(set(s)) == 4 and not set(s) & set(real) and not set(s) & set(hero)
    t, sb, bb = to_river(tables, board=BOARD, post=CHECKS)
    c1, c2 = FakeClient(pick=0), FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), client=c1, ranges='narrow')
    river_solver.decide(bb, t._bot_game_state(bb), client=c2, ranges='scrambled')
    a, b = parse_range(c1.calls[0]['spot']['range_oop']), parse_range(c2.calls[0]['spot']['range_oop'])
    assert a != b and bb.expert_stats['river_narrowed'] == 2
    w, _ = rr.narrow(river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'],
                                                 t.hand_players, BB, tables),
                     [e for e in t.hand_actions if e['stage'] in ('flop', 'turn')], t.hand_players, BB, real,
                     {'SB': bb._opponent_profile(bb.id), 'BB': bb._opponent_profile(sb.id)}, streets_board=s)
    assert b == parse_range(rr.range_string(w['BB']))   # exactly the narrowing on the wrong flop/turn


def test_setting_and_bench_option(monkeypatch):
    import bench_variant_levels as bench
    t, (b, _) = new_table(2, [50, 50], [BotLevel.EXPERT, None])
    monkeypatch.delenv('POKER_EXPERT_RIVER_RANGES', raising=False)
    assert b._expert_river_ranges() == 'chart'
    monkeypatch.setenv('POKER_EXPERT_RIVER_RANGES', 'narrow')
    assert b._expert_river_ranges() == 'narrow'
    assert bench.make_bot('a', 'A', 'expert/river=1/ranges=narrow', 200).expert_river_ranges == 'narrow'
    assert bench.make_bot('a', 'A', 'expert/ranges=scrambled', 200).expert_river_ranges == 'scrambled'
    assert bench.make_bot('a', 'A', 'expert/river=1', 200).expert_river_ranges is None
    for bad in ('expert/ranges=wide', 'advanced/ranges=narrow'):
        with pytest.raises(ValueError):
            bench.make_bot('a', 'A', bad, 200)


def test_bot_counts_its_own_actions(tables):
    t, sb, bb = to_river(tables, board=BOARD, post=[[('bb', PlayerAction.BET, 60), ('sb', PlayerAction.CALL, 0)],
                                                    [('bb', PlayerAction.CHECK, 0), ('sb', PlayerAction.CHECK, 0)]])
    own = bb.opponent_patterns[bb.id]
    seen = sb.opponent_patterns[bb.id]
    assert own == seen                                  # the BB's counts of itself = what the SB counts about it
    assert own['hands'] == 1 and own['vpip'] == 1 and own['aggressive'] == 1 and own['passive'] == 1
