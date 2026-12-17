"""EXPERT river solve in 6-max hands that are heads-up on the river (docs/bots_expert/EXPECTED_MULTIWAY.md).

- the shipped 6-max charts load and validate; they are read only with POKER_EXPERT_6MAX=1 (default off);
- the 6-max chart line of the two players left -> their ranges (the chart's action probabilities per class), and
  every off-chart line (a limp, a third player in the pot, a 5-bet) is unmapped;
- a 6-max river with two live players: the request has the 6-max chart ranges, OOP = the player who acts first after
  the flop, the pot with the folded players' dead money; three or more live players: never solved, counted;
- with the setting off nothing changes: the same spot is not solved;
- narrowing in 6-max: dead money in the pot, `dealer` is the button (not the player in position);
- the 6-seat bench: paired replay, the pairing check fires on a treatment that differs before the river, the
  CI arithmetic is 50 x mean +- 1.96 x 50 x sd / sqrt(deals).
Unit tests use a fake solver; the integration test runs the real binary when POKER_PFSOLVE is set.
"""
import json
import math
import os
import random
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from poker_engine import expert_tables, river_ranges as rr, river_solver  # noqa: E402
from poker_engine.bot import BotLevel  # noqa: E402
from poker_engine.player import PlayerAction, PlayerStatus  # noqa: E402
from poker_engine.river_solver import Unmapped  # noqa: E402
from poker_engine.table import GameStage  # noqa: E402
from test_expert_bot import BB, act, assert_legal, new_table, preflop_table  # noqa: E402
from test_river_solver import FakeClient, cards, flow, parse_range, rows  # noqa: E402

CI = expert_tables.CLASS_INDEX
BOARD = '2c7d9hTs3c'
NAMES = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')          # p0 .. p5 in new_table(6, ...): p0 is the button


@pytest.fixture(autouse=True)
def _restore_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk6 replaces it for the whole process
    monkeypatch.delenv('POKER_EXPERT_6MAX', raising=False)


@pytest.fixture
def tables6(tmp_path):
    """A synthetic 50 bb 6-max chart with class-dependent probabilities, so ranges are checkable."""
    nodes = {
        'CO:open': {'actions': ['fold', 'raise_2.5', 'allin'], 'probs': rows([0, 1, 0], {'72o': [1, 0, 0]})},
        'BTN:open': {'actions': ['fold', 'raise_2.5', 'allin'], 'probs': rows([0.5, 0.5, 0])},
        'SB:open': {'actions': ['fold', 'raise_2.5', 'allin'], 'probs': rows([0.2, 0.8, 0])},
        'BB:vs_CO_open_2.5': {'actions': ['fold', 'call', 'raise_7.5', 'allin'],
                              'probs': rows([0.25, 0.5, 0.25, 0], {'AA': [0, 0, 1, 0], '32o': [1, 0, 0, 0]})},
        'BTN:vs_CO_open_2.5': {'actions': ['fold', 'call', 'raise_7.5', 'allin'],
                               'probs': rows([0.6, 0.3, 0.1, 0], {'KK': [0, 0, 1, 0]})},
        'BB:vs_SB_open_2.5': {'actions': ['fold', 'call', 'raise_7.5', 'allin'], 'probs': rows([0.3, 0.7, 0, 0])},
        'CO:vs_BB_3bet_7.5': {'actions': ['fold', 'call', 'raise_17.25', 'allin'], 'probs': rows([0.5, 0.4, 0.1, 0])},
        'BB:vs_CO_4bet_17.25': {'actions': ['fold', 'call', 'allin'], 'probs': rows([0.7, 0.3, 0])},
    }
    json.dump(preflop_table('6max', 50, nodes), open(tmp_path / 'preflop_6max_50bb.json', 'w', encoding='utf-8'))
    return expert_tables.ExpertTables(str(tmp_path))


def seat(ps, name):
    return ps[NAMES.index(name)]


def to_river6(tables, line='co_bb', post=None, holes=None, board=BOARD):
    """A 6-handed 50 bb hand between EXPERT bots played to the river. line: 'co_bb' (CO opens, all fold to the BB,
    who calls), 'co_btn' (CO opens, BTN calls, blinds fold), 'sb_bb' (folded to the SB, who opens; BB calls),
    'co_3bet' (CO opens, BB 3-bets, CO calls). post: flop and turn actions per street as (seat, action, amount)
    (default: both check, twice)."""
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    for p in ps:
        p.expert_tables = tables
    s = {n: seat(ps, n) for n in NAMES}
    holes = holes or {'CO': 'AhKh', 'BB': 'QsQd', 'BTN': 'JcJs', 'SB': '8c8d'}
    for n, h in holes.items():
        s[n].hole_cards = cards(h)
    F, C, R = PlayerAction.FOLD, PlayerAction.CALL, PlayerAction.RAISE
    pre = {'co_bb': [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', F), ('SB', F), ('BB', C)],
           'co_btn': [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', C), ('SB', F), ('BB', F)],
           'sb_bb': [('UTG', F), ('HJ', F), ('CO', F), ('BTN', F), ('SB', R, 50), ('BB', C)],
           'co_3bet': [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', F), ('SB', F), ('BB', R, 150), ('CO', C)]}[line]
    for w, a, *amt in pre:
        act(t, s[w], a, *amt)
    flow(t)
    live = [n for n in NAMES if s[n].status == PlayerStatus.PLAYING]
    first = min(live, key=river_solver.POSTFLOP_ORDER.index)
    second = next(n for n in live if n != first)
    for street in post or [[(first, PlayerAction.CHECK, 0), (second, PlayerAction.CHECK, 0)]] * 2:
        for w, a, amt in street:
            act(t, s[w], a, amt)
        flow(t)
    assert t.game_stage == GameStage.RIVER
    t.community_cards = cards(board)
    return t, s


def chart_col(node, k):
    return [row[k] for row in node['probs']]


# ---------- the shipped charts and the setting ----------

def test_shipped_6max_charts_load_and_are_read_only_with_the_setting():
    on = expert_tables.default_6max()
    for depth in (25, 50, 100):
        path = os.path.join(expert_tables.DATA_DIR, '6max', f'preflop_6max_{depth}bb.json')
        d = json.load(open(path, encoding='utf-8'))
        expert_tables.validate_preflop(d, '6max', depth)
        assert len(d['nodes']) == 95 and 'CO:open' in d['nodes'] and 'BB:vs_CO_open_2.5' in d['nodes']
        assert on.preflop('6max', depth) is not None
        assert expert_tables.default().preflop('6max', depth) is None        # the plain data dir has no 6-max file
    assert on.preflop('hu', 50)['nodes'] == expert_tables.default().preflop('hu', 50)['nodes']   # heads-up as before


def test_setting_turns_the_6max_chart_on(monkeypatch):
    def utg_first_decision():
        t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
        utg = seat(ps, 'UTG')
        random.seed(4)
        utg.decide_action(t._bot_game_state(utg))
        return utg
    monkeypatch.setenv('POKER_EXPERT_6MAX', '0')
    assert utg_first_decision().expert_stats['preflop_table'] == 0          # off: ADVANCED preflop
    monkeypatch.delenv('POKER_EXPERT_6MAX')
    assert utg_first_decision().expert_stats['preflop_table'] == 1          # default on since 2026-12-17
    monkeypatch.setenv('POKER_EXPERT_6MAX', '1')
    assert utg_first_decision().expert_stats['preflop_table'] == 1
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    utg = seat(ps, 'UTG')
    utg.expert_sixmax = False                                                # the bench option wins over the env
    utg.decide_action(t._bot_game_state(utg))
    assert utg.expert_stats['preflop_table'] == 0


def test_bench_sixmax_option():
    import bench_variant_levels as bench
    assert bench.make_bot('a', 'A', 'expert/sixmax=1', 200).expert_sixmax is True
    assert bench.make_bot('a', 'A', 'expert/sixmax=0', 200).expert_sixmax is False
    assert bench.make_bot('a', 'A', 'expert', 200).expert_sixmax is False   # bench default (pre-2026-12-17)
    b = bench.make_bot('a', 'A', 'expert/permuted=7/sixmax=1', 200)          # the control's tables see 6-max too
    assert b.expert_tables.permutation == expert_tables.permutation(7) and b.expert_tables.preflop('6max', 50)
    for bad in ('expert/sixmax=2', 'advanced/sixmax=1'):
        with pytest.raises(ValueError):
            bench.make_bot('a', 'A', bad, 200)


# ---------- the preflop line -> 6-max chart ranges ----------

def test_preflop_ranges_single_raised_pot(tables6):
    t, s = to_river6(tables6, 'co_bb')
    nodes = tables6.preflop('6max', 50)['nodes']
    w = river_solver.preflop_ranges_6max(t.hand_actions, t.hand_players, [s['CO'], s['BB']], BB, tables6)
    assert set(w) == {'CO', 'BB'}
    assert w['CO'] == chart_col(nodes['CO:open'], 1)
    assert w['BB'] == chart_col(nodes['BB:vs_CO_open_2.5'], 1)
    assert w['BB'][CI['AA']] == 0 and w['BB'][CI['32o']] == 0 and w['CO'][CI['72o']] == 0


def test_preflop_ranges_three_bet_pot(tables6):
    t, s = to_river6(tables6, 'co_3bet')
    nodes = tables6.preflop('6max', 50)['nodes']
    w = river_solver.preflop_ranges_6max(t.hand_actions, t.hand_players, [s['CO'], s['BB']], BB, tables6)
    want_co = [a * b for a, b in zip(chart_col(nodes['CO:open'], 1), chart_col(nodes['CO:vs_BB_3bet_7.5'], 1))]
    assert w['CO'] == want_co and w['BB'] == chart_col(nodes['BB:vs_CO_open_2.5'], 2)


def _log(*entries):
    return [{'stage': st, 'player': p, 'action': a, 'to': to, 'all_in': False} for st, p, a, to in entries]


@pytest.mark.parametrize('log', [
    # the CO limps, the BB checks: no limp node
    _log(('pre_flop', 'p3', 'fold', 0), ('pre_flop', 'p4', 'fold', 0), ('pre_flop', 'p5', 'call', 20),
         ('pre_flop', 'p0', 'fold', 0), ('pre_flop', 'p1', 'fold', 10), ('pre_flop', 'p2', 'check', 20)),
    # a third player (BTN) calls the open: not a heads-up chart line even if the BTN folds later
    _log(('pre_flop', 'p3', 'fold', 0), ('pre_flop', 'p4', 'fold', 0), ('pre_flop', 'p5', 'raise', 50),
         ('pre_flop', 'p0', 'call', 50), ('pre_flop', 'p1', 'fold', 10), ('pre_flop', 'p2', 'call', 50)),
    # the UTG opens and folds to the BB's squeeze: a folded raiser's money in the pot
    _log(('pre_flop', 'p3', 'raise', 50), ('pre_flop', 'p4', 'fold', 0), ('pre_flop', 'p5', 'call', 50),
         ('pre_flop', 'p0', 'fold', 0), ('pre_flop', 'p1', 'fold', 10), ('pre_flop', 'p2', 'raise', 200),
         ('pre_flop', 'p3', 'fold', 50), ('pre_flop', 'p5', 'call', 200)),
    # 5-bet
    _log(('pre_flop', 'p3', 'fold', 0), ('pre_flop', 'p4', 'fold', 0), ('pre_flop', 'p5', 'raise', 50),
         ('pre_flop', 'p0', 'fold', 0), ('pre_flop', 'p1', 'fold', 10), ('pre_flop', 'p2', 'raise', 150),
         ('pre_flop', 'p5', 'raise', 345), ('pre_flop', 'p2', 'raise', 700), ('pre_flop', 'p5', 'call', 700)),
    # a heads-up chart line, but a third player acts after the flop
    _log(('pre_flop', 'p3', 'fold', 0), ('pre_flop', 'p4', 'fold', 0), ('pre_flop', 'p5', 'raise', 50),
         ('pre_flop', 'p0', 'fold', 0), ('pre_flop', 'p1', 'fold', 10), ('pre_flop', 'p2', 'call', 50),
         ('flop', 'p0', 'check', 0)),
])
def test_preflop_ranges_off_chart_lines_are_unmapped(tables6, log):
    t, s = to_river6(tables6, 'co_bb')
    with pytest.raises(Unmapped):
        river_solver.preflop_ranges_6max(log, t.hand_players, [s['CO'], s['BB']], BB, tables6)


def test_the_same_check_passes_the_real_log(tables6):
    """Control for the test above: the real co_bb log is a chart line."""
    t, s = to_river6(tables6, 'co_bb')
    assert river_solver.preflop_ranges_6max(t.hand_actions, t.hand_players, [s['CO'], s['BB']], BB, tables6)


# ---------- one 6-max river decision with a fake solver ----------

def test_request_for_a_6max_river_heads_up(tables6):
    t, s = to_river6(tables6, 'co_bb')
    bb = s['BB']
    c = FakeClient(pick=0)
    r = river_solver.decide(bb, t._bot_game_state(bb), client=c, sixmax=True)
    assert r == (PlayerAction.CHECK, 0)
    st = bb.expert_stats
    assert st['river_solver'] == 1 and st['river_6max_hu'] == 1 and st['river_multiway'] == 0
    spot = c.calls[0]['spot']
    nodes = tables6.preflop('6max', 50)['nodes']
    oop, ip = parse_range(spot['range_oop']), parse_range(spot['range_ip'])
    # OOP = the BB (acts first after the flop): the BB's calling range; IP = the CO's opening range
    assert oop['KdQc'] == 0.5 and not any(k[0] == 'A' and k[2] == 'A' for k in oop)
    assert ip['AhKh'] == 1.0 and not any(k[0] == '7' and k[2] == '2' and k[1] != k[3] for k in ip)
    assert not any(card in (k[:2], k[2:]) for k in list(oop) + list(ip) for card in ('2c', '7d', '9h', 'Ts', '3c'))
    assert nodes['BB:vs_CO_open_2.5']['probs'][CI['KQo']][1] == 0.5
    # pot: 2.5 bb from each finalist + the SB's folded 0.5 bb = 5.5 bb; stack 47.5 bb
    assert spot['tree']['starting_pot'] == 110 and spot['tree']['effective_stack'] == 950
    assert c.calls[0]['query'] == {'path': [], 'hero': 'QsQd'}


def test_the_board_control_in_6max_sends_a_wrong_board(tables6):
    t, s = to_river6(tables6, 'co_bb')
    bb = s['BB']
    real, wrong = FakeClient(pick=0), FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), client=real, sixmax=True)
    river_solver.decide(bb, t._bot_game_state(bb), client=wrong, sixmax=True, scrambled=True)
    a, b = real.calls[0]['spot'], wrong.calls[0]['spot']
    assert a['board'] != b['board'] and a['tree'] == b['tree'] and bb.expert_stats['river_6max_hu'] == 2


@pytest.mark.parametrize('line, oop_name, ip_name', [('co_btn', 'CO', 'BTN'), ('sb_bb', 'SB', 'BB')])
def test_oop_is_the_player_who_acts_first_after_the_flop(tables6, line, oop_name, ip_name):
    t, s = to_river6(tables6, line)
    act(t, s[oop_name], PlayerAction.CHECK)
    hero = s[ip_name]
    c = FakeClient(pick=0)
    river_solver.decide(hero, t._bot_game_state(hero), client=c, sixmax=True)
    assert hero.expert_stats['river_solver'] == 1, hero.expert_stats
    q = c.calls[0]
    assert [x['index'] for x in q['query']['path']] == [0]                 # the OOP player's check
    pot = {'co_btn': 50 + 50 + 10 + 20, 'sb_bb': 50 + 50}[line]            # dead blinds of the players who folded
    assert q['spot']['tree']['starting_pot'] == pot
    ip_range = parse_range(q['spot']['range_ip'])
    if line == 'co_btn':                                                    # the BTN: calls 0.3, KK always 3-bets
        assert not any(k[0] == 'K' and k[2] == 'K' for k in ip_range) and set(ip_range.values()) == {0.3}
    else:                                                                   # the BB: calls 0.7 everywhere
        assert set(ip_range.values()) == {0.7}


def test_three_live_players_on_the_river_are_never_solved(tables6):
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    for p in ps:
        p.expert_tables = tables6
    s = {n: seat(ps, n) for n in NAMES}
    F, C, R, K = PlayerAction.FOLD, PlayerAction.CALL, PlayerAction.RAISE, PlayerAction.CHECK
    for w, a, *amt in [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', C), ('SB', F), ('BB', C)]:
        act(t, s[w], a, *amt)
    flow(t)
    for _ in range(2):
        for w in ('BB', 'CO', 'BTN'):
            act(t, s[w], K)
        flow(t)
    t.community_cards = cards(BOARD)
    c = FakeClient(pick=0)
    assert river_solver.decide(s['BB'], t._bot_game_state(s['BB']), client=c, sixmax=True) is None
    assert c.calls == [] and s['BB'].expert_stats['river_multiway'] == 1
    assert s['BB'].expert_stats['river_6max_hu'] == 0 and s['BB'].expert_stats['river_solver'] == 0


def test_a_multiway_flop_that_becomes_heads_up_has_no_chart_line(tables6):
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    for p in ps:
        p.expert_tables = tables6
    s = {n: seat(ps, n) for n in NAMES}
    F, C, R, K = PlayerAction.FOLD, PlayerAction.CALL, PlayerAction.RAISE, PlayerAction.CHECK
    for w, a, *amt in [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', C), ('SB', F), ('BB', C)]:
        act(t, s[w], a, *amt)
    flow(t)
    act(t, s['BB'], K)
    act(t, s['CO'], PlayerAction.BET, 60)
    act(t, s['BTN'], F)
    act(t, s['BB'], C)
    flow(t)
    for w in ('BB', 'CO'):
        act(t, s[w], K)
    flow(t)
    t.community_cards = cards(BOARD)
    c = FakeClient(pick=0)
    assert river_solver.decide(s['BB'], t._bot_game_state(s['BB']), client=c, sixmax=True) is None
    st = s['BB'].expert_stats
    assert c.calls == [] and st['river_no_line'] == 1 and st['river_6max_hu'] == 1


def test_with_the_setting_off_a_6max_river_is_not_solved(tables6):
    t, s = to_river6(tables6, 'co_bb')
    c = FakeClient(pick=0)
    assert river_solver.decide(s['BB'], t._bot_game_state(s['BB']), client=c) is None
    assert c.calls == [] and sum(v for k, v in s['BB'].expert_stats.items() if k.startswith('river')) == 0


def test_the_bot_passes_the_setting(tables6, monkeypatch):
    calls = []
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: calls.append(1) or FakeClient(pick=0))
    monkeypatch.setenv('POKER_EXPERT_RIVER', '1')
    monkeypatch.setenv('POKER_EXPERT_RIVER_BET', 'solver')     # nothing to call here: only the solver setting solves
    monkeypatch.setenv('POKER_EXPERT_6MAX', '0')
    t, s = to_river6(tables6, 'co_bb')
    bb = s['BB']
    random.seed(2)
    bb.decide_action(t._bot_game_state(bb))
    assert calls == [] and bb.expert_stats['river_solver'] == 0 and bb.expert_stats['advanced'] == 1   # 6-max off
    monkeypatch.setenv('POKER_EXPERT_6MAX', '1')
    d = bb.decide_action(t._bot_game_state(bb))
    assert d == (PlayerAction.CHECK, 0) and bb.expert_stats['river_solver'] == 1 and len(calls) == 1
    assert_legal(t, bb, *d)


# ---------- narrowing in 6-max ----------

def test_flop_turn_decisions_count_dead_money_and_use_the_button(tables6):
    bet = [[('BB', PlayerAction.CHECK, 0), ('CO', PlayerAction.BET, 60), ('BB', PlayerAction.CALL, 0)],
           [('BB', PlayerAction.CHECK, 0), ('CO', PlayerAction.CHECK, 0)]]
    t, s = to_river6(tables6, 'co_bb', post=bet)
    pos = river_solver.sixmax_positions(t.hand_players)
    log = [e for e in t.hand_actions if e['stage'] in ('flop', 'turn')]
    dec, skipped = rr.flop_turn_decisions(log, [s['CO'], s['BB']], BB, pos, dead_money=10)
    assert skipped == 0 and [(w, k) for w, _, k, _ in dec] == [('BB', 'check'), ('CO', 'bet'), ('BB', 'call'),
                                                                ('BB', 'check'), ('CO', 'check')]
    assert dec[0][3]['pot'] == 110 and dec[2][3]['pot'] == 170 and dec[2][3]['to_call'] == 60
    assert dec[3][3]['pot'] == 230
    assert not any(ctx['dealer'] for _, _, _, ctx in dec)          # neither the CO nor the BB is the button
    t, s = to_river6(tables6, 'co_btn')
    log = [e for e in t.hand_actions if e['stage'] in ('flop', 'turn')]
    dec, _ = rr.flop_turn_decisions(log, [s['CO'], s['BTN']], BB, river_solver.sixmax_positions(t.hand_players),
                                    dead_money=30)
    assert {w: ctx['dealer'] for w, _, _, ctx in dec} == {'CO': False, 'BTN': True}


def test_narrowed_request_in_6max(tables6):
    t, s = to_river6(tables6, 'co_bb', holes={'CO': 'AhKh', 'BB': 'QsQd', 'BTN': 'JcJs', 'SB': '8c8d'})
    bb = s['BB']
    chart, narrowed = FakeClient(pick=0), FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), client=chart, sixmax=True)
    river_solver.decide(bb, t._bot_game_state(bb), client=narrowed, sixmax=True, ranges='narrow')
    assert bb.expert_stats['river_narrowed'] == 1 and bb.expert_stats['river_narrow_skip'] == 0
    a, b = chart.calls[0]['spot'], narrowed.calls[0]['spot']
    assert a['tree'] == b['tree']
    ip_chart, ip_narrow = parse_range(a['range_ip']), parse_range(b['range_ip'])
    # the CO checked behind twice on 2c7d9h Ts: a set of sevens is down-weighted, air (5h4h) kept
    assert ip_chart['7h7s'] == 1.0 and ip_narrow['7c7h'] < 0.1 and ip_narrow['5h4h'] > 0.5
    oop_narrow = parse_range(b['range_oop'])
    assert 'KdQc' in oop_narrow and not any(k[0] == 'A' and k[2] == 'A' for k in oop_narrow)   # still the BB


# ---------- the 6-seat bench ----------

CONTROL = 'expert/sixmax=1/river=0'


def test_bench_identical_worlds_give_zero_and_no_mismatch():
    import bench_variant_levels as bench
    r = bench.run_chunk6('nlhe', (CONTROL,), CONTROL, 'intermediate', 6, 3, 0, 50, warmup=6, verify_every=1)
    assert r['x'] == [[0.0] * 6]
    assert r['mismatches'] == [0, 0] and r['checked'][1] > 0
    assert r['unfinished'] == [0, 0] and r['chip_errors'] == [0, 0]
    assert r['exposure']['hero_hands'] == 12 and r['played'][0] == 12


def test_bench_pairing_check_fires_on_a_treatment_that_differs_before_the_river():
    import bench_variant_levels as bench
    other = 'expert/sixmax=1/river=0/permuted=7'
    with pytest.raises(ValueError):
        bench.run_chunk6('nlhe', (other,), CONTROL, 'intermediate', 2, 3, 0, 50, warmup=0)
    r = bench.run_chunk6('nlhe', (other,), CONTROL, 'intermediate', 12, 3, 0, 50, warmup=4, replay_all=True)
    assert r['mismatches'][1] > 0, r['mismatches']


def test_bench_treatment_worlds_replay_only_two_live_river_hands(monkeypatch):
    import bench_variant_levels as bench
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient())
    tr = 'expert/sixmax=1/river=1'
    r = bench.run_chunk6('nlhe', (tr,), CONTROL, CONTROL, 30, 5, 0, 50, warmup=10, verify_every=0)
    ex = r['exposure']
    assert r['played'][1] == ex['hands_with_two_live_river_decision'] > 0
    s = r['expert_stats'][1]
    assert s['river_solver'] > 0 and s['river_solver_fail'] == 0 and r['expert_stats'][0]['river_solver'] == 0
    assert s['river_6max_hu'] == s['river_solver'] + s['river_no_line'] + s['river_unmapped']
    assert r['mismatches'] == [0, 0] and r['chip_errors'] == [0, 0] and r['unfinished'] == [0, 0]


def test_bench_summary_arithmetic():
    import bench_variant_levels as bench
    xs1, xs2 = [1.0, -2.0, 3.5, 0.0], [0.5, -2.0, 1.5, 1.0]
    chunk = {'x': [xs1, xs2], 'unfinished': [0, 0, 0], 'chip_errors': [0, 0, 0], 'played': [8, 3, 3],
             'checked': [0, 1, 1], 'mismatches': [0, 0, 0], 'exposure': {'hero_hands': 8},
             'expert_stats': [{'river_solver': 0}, {'river_solver': 2}, {'river_solver': 1}],
             'river_solve_seconds': [[], [0.1, 0.3], [0.2]], 'river_range_seconds': [[], [], [0.5]],
             'profile': 'default', 'seconds': 2.0}
    rs, ds = bench.summarize6('nlhe', ('t1', 't2'), 'c', 'f', [chunk])
    m = sum(xs1) / 4
    sd = math.sqrt(sum((v - m) ** 2 for v in xs1) / 3)
    assert rs[0]['bb_per_100'] == pytest.approx(50 * m)
    assert rs[0]['ci95'][0] == pytest.approx(50 * m - 1.96 * 50 * sd / 2)
    assert rs[0]['sd_per_deal_bb'] == pytest.approx(sd) and rs[0]['hero_hands'] == 8
    d = [a - b for a, b in zip(xs1, xs2)]
    assert ds[0]['bb_per_100'] == pytest.approx(50 * sum(d) / 4) and ds[0]['a'] == 't1' and ds[0]['minus'] == 't2'
    assert rs[1]['river_range_seconds']['a']['n'] == 1 and rs[0]['river_solve_seconds']['a']['n'] == 2


# ---------- integration with the real binary ----------

REAL = os.environ.get('POKER_PFSOLVE')
real = pytest.mark.skipif(not (REAL and os.path.isfile(REAL)), reason='POKER_PFSOLVE not set to the pfsolve binary')


@real
def test_real_6seat_bench_chunk_has_solves_and_no_failures():
    import bench_variant_levels as bench
    r = bench.run_chunk6('nlhe', ('expert/sixmax=1/river=1', 'expert/sixmax=1/river=1/ranges=narrow'), CONTROL,
                         CONTROL, 12, 5, 0, 50, warmup=6, verify_every=4)
    for w in (1, 2):
        s = r['expert_stats'][w]
        assert s['river_solver'] > 0 and s['river_solver_fail'] == 0, s
    assert r['expert_stats'][2]['river_narrowed'] > 0
    assert r['mismatches'] == [0, 0, 0] and r['chip_errors'] == [0, 0, 0] and r['unfinished'] == [0, 0, 0]
