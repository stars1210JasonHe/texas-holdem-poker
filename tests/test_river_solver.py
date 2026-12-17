"""EXPERT live river solve (poker_engine/river_solver.py, docs/bots_expert/EXPECTED_RIVER.md).

Unit tests run against a fake solver (an in-process client, or tests/fake_pfsolve.py as a subprocess):
- request building: board, both chart ranges for the preflop line played (OOP = BB), board cards removed, the
  pre-registered menu, target 0.5% pot, the time cap, the hero's cards, the path of the real river line;
- off-menu sizes are injected at their exact pot % and the walk lands on them; near-all-in sizes stay exact;
- every tree action maps to an action the engine accepts (Table.legal_actions, strict=True);
- the spot is solved once and re-read for a second decision in it;
- timeout, error reply, dead process, garbage reply: a SolverError, the process is restarted lazily, the bot plays
  ADVANCED for that decision and counts a failure; a missing binary / feature off: ADVANCED, nothing counted;
- the scrambled negative control feeds a board disjoint from the real one.
The integration tests run the real binary when POKER_PFSOLVE is set (skipped otherwise): the Python replica of
GTOpen's river tree equals the solver's node action lists (with a perturbed replica as a control that must differ),
a decision at a real table, and a few bench deals with no failures.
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

from poker_engine import expert_tables, river_solver  # noqa: E402
from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.card import Card, Rank, Suit  # noqa: E402
from poker_engine.player import PlayerAction  # noqa: E402
from poker_engine.river_solver import RiverTree, Unmapped, walk_river  # noqa: E402
from poker_engine.table import GameStage  # noqa: E402
from test_expert_bot import BB, act, assert_legal, cards_of, hu_tables, new_table, quiet  # noqa: E402

FAKE = os.path.join(HERE, 'fake_pfsolve.py')
SUIT = {'s': Suit.SPADES, 'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS}
RANK = {('T' if r.symbol == '10' else r.symbol): r for r in Rank}
CI = expert_tables.CLASS_INDEX


def cards(s):
    return [Card(SUIT[s[i + 1]], RANK[s[i]]) for i in range(0, len(s), 2)]


def rows(default, special=None):
    """169 probability rows: `default` for every class, `special` {class: row} overrides."""
    out = [list(default) for _ in range(169)]
    for name, row in (special or {}).items():
        out[CI[name]] = list(row)
    return out


@pytest.fixture
def tables(tmp_path):
    """A synthetic 50 bb heads-up chart with class-dependent probabilities, so ranges are checkable."""
    t = hu_tables(tmp_path, {})
    path = tmp_path / 'preflop_hu_50bb.json'
    d = json.load(open(path, encoding='utf-8'))
    d['nodes'] = {
        'SB:open': {'actions': ['fold', 'raise_2.5', 'allin'], 'probs': rows([0, 1, 0], {'72o': [1, 0, 0]})},
        'BB:vs_SB_open_2.5': {'actions': ['fold', 'call', 'raise_7.5', 'allin'],
                              'probs': rows([0.25, 0.5, 0.25, 0], {'AA': [0, 0, 1, 0], '32o': [1, 0, 0, 0]})},
        'SB:vs_BB_3bet_7.5': {'actions': ['fold', 'call', 'raise_17.25', 'allin'],
                              'probs': rows([0.5, 0.4, 0.1, 0])},
        'BB:vs_SB_4bet_17.25': {'actions': ['fold', 'call', 'allin'], 'probs': rows([0.7, 0.3, 0])},
    }
    json.dump(d, open(path, 'w', encoding='utf-8'))
    return expert_tables.ExpertTables(str(tmp_path))


def flow(t):
    with quiet():
        t.process_game_flow()


def to_river(tables, sb_hole='AhKh', bb_hole='QsQd', board='2c7d9hTs3c', pre=None, post=None):
    """A heads-up 50 bb hand between two EXPERT bots played to the river. pre: preflop actions (default: SB opens
    to 2.5 bb, BB calls); post: flop and turn actions per street (default check-check twice)."""
    t, (sb, bb) = new_table(2, [50, 50], [BotLevel.EXPERT, BotLevel.EXPERT])
    sb.expert_tables = bb.expert_tables = tables
    sb.hole_cards, bb.hole_cards = cards(sb_hole), cards(bb_hole)
    who = {'sb': sb, 'bb': bb}
    for w, a, amt in pre or [('sb', PlayerAction.RAISE, 50), ('bb', PlayerAction.CALL, 0)]:
        act(t, who[w], a, amt)
    flow(t)
    for street in post or [[('bb', PlayerAction.CHECK, 0), ('sb', PlayerAction.CHECK, 0)]] * 2:
        for w, a, amt in street:
            act(t, who[w], a, amt)
        flow(t)
    assert t.game_stage == GameStage.RIVER
    t.community_cards = cards(board)
    return t, sb, bb


def tree_of(cfg):
    """RiverTree rebuilt from a request's tree config (the injected sizes are the entries past the menu)."""
    def extra(street):
        bets = [b['PotPct'] for b in street['bet']][len(river_solver.MENU_BET_PCT):]
        raises = [r['PotPct'] for r in street['raise'] if 'PotPct' in r]
        return bets, raises
    (b0, r0), (b1, r1) = extra(cfg['oop'][2]), extra(cfg['ip'][2])
    return RiverTree(cfg['starting_pot'], cfg['effective_stack'], {0: b0, 1: b1}, {0: r0, 1: r1},
                     cfg['allin_threshold'], cfg['max_raises'])


class FakeClient:
    """In-process stand-in for river_solver.PfSolve: answers the node from the request's own tree.
    pick: index of the action given probability 1 (None = uniform); fail: raise SolverError."""

    def __init__(self, pick=None, fail=None, stopped_by='target', break_actions=False):
        self.pick, self.fail, self.stopped_by, self.break_actions = pick, fail, stopped_by, break_actions
        self.calls = []

    def solve_or_query(self, spot, solve, query, timeout):
        self.calls.append({'spot': spot, 'solve': solve, 'query': query, 'timeout': timeout})
        if self.fail:
            raise river_solver.SolverError(self.fail)
        tree = tree_of(spot['tree'])
        st = tree.root()
        for step in query['path']:
            st = tree.apply(st, *tree.legal(st)[step['index']])
        legal = tree.legal(st)
        acts = [{'kind': k, 'amount': to, 'all_in': tree.is_allin(st, k, to)} for k, to in legal]
        if self.break_actions:
            acts = acts[:-1]
        n = len(legal)
        strat = [1.0 / n] * n if self.pick is None else [1.0 if i == self.pick else 0.0 for i in range(n)]
        return ({'ok': True, 'solve': {'stopped_by': self.stopped_by},
                 'node': {'node_type': 'action', 'player': st['to_act'], 'actions': acts,
                          'hero': {'combo': query['hero'], 'strategy': strat}}}, True)


def parse_range(s):
    out = {}
    for tok in s.split(','):
        combo, w = tok.split(':')
        out[combo] = float(w)
    return out


# ---------- cards, ranges ----------

def test_card_and_combo_strings():
    assert [river_solver.card_str(c) for c in cards('Th2c')] == ['Th', '2c']
    assert river_solver.card_str(Card(Suit.SPADES, Rank.TEN)) == 'Ts'
    assert len(river_solver.class_combos('AA')) == 6
    assert sorted(river_solver.class_combos('AKs')) == ['AcKc', 'AdKd', 'AhKh', 'AsKs']
    assert len(river_solver.class_combos('AKo')) == 12 and all(c[1] != c[3] for c in river_solver.class_combos('AKo'))


def test_range_string_removes_board_cards_and_zero_weights():
    w = [0.0] * 169
    w[CI['AA']], w[CI['AKs']], w[CI['72o']], w[CI['KK']] = 1.0, 0.25, 0.123456789, 1e-12
    r = parse_range(river_solver.range_string(w, ['Ah', 'Kc', '2d', '3d', '4d']))
    aa = [c for c in r if c[0] == 'A' and c[2] == 'A']
    assert len(aa) == 3 and all('Ah' not in (c[:2], c[2:]) for c in aa)          # 6 combos - 3 with the Ah
    assert sorted(c for c in r if c.startswith('A') and c[2] == 'K') == ['AdKd', 'AsKs']   # AhKh and AcKc blocked
    assert r['AdKd'] == 0.25
    seven_two = [c for c in r if c[0] == '7']
    assert len(seven_two) == 12 - 3 and all(abs(r[c] - 0.12345679) < 1e-9 for c in seven_two)   # 2d on board
    assert not any(c[0] == 'K' and c[2] == 'K' for c in r)                          # 1e-12 rounds to 0: left out
    # without a board nothing is removed
    assert len(parse_range(river_solver.range_string(w, []))) == 6 + 4 + 12


def test_scrambled_board_is_disjoint_and_deterministic():
    board, hero = ['2c', '7d', '9h', 'Ts', '3c'], ['Ah', 'Kh']
    s = river_solver.scrambled_board(board, hero)
    assert len(set(s)) == 5 and not set(s) & set(board) and not set(s) & set(hero)
    state = random.getstate()
    assert river_solver.scrambled_board(board, hero) == s
    assert random.getstate() == state                                       # the global random is not used


# ---------- the table's hand log ----------

def test_table_logs_actions_and_bot_state_carries_them(tables):
    t, sb, bb = to_river(tables, pre=[('sb', PlayerAction.RAISE, 50), ('bb', PlayerAction.RAISE, 150),
                                      ('sb', PlayerAction.CALL, 0)])
    pre = [e for e in t.hand_actions if e['stage'] == 'pre_flop']
    assert [(e['player'], e['action'], e['to'], e['all_in']) for e in pre] == [
        (sb.id, 'raise', 50, False), (bb.id, 'raise', 150, False), (sb.id, 'call', 150, False)]
    assert [e['stage'] for e in t.hand_actions[3:]] == ['flop', 'flop', 'turn', 'turn']
    gs = t._bot_game_state(bb)
    assert gs['hand_actions'] == t.hand_actions and gs['legal_actions'] == t.legal_actions(bb)
    act(t, bb, PlayerAction.ALL_IN)
    assert t.hand_actions[-1] == {'stage': 'river', 'player': bb.id, 'action': 'all_in', 'to': 850, 'all_in': True}
    # a new hand starts a new log
    with quiet():
        while t.game_stage != GameStage.FINISHED:
            t.process_bot_actions()
        assert t.start_new_hand()
    assert t.hand_actions == []


# ---------- preflop line -> chart ranges ----------

def test_preflop_ranges_single_raised_and_three_bet_pot(tables):
    t, sb, bb = to_river(tables)
    w = river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'],
                                    t.hand_players, BB, tables)
    assert w['SB'][CI['AKs']] == 1.0 and w['SB'][CI['72o']] == 0.0               # SB:open raise_2.5
    assert w['BB'][CI['KQo']] == 0.5 and w['BB'][CI['AA']] == 0.0 and w['BB'][CI['32o']] == 0.0   # BB call
    t, sb, bb = to_river(tables, pre=[('sb', PlayerAction.RAISE, 50), ('bb', PlayerAction.RAISE, 150),
                                      ('sb', PlayerAction.CALL, 0)])
    w = river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'],
                                    t.hand_players, BB, tables)
    assert w['SB'][CI['KQo']] == pytest.approx(1.0 * 0.4) and w['SB'][CI['72o']] == 0.0
    assert w['BB'][CI['AA']] == 1.0 and w['BB'][CI['KQo']] == 0.25              # BB raise_7.5


@pytest.mark.parametrize('pre', [
    [('sb', PlayerAction.CALL, 0), ('bb', PlayerAction.CHECK, 0)],               # a limp: no chart node
    [('sb', PlayerAction.RAISE, 120), ('bb', PlayerAction.CALL, 0)],             # 6 bb: beyond x1.5 of 2.5
])
def test_preflop_ranges_off_chart_lines_are_unmapped(tables, pre):
    t, sb, bb = to_river(tables, pre=pre)
    with pytest.raises(Unmapped):
        river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'],
                                    t.hand_players, BB, tables)


def test_preflop_ranges_snaps_a_nearby_size(tables):
    t, sb, bb = to_river(tables, pre=[('sb', PlayerAction.RAISE, 60), ('bb', PlayerAction.CALL, 0)])
    w = river_solver.preflop_ranges([e for e in t.hand_actions if e['stage'] == 'pre_flop'],
                                    t.hand_players, BB, tables)
    assert w['BB'][CI['KQo']] == 0.5                                            # 3 bb snapped to the 2.5 nodes


# ---------- the river tree replica and the walk ----------

def test_tree_root_and_facing_a_bet():
    tr = RiverTree(100, 950)
    st = tr.root()
    assert tr.legal(st) == [('check', 0.0), ('bet', 33.0), ('bet', 75.0), ('bet', 950.0)]
    st = tr.apply(st, 'bet', 33.0)
    assert st['to_act'] == 1
    assert tr.legal(st) == [('fold', 0.0), ('call', 33.0), ('raise', 99.0), ('raise', 950.0)]
    st = tr.apply(st, 'raise', 99.0)
    assert tr.legal(st) == [('fold', 0.0), ('call', 99.0), ('raise', 297.0), ('raise', 950.0)]
    # 3x of 297 = 891 >= 0.85 * 950: the all-in threshold makes it all in, deduplicated with the all-in
    st = tr.apply(st, 'raise', 297.0)
    assert tr.legal(st) == [('fold', 0.0), ('call', 297.0), ('raise', 950.0)]
    st = tr.apply(st, 'raise', 950.0)
    assert tr.legal(st) == [('fold', 0.0), ('call', 950.0)]                    # raise cap 3 and no chips left


def test_walk_on_menu_line_needs_no_injection():
    tree, path, st = walk_river(100, 950, [(0, 0, False), (1, 75, False)], hero=0)
    assert path == [0, 2] and tree.bets == {0: [], 1: []} and tree.raises == {0: [], 1: []}
    assert tree.legal(st) == [('fold', 0.0), ('call', 75.0), ('raise', 225.0), ('raise', 950.0)]
    # an integer bet within a chip of a menu size counts as that size (33 % of 101 = 33.33)
    tree, path, _ = walk_river(101, 950, [(0, 33, False)], hero=1)
    assert path == [1] and tree.bets == {0: [], 1: []}


def test_walk_injects_an_off_menu_bet_at_its_exact_pot_pct():
    tree, path, st = walk_river(100, 950, [(0, 0, False), (1, 60, False)], hero=0)
    assert tree.bets == {0: [], 1: [60.0]} and tree.raises == {0: [], 1: []}
    root_after_check = tree.legal(tree.apply(tree.root(), 'check', 0.0))
    assert root_after_check[path[1]] == ('bet', 60.0)
    assert st['sb'] == [0.0, 60.0]
    # the request carries it as a pot % for the IP player on the river only
    cfg = tree.config()
    assert cfg['ip'][2]['bet'] == [{'PotPct': 33.0}, {'PotPct': 75.0}, {'PotPct': 60.0}]
    assert cfg['oop'][2]['bet'] == [{'PotPct': 33.0}, {'PotPct': 75.0}]
    assert cfg['ip'][0] == cfg['ip'][1] == {'bet': [], 'raise': [], 'donk': []}


def test_walk_injects_an_off_menu_raise_exactly():
    # OOP bets 33, IP raises to 140 (3x would be 99): pct = (140 - 33) / (100 + 2 * 33)
    tree, path, st = walk_river(100, 950, [(0, 33, False), (1, 140, False)], hero=0)
    assert tree.raises[1] == [pytest.approx(100 * 107 / 166)]
    node = tree.legal(tree.apply(tree.root(), 'bet', 33.0))
    assert node[path[1]][0] == 'raise' and node[path[1]][1] == pytest.approx(140.0, abs=1e-9)
    assert st['sb'][1] == pytest.approx(140.0)


def test_walk_keeps_a_near_allin_size_exact():
    # a bet of 900 of 950 is past the 0.85 all-in threshold: the threshold is lifted so the bet stays 900
    tree, path, st = walk_river(100, 950, [(0, 900, False)], hero=1)
    assert tree.threshold > 900 / 950 and tree.legal(tree.root())[path[0]] == ('bet', pytest.approx(900.0))
    assert tree.legal(st)[-1] == ('raise', 950.0) and st['sb'][0] == pytest.approx(900.0)
    # a real all in maps to the tree's all in
    tree, path, _ = walk_river(100, 950, [(0, 0, False), (1, 950, True)], hero=0)
    assert path == [0, 3] and tree.bets == {0: [], 1: []}


@pytest.mark.parametrize('log, hero', [
    ([(1, 0, False)], 0),                                                      # IP acts first: not the tree's order
    ([(0, 0, False)], 0),                                                      # the hero is not the one to act
    ([(0, 33, False), (1, 140, False), (0, 500, False), (1, 700, False), (0, 800, False)], 1),   # 4th raise
])
def test_walk_unmapped(log, hero):
    with pytest.raises(Unmapped):
        walk_river(100, 950, log, hero)


# ---------- one decision with a fake solver ----------

def test_request_contents(tables):
    t, sb, bb = to_river(tables)
    c = FakeClient(pick=0)
    random.seed(3)
    r = river_solver.decide(bb, t._bot_game_state(bb), client=c)
    assert r == (PlayerAction.CHECK, 0) and bb.expert_stats['river_solver'] == 1
    req = c.calls[0]
    spot = req['spot']
    assert spot['board'] == '2c7d9hTs3c'
    oop, ip = parse_range(spot['range_oop']), parse_range(spot['range_ip'])
    assert oop['KdQc'] == 0.5 and not any(k[0] == 'A' and k[2] == 'A' for k in oop)          # BB = OOP: calls
    assert ip['AhKh'] == 1.0 and not any(k[0] == '7' and k[2] == '2' and k[1] != k[3] for k in ip)
    assert not any(card in (k[:2], k[2:]) for k in list(oop) + list(ip) for card in ('2c', '7d', '9h', 'Ts', '3c'))
    tree = spot['tree']
    assert tree['starting_pot'] == 100 and tree['effective_stack'] == 950
    for p in ('oop', 'ip'):
        assert tree[p][2] == {'bet': [{'PotPct': 33.0}, {'PotPct': 75.0}], 'raise': [{'PrevMult': 3.0}], 'donk': []}
    assert tree['add_allin'] is True and tree['allin_threshold'] == 0.85
    assert req['solve']['target_exploit_pct'] == 0.5 and req['solve']['max_seconds'] > 0
    assert req['query'] == {'path': [], 'hero': 'QsQd'}
    assert req['timeout'] > req['solve']['max_seconds']


def test_request_follows_an_off_menu_bet(tables):
    t, sb, bb = to_river(tables)
    act(t, bb, PlayerAction.CHECK)
    act(t, sb, PlayerAction.BET, 60)
    c = FakeClient(pick=1)
    r = river_solver.decide(bb, t._bot_game_state(bb), client=c)
    assert r == (PlayerAction.CALL, 60)
    q = c.calls[0]
    assert q['spot']['tree']['ip'][2]['bet'][-1] == {'PotPct': 60.0}
    assert [s['index'] for s in q['query']['path']] == [0, 2]   # check, then the 60 bet: [check, 33, 60, 75, all in]


@pytest.mark.parametrize('line', ['root', 'facing_bet', 'facing_raise', 'facing_small_bet_short'])
def test_every_tree_action_maps_to_a_legal_engine_action(tables, line):
    n, pick = None, 0
    while n is None or pick < n:
        if line == 'facing_small_bet_short':
            t, sb, bb = to_river(tables, post=[[('bb', PlayerAction.BET, 300), ('sb', PlayerAction.CALL, 0)],
                                               [('bb', PlayerAction.BET, 600), ('sb', PlayerAction.CALL, 0)]])
        else:
            t, sb, bb = to_river(tables)
        hero = bb
        if line == 'facing_bet':
            act(t, bb, PlayerAction.CHECK)
            act(t, sb, PlayerAction.BET, 75)
        elif line == 'facing_raise':
            act(t, bb, PlayerAction.BET, 33)
            act(t, sb, PlayerAction.RAISE, 140)
        elif line == 'facing_small_bet_short':
            act(t, bb, PlayerAction.BET, 20)
            hero = sb
        c = FakeClient(pick=pick)
        r = river_solver.decide(hero, t._bot_game_state(hero), client=c)
        if r is None:
            pytest.fail(f'{line} pick {pick}: no decision, stats {hero.expert_stats}')
        tree = tree_of(c.calls[-1]['spot']['tree'])
        st = tree.root()
        for step in c.calls[-1]['query']['path']:
            st = tree.apply(st, *tree.legal(st)[step['index']])
        n = len(tree.legal(st))
        kind, to = tree.legal(st)[pick]
        assert_legal(t, hero, *r)
        want = {'fold': PlayerAction.FOLD, 'check': PlayerAction.CHECK, 'call': PlayerAction.CALL,
                'bet': PlayerAction.BET, 'raise': PlayerAction.RAISE}[kind]
        if tree.is_allin(st, kind, to):
            want = PlayerAction.ALL_IN
        assert r[0] == want, (line, pick, kind, to, r)
        if want in (PlayerAction.BET, PlayerAction.RAISE):
            assert r[1] == round(to)
        pick += 1
    assert n == {'root': 4, 'facing_bet': 4, 'facing_raise': 4, 'facing_small_bet_short': 3}[line]


def test_tree_bet_below_the_engine_minimum_is_lifted(tables):
    # the engine's minimum bet is one big blind: a 13.2-chip tree bet (33% of a 40-chip pot) becomes 20
    t, sb, bb = to_river(tables)
    gs = t._bot_game_state(bb)
    tree = RiverTree(40, 950)
    act_ = river_solver.to_engine(bb, gs, tree, tree.root(), 'bet', 13.2)
    assert act_ == (PlayerAction.BET, 20)
    assert_legal(t, bb, *act_)


def test_mismatched_reply_is_a_failure_and_capped_solve_is_counted(tables):
    t, sb, bb = to_river(tables)
    assert river_solver.decide(bb, t._bot_game_state(bb), client=FakeClient(break_actions=True)) is None
    assert bb.expert_stats['river_solver_fail'] == 1 and bb.expert_stats['river_solver'] == 0
    random.seed(1)
    assert river_solver.decide(bb, t._bot_game_state(bb), client=FakeClient(stopped_by='max_seconds')) is not None
    assert bb.expert_stats['river_capped'] == 1 and bb.expert_stats['river_solver'] == 1


def test_scrambled_feeds_a_wrong_board(tables):
    t, sb, bb = to_river(tables)
    c = FakeClient(pick=0)
    river_solver.decide(bb, t._bot_game_state(bb), scrambled=True, client=c)
    spot = c.calls[0]['spot']
    fed = [spot['board'][i:i + 2] for i in range(0, 10, 2)]
    real = ['2c', '7d', '9h', 'Ts', '3c']
    assert not set(fed) & set(real) and not set(fed) & {'Qs', 'Qd'}
    oop = parse_range(spot['range_oop'])
    assert not any(card in (k[:2], k[2:]) for k in oop for card in fed)       # ranges built on the fed board
    assert any('2c' in (k[:2], k[2:]) for k in oop)                            # real board cards are not removed


def test_unmapped_lines_are_counted_not_failed(tables):
    t, sb, bb = to_river(tables, pre=[('sb', PlayerAction.CALL, 0), ('bb', PlayerAction.CHECK, 0)])
    assert river_solver.decide(bb, t._bot_game_state(bb), client=FakeClient()) is None
    assert bb.expert_stats['river_no_line'] == 1 and bb.expert_stats['river_solver_fail'] == 0


# ---------- the bot: fallback, feature switch ----------

def advanced_decision(t, bot, seed):
    bot.bot_level = BotLevel.ADVANCED
    random.seed(seed)
    with quiet():
        d = bot.decide_action(t._bot_game_state(bot))
    bot.bot_level = BotLevel.EXPERT
    return d


def expert_decision(t, bot, seed):
    random.seed(seed)
    with quiet():
        return bot.decide_action(t._bot_game_state(bot))


@pytest.mark.parametrize('fail', ['timeout after 1 s', 'solver error: boom', 'process exited'])
def test_solver_failure_plays_advanced_and_is_counted(tables, monkeypatch, fail):
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient(fail=fail))
    for seed in range(5):
        t, sb, bb = to_river(tables)
        act(t, bb, PlayerAction.CHECK)
        act(t, sb, PlayerAction.BET, 75)
        sb.expert_river = bb.expert_river = 'on'
        want = advanced_decision(t, bb, seed)
        assert expert_decision(t, bb, seed) == want
        assert bb.expert_stats['river_solver_fail'] == 1 and bb.expert_stats['advanced'] == 1
        assert bb.expert_stats['river_solver'] == 0


@pytest.mark.parametrize('env', [None, 'no/such/pfsolve.exe'])
def test_missing_binary_plays_advanced(tables, monkeypatch, env):
    if env is None:
        monkeypatch.delenv('POKER_PFSOLVE', raising=False)
    else:
        monkeypatch.setenv('POKER_PFSOLVE', env)
    assert not river_solver.available()
    for seed in range(5):
        t, sb, bb = to_river(tables)
        bb.expert_river = 'on'
        assert expert_decision(t, bb, seed) == advanced_decision(t, bb, seed)
        assert bb.expert_stats['advanced'] == 1
        assert sum(v for k, v in bb.expert_stats.items() if k.startswith('river')) == 0


def test_river_solve_is_off_by_default_and_on_with_the_setting(tables, monkeypatch):
    calls = []
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: calls.append(1) or FakeClient(pick=0))
    monkeypatch.setenv('POKER_EXPERT_RIVER_BET', 'solver')     # nothing to call here: only the solver setting solves
    monkeypatch.setenv('POKER_EXPERT_RIVER', '0')
    t, sb, bb = to_river(tables)
    expert_decision(t, bb, 1)
    assert calls == [] and bb.expert_stats['river_solver'] == 0
    monkeypatch.delenv('POKER_EXPERT_RIVER')                                   # default on since 2026-12-17
    assert expert_decision(t, bb, 1) == (PlayerAction.CHECK, 0) and bb.expert_stats['river_solver'] == 1
    monkeypatch.setenv('POKER_EXPERT_RIVER', '1')
    assert expert_decision(t, bb, 1) == (PlayerAction.CHECK, 0) and bb.expert_stats['river_solver'] == 2
    bb.expert_river = 'off'                                                    # the bench option wins over the env
    expert_decision(t, bb, 1)
    assert len(calls) == 2


def test_flop_and_turn_never_call_the_solver(tables, monkeypatch):
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: pytest.fail('solver called'))
    t, (sb, bb) = new_table(2, [50, 50], [BotLevel.EXPERT, BotLevel.EXPERT])
    sb.expert_tables = bb.expert_tables = tables
    sb.expert_river = bb.expert_river = 'on'
    act(t, sb, PlayerAction.RAISE, 50)
    act(t, bb, PlayerAction.CALL)
    flow(t)
    assert t.game_stage == GameStage.FLOP
    expert_decision(t, bb, 1)
    assert bb.expert_stats['advanced'] == 1


# ---------- the solver process (tests/fake_pfsolve.py) ----------

@pytest.fixture
def fake_proc():
    p = river_solver.PfSolve('fake', 2, command=[sys.executable, FAKE, 'x'])
    yield p
    p.close()


def test_process_timeout_kills_and_restarts_lazily(fake_proc):
    pid1 = fake_proc.call({'fake': 'ok'}, 20)['pid']
    proc1 = fake_proc.proc
    t0 = time.perf_counter()
    with pytest.raises(river_solver.SolverError, match='timeout'):
        fake_proc.call({'fake': 'hang'}, 1.0)
    assert time.perf_counter() - t0 < 10
    assert fake_proc.proc is None and proc1.poll() is not None                 # killed, not left running
    pid2 = fake_proc.call({'fake': 'ok'}, 20)['pid']
    assert pid2 != pid1 and fake_proc.starts == 2


def test_process_dead_error_and_garbage(fake_proc):
    pid1 = fake_proc.call({'fake': 'ok'}, 20)['pid']
    with pytest.raises(river_solver.SolverError, match='error: boom'):
        fake_proc.call({'fake': 'error'}, 20)
    assert fake_proc.call({'fake': 'ok'}, 20)['pid'] == pid1                  # an error reply keeps the process
    with pytest.raises(river_solver.SolverError, match='exited'):
        fake_proc.call({'fake': 'die'}, 20)
    pid2 = fake_proc.call({'fake': 'ok'}, 20)['pid']
    assert pid2 != pid1 and fake_proc.starts == 2
    with pytest.raises(river_solver.SolverError, match='malformed'):
        fake_proc.call({'fake': 'garbage'}, 20)
    assert fake_proc.call({'fake': 'ok'}, 20)['pid'] != pid2


def test_same_spot_is_read_from_the_held_solve(fake_proc):
    spot, solve = {'board': 'x', 'tree': {'a': 1}}, {'max_seconds': 1}
    r1, solved1 = fake_proc.solve_or_query(spot, solve, {'path': []}, 20)
    r2, solved2 = fake_proc.solve_or_query(spot, solve, {'path': [{'index': 1}]}, 20)
    r3, solved3 = fake_proc.solve_or_query(dict(spot, board='y'), solve, {'path': []}, 20)
    assert (solved1, solved2, solved3) == (True, False, True)
    assert 'spot' in r1['echo'] and set(r2['echo']) == {'query'} and r3['echo']['spot']['board'] == 'y'
    assert r1['argv'] == ['x']


def test_threads_setting(monkeypatch):
    for k in ('POKER_PFSOLVE_THREADS', 'POKER_PFSOLVE_TIMEOUT', 'POKER_PFSOLVE_TARGET', 'POKER_PFSOLVE_MAX_SECONDS'):
        monkeypatch.delenv(k, raising=False)
    assert river_solver.settings()['threads'] == 2
    monkeypatch.setenv('POKER_PFSOLVE_THREADS', '3')
    monkeypatch.setenv('POKER_PFSOLVE_MAX_SECONDS', '1.5')
    s = river_solver.settings()
    assert s['threads'] == 3 and s['max_seconds'] == 1.5 and s['timeout'] == 11.5 and s['target'] == 0.5
    assert river_solver.PfSolve('bin', 3).command == ['bin', '--threads', '3', 'serve']


# ---------- bench option ----------

def test_bench_river_option():
    import bench_variant_levels as bench
    assert bench.make_bot('a', 'A', 'expert/river=1', 200).expert_river == 'on'
    assert bench.make_bot('a', 'A', 'expert/river=0', 200).expert_river == 'off'
    assert bench.make_bot('a', 'A', 'expert/river=scrambled/switch=0', 200).expert_river == 'scrambled'
    assert bench.make_bot('a', 'A', 'expert', 200).expert_river == 'off'    # bench default (pre-2026-12-17)
    for bad in ('expert/river=2', 'advanced/river=1'):
        with pytest.raises(ValueError):
            bench.make_bot('a', 'A', bad, 200)


# ---------- integration with the real binary ----------

REAL = os.environ.get('POKER_PFSOLVE')
real = pytest.mark.skipif(not (REAL and os.path.isfile(REAL)), reason='POKER_PFSOLVE not set to the pfsolve binary')


def _real_nodes(tree, path, board='2c7d9hTs3c'):
    """The solver's action list at every node along path (one solve, then query-only reads)."""
    p = river_solver.PfSolve(REAL, 2)
    try:
        everyone = river_solver.range_string([1.0] * 169, [board[i:i + 2] for i in range(0, 10, 2)])
        spot = {'board': board, 'range_oop': everyone, 'range_ip': everyone, 'tree': tree.config()}
        solve = {'max_iterations': 20, 'target_exploit_pct': 50.0, 'check_every': 10, 'max_seconds': 5,
                 'storage': 'i16', 'algo': 'dcfr', 'gpu': False}
        out = []
        for k in range(len(path) + 1):
            r, _ = p.solve_or_query(spot, solve, {'path': [{'type': 'action', 'index': i} for i in path[:k]]}, 60)
            out.append([(a['kind'], a['amount']) for a in r['node']['actions']])
        return out
    finally:
        p.close()


def _replica_nodes(tree, path):
    st, out = tree.root(), []
    for i in path:
        out.append(tree.legal(st))
        st = tree.apply(st, *tree.legal(st)[i])
    out.append(tree.legal(st))
    return out


LINES = [
    (100, 950, [(0, 0, False), (1, 75, False)], 0),
    (100, 950, [(0, 0, False), (1, 60, False)], 0),
    (100, 950, [(0, 33, False), (1, 140, False)], 0),
    (100, 950, [(0, 33, False), (1, 99, False), (0, 297, False)], 1),
    (100, 950, [(0, 900, False)], 1),
    (340, 830, [(0, 0, False), (1, 255, False), (0, 765, False)], 1),
    (157, 1843, [(0, 51, False), (1, 400, False), (0, 1000, False)], 1),
    (40, 980, [(0, 20, False)], 1),
]


@real
@pytest.mark.parametrize('pot, stack, log, hero', LINES)
def test_replica_tree_equals_the_solver(pot, stack, log, hero):
    tree, path, _ = walk_river(pot, stack, log, hero)
    got = _real_nodes(tree, path)
    want = _replica_nodes(tree, path)
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert [k for k, _ in g] == [k for k, _ in w]
        assert all(abs(a - b) < 1e-6 for (_, a), (_, b) in zip(g, w)), (g, w)


@real
def test_replica_comparison_can_fail():
    """Control for the comparison above: a replica with another all-in threshold must disagree with the solver
    (stack 100, pot 100: the 75% bet is below 0.85 x 100 but above 0.7 x 100)."""
    tree, path, _ = walk_river(100, 100, [(0, 0, False)], 1)
    got = _real_nodes(tree, path)
    assert _replica_nodes(tree, path) == got
    tree.threshold = 0.7
    assert _replica_nodes(tree, path) != got


@real
def test_real_decision_at_a_table(tables, monkeypatch):
    monkeypatch.setenv('POKER_PFSOLVE_THREADS', '2')
    t, sb, bb = to_river(tables)
    act(t, bb, PlayerAction.CHECK)
    act(t, sb, PlayerAction.BET, 60)                                           # off menu
    bb.expert_river = 'on'
    d = expert_decision(t, bb, 5)
    assert bb.expert_stats['river_solver'] == 1 and bb.expert_stats['river_solves'] == 1, bb.expert_stats
    assert bb.expert_stats['river_solver_fail'] == 0
    assert bb.river_solve_times and bb.river_solve_times[0] < 30
    assert_legal(t, bb, *d)


@real
def test_real_bench_chunk_has_solves_and_no_failures(monkeypatch):
    import bench_variant_levels as bench
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk replaces it for the whole process
    r = bench.run_chunk('nlhe', 'expert/river=1', 'expert/river=0', 10, 5, 0, 50)
    s = r['expert_stats']['a']
    assert s['river_solver'] > 0 and s['river_solver_fail'] == 0, s
    assert r['expert_stats']['b']['river_solver'] == 0
    assert r['chip_errors'] == 0 and r['unfinished'] == 0
    assert len(r['river_solve_seconds']['a']) == s['river_solves']

