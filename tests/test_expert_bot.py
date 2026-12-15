"""EXPERT bot level: push/fold in the SB-vs-BB subgame, optional preflop tables, ADVANCED everywhere else.

- the chart is followed where it applies (SB first in, BB facing the SB's shove), and the comparison with ADVANCED
  is discriminating (the two differ on some classes);
- every named fallback plays exactly ADVANCED: BB facing a limp, BB facing a non-all-in raise, a multi-way pot
  (a limper before the SB), dead money from a folded raiser, SB above the switch depth, BB facing a shove above
  25 bb, postflop, no data file, a malformed data file;
- Short Deck and PLO: a seeded bot run with EXPERT in a seat is action-for-action the run with ADVANCED in that seat
  (and the same harness DOES see a difference in NLHE at short stacks);
- every action EXPERT returns is legal (Table.legal_actions, and the engine accepts it with strict=True) for all 169
  classes at every chart stack and beyond, in every role;
- loaders reject malformed files; a synthetic preflop table is followed; mixed strategies are seeded.
"""
import contextlib
import copy
import io
import json
import os
import random
import shutil

import pytest

from poker_engine import expert_tables
from poker_engine.bot import Bot, BotLevel
from poker_engine.card import Card, Rank, Suit
from poker_engine.player import Player, PlayerAction, PlayerStatus
from poker_engine.table import Table, GameStage
from poker_engine.variant import Variant

BB = 20
SUITS = [Suit.SPADES, Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS]
RANK_BY_CH = {r.symbol if r.symbol != '10' else 'T': r for r in Rank}


@pytest.fixture(autouse=True)
def _sb_pushfold_on(monkeypatch):
    """The shipped default switch depth is 0 (SB push/fold off: docs/bots_expert/RESULTS.md). These tests exercise
    the SB chart, so they switch it on at 12 bb; test_default_switch_is_off checks the shipped default."""
    monkeypatch.setenv('POKER_EXPERT_SWITCH_BB', '12')


def cards_of(name):
    hi, lo = RANK_BY_CH[name[0]], RANK_BY_CH[name[1]]
    if len(name) == 2:
        return [Card(Suit.SPADES, hi), Card(Suit.HEARTS, lo)]
    if name[2] == 's':
        return [Card(Suit.CLUBS, hi), Card(Suit.CLUBS, lo)]
    return [Card(Suit.DIAMONDS, hi), Card(Suit.CLUBS, lo)]


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def new_table(n, stacks_bb, levels, seed=7, variant=None):
    """n seats; first added is the dealer of hand 1. levels: BotLevel or None (a plain player)."""
    t = Table('t', 't', BB // 2, BB, max(n, 2), 1000, variant=variant)
    ps = []
    with quiet():
        for i in range(n):
            lv = levels[i]
            p = Bot(f'p{i}', f'P{i}', 1000, lv) if lv is not None else Player(f'p{i}', f'P{i}', 1000)
            t.add_player(p)
            p.chips = int(stacks_bb[i] * BB)
            ps.append(p)
        random.seed(seed)
        assert t.start_new_hand()
    return t, ps


def act(t, p, action, amount=0):
    with quiet():
        r = t._execute_action(p, action, amount, strict=True)
    assert r['success'], r


def decide(t, bot, seed=11):
    random.seed(seed)
    with quiet():
        return bot.decide_action(t._bot_game_state(bot))


def assert_legal(t, p, action, amount):
    legal = {a['type']: a for a in t.legal_actions(p)}
    kind = {PlayerAction.FOLD: 'fold', PlayerAction.CHECK: 'check', PlayerAction.CALL: 'call',
            PlayerAction.ALL_IN: 'all_in', PlayerAction.RAISE: 'raise', PlayerAction.BET: 'bet'}[action]
    assert kind in legal, (action, amount, legal)
    if kind in ('raise', 'bet'):
        assert legal[kind]['min'] <= amount <= legal[kind]['max'], (amount, legal[kind])
    with quiet():
        r = t._execute_action(p, action, amount, strict=True)
    assert r['success'], (action, amount, r)


def same_as_advanced(build, seed=11):
    """build(level) -> (table, deciding bot). EXPERT's decision equals ADVANCED's with the same random state,
    and EXPERT counted it as an ADVANCED fallback."""
    t1, b1 = build(BotLevel.EXPERT)
    t2, b2 = build(BotLevel.ADVANCED)
    d1, d2 = decide(t1, b1, seed), decide(t2, b2, seed)
    assert d1 == d2
    assert b1.expert_stats['advanced'] == 1
    assert b1.expert_stats['pushfold_sb'] == b1.expert_stats['pushfold_bb'] == b1.expert_stats['preflop_table'] == 0
    return d1


TABLE = expert_tables.default()


# ---------- the chart is followed ----------

def hu_sb(level, stack_bb, cls, opp=BotLevel.ADVANCED):
    t, (sb, bb) = new_table(2, [stack_bb, stack_bb], [level, opp])
    sb.hole_cards = cards_of(cls)
    return t, sb


def hu_bb_vs_shove(level, stack_bb, cls, sb_stack=None):
    t, (sb, bb) = new_table(2, [sb_stack or stack_bb, stack_bb], [None, level])
    act(t, sb, PlayerAction.ALL_IN)
    bb.hole_cards = cards_of(cls)
    return t, bb


def test_sb_follows_chart_and_differs_from_advanced():
    differ = 0
    for cls in expert_tables.CLASSES:
        p = TABLE.sb_shove(10.0, expert_tables.CLASS_INDEX[cls])
        if p not in (0.0, 1.0):
            continue
        t, b = hu_sb(BotLevel.EXPERT, 10, cls)
        d = decide(t, b)
        assert d == ((PlayerAction.ALL_IN, b.chips) if p == 1.0 else (PlayerAction.FOLD, 0)), cls
        assert b.expert_stats['pushfold_sb'] == 1
        t2, b2 = hu_sb(BotLevel.ADVANCED, 10, cls)
        differ += decide(t2, b2) != d
    assert differ > 10     # the fallback tests below compare with ADVANCED: this shows that comparison can fail


def test_bb_follows_chart_facing_shove():
    for cls in expert_tables.CLASSES:
        q = TABLE.bb_call(20.0, expert_tables.CLASS_INDEX[cls])
        if q not in (0.0, 1.0):
            continue
        t, b = hu_bb_vs_shove(BotLevel.EXPERT, 20, cls)
        d = decide(t, b)
        assert d[0] == (PlayerAction.FOLD if q == 0.0 else PlayerAction.ALL_IN), cls
        assert b.expert_stats['pushfold_bb'] == 1


def test_six_max_folded_to_sb_uses_chart():
    # dealer p0, SB p1, BB p2, UTG p3, HJ p4, CO p5
    t2, ps2 = new_table(6, [10] * 6, [BotLevel.ADVANCED, BotLevel.EXPERT] + [BotLevel.ADVANCED] * 4)
    sb = ps2[1]
    assert sb.is_small_blind
    for p in (ps2[3], ps2[4], ps2[5], ps2[0]):
        act(t2, p, PlayerAction.FOLD)
    sb.hole_cards = cards_of('AA')
    assert decide(t2, sb) == (PlayerAction.ALL_IN, sb.chips)
    assert sb.expert_stats['pushfold_sb'] == 1


def test_switch_depth_is_configurable(monkeypatch):
    t, b = hu_sb(BotLevel.EXPERT, 16, 'AA')
    decide(t, b)
    assert b.expert_stats['pushfold_sb'] == 0             # 16 bb > 12 (set by the fixture)
    t, b = hu_sb(BotLevel.EXPERT, 16, 'AA')
    b.expert_switch_bb = 20
    decide(t, b)
    assert b.expert_stats['pushfold_sb'] == 1
    monkeypatch.setenv('POKER_EXPERT_SWITCH_BB', '18')
    t, b = hu_sb(BotLevel.EXPERT, 16, 'AA')
    decide(t, b)
    assert b.expert_stats['pushfold_sb'] == 1


def test_default_switch_is_off(monkeypatch):
    """Shipped default from the pre-registered switch rule: SB push/fold off, BB call chart on."""
    monkeypatch.delenv('POKER_EXPERT_SWITCH_BB')
    assert expert_tables.switch_bb() == 0.0
    t, b = hu_sb(BotLevel.EXPERT, 10, 'AKo')
    decide(t, b)
    assert b.expert_stats['pushfold_sb'] == 0 and b.expert_stats['advanced'] == 1
    t, b = hu_bb_vs_shove(BotLevel.EXPERT, 10, 'AKo')
    decide(t, b)
    assert b.expert_stats['pushfold_bb'] == 1


def test_mixed_class_is_sampled_with_seeded_random():
    idx = expert_tables.CLASS_INDEX['43s']
    p = TABLE.sb_shove(10.0, idx)
    assert 0.05 < p < 0.95
    shoves = 0
    n = 1500
    for seed in range(n):
        t, b = hu_sb(BotLevel.EXPERT, 10, '43s')
        d = decide(t, b, seed)
        shoves += d[0] == PlayerAction.ALL_IN
        if seed < 20:
            t2, b2 = hu_sb(BotLevel.EXPERT, 10, '43s')
            assert decide(t2, b2, seed) == d           # same seed, same draw
    assert abs(shoves / n - p) < 4 * (p * (1 - p) / n) ** 0.5 + 0.005


# ---------- named fallbacks: exactly ADVANCED ----------

def test_fallback_bb_facing_limp():
    def build(level):
        t, (sb, bb) = new_table(2, [10, 10], [None, level])
        act(t, sb, PlayerAction.CALL)
        bb.hole_cards = cards_of('K9o')
        return t, bb
    same_as_advanced(build)


def test_fallback_bb_facing_non_allin_raise():
    def build(level):
        t, (sb, bb) = new_table(2, [10, 10], [None, level])
        act(t, sb, PlayerAction.RAISE, 50)
        bb.hole_cards = cards_of('A5s')
        return t, bb
    same_as_advanced(build)


def test_fallback_multiway_limper_before_sb():
    def build(level):
        t, (btn, sb, bb) = new_table(3, [10, 10, 10], [None, level, BotLevel.ADVANCED])
        act(t, btn, PlayerAction.CALL)
        sb.hole_cards = cards_of('QJo')
        return t, sb
    same_as_advanced(build)


def test_three_handed_folded_to_sb_uses_chart():
    t, (btn, sb, bb) = new_table(3, [10, 10, 10], [None, BotLevel.EXPERT, BotLevel.ADVANCED])
    act(t, btn, PlayerAction.FOLD)
    sb.hole_cards = cards_of('AA')
    assert decide(t, sb) == (PlayerAction.ALL_IN, sb.chips)


def test_fallback_bb_facing_shove_with_dead_money():
    def build(level):
        t, (btn, sb, bb) = new_table(3, [10, 10, 10], [None, None, level])
        act(t, btn, PlayerAction.RAISE, 60)
        act(t, sb, PlayerAction.ALL_IN)
        act(t, btn, PlayerAction.FOLD)
        bb.hole_cards = cards_of('ATo')
        return t, bb
    same_as_advanced(build)


def test_fallback_bb_facing_shove_with_dead_money_in_pot_only():
    """Dead money that no live player's current bet shows (e.g. chips left by a departed player): the pot check
    alone must catch it."""
    def build(level):
        t, bb = hu_bb_vs_shove(level, 10, 'ATo')
        t.pot += BB
        return t, bb
    same_as_advanced(build)


def test_fallback_sb_above_switch_depth():
    def build(level):
        return hu_sb(level, 13, '97s')
    same_as_advanced(build)


def test_fallback_bb_facing_shove_above_25bb(tmp_path):
    # push/fold table only: a shipped heads-up preflop table (25 bb covers 30 bb) would answer this node instead
    shutil.copy(os.path.join(expert_tables.DATA_DIR, 'pushfold_hu.json'), tmp_path / 'pushfold_hu.json')

    def build(level):
        t, b = hu_bb_vs_shove(level, 30, 'AJo')
        b.expert_tables = expert_tables.ExpertTables(str(tmp_path))
        return t, b
    same_as_advanced(build)


def test_fallback_postflop():
    def build(level):
        t, (sb, bb) = new_table(2, [10, 10], [None, level])
        act(t, sb, PlayerAction.CALL)
        act(t, bb, PlayerAction.CHECK)
        with quiet():
            t.process_game_flow()
        assert t.game_stage == GameStage.FLOP
        return t, bb
    same_as_advanced(build)


def test_fallback_when_tables_missing_or_malformed(tmp_path):
    bad = tmp_path / 'bad'
    bad.mkdir()
    d = json.load(open(os.path.join(expert_tables.DATA_DIR, 'pushfold_hu.json'), encoding='utf-8'))
    d['sb_shove']['10.0'][0] = 1.5
    json.dump(d, open(bad / 'pushfold_hu.json', 'w', encoding='utf-8'))
    for data_dir in (tmp_path / 'empty', bad):
        def build(level, data_dir=data_dir):
            t, b = hu_sb(level, 10, 'AA')
            b.expert_tables = expert_tables.ExpertTables(str(data_dir))
            return t, b
        same_as_advanced(build)


# ---------- other variants: exactly ADVANCED ----------

def _run_log(variant, levels, stacks_bb, hands, seed, monkeypatch):
    log = []
    orig = Table._execute_action

    def wrapped(self, player, action, amount=0, strict=True):
        r = orig(self, player, action, amount, strict)
        log.append((self.game_stage.value, player.id, getattr(action, 'value', action), amount, r.get('amount')))
        return r

    monkeypatch = pytest.MonkeyPatch()      # its own patcher: undoing it must not undo the env fixture
    monkeypatch.setattr(Table, '_execute_action', wrapped)
    monkeypatch.setattr('time.sleep', lambda s: None)
    random.seed(seed)
    t = Table('v', 'v', BB // 2, BB, 6, 1000, variant=variant)
    bots = [Bot(f'b{i}', f'B{i}', 1000, lv) for i, lv in enumerate(levels)]
    with quiet():
        for b, s in zip(bots, stacks_bb):
            t.add_player(b)
            b.chips = s * BB
        for _ in range(hands):
            for b, s in zip(bots, stacks_bb):
                b.chips = s * BB           # reset depth so short-stack nodes keep coming up
            if not t.start_new_hand():
                break
            guard = 0
            while t.game_stage != GameStage.FINISHED and guard < 40:
                guard += 1
                t.process_bot_actions()
            t.game_stage = GameStage.WAITING
    monkeypatch.undo()
    return log


@pytest.mark.parametrize('variant', [Variant.SHORT_DECK, Variant.PLO, Variant.NLHE])
def test_other_variants_play_exactly_advanced(variant, monkeypatch):
    for lineup in ([BotLevel.EXPERT, BotLevel.ADVANCED], [BotLevel.EXPERT, BotLevel.INTERMEDIATE, BotLevel.BEGINNER]):
        stacks = [8, 10, 12][:len(lineup)]
        a = _run_log(variant, lineup, stacks, 30, 99, monkeypatch)
        b = _run_log(variant, [BotLevel.ADVANCED] + lineup[1:], stacks, 30, 99, monkeypatch)
        assert len(a) > 50
        if variant is Variant.NLHE:
            assert a != b          # the harness sees EXPERT's push/fold in NLHE: the comparison can fail
        else:
            assert a == b


def test_variant_guard_alone_short_deck_bot_at_a_blinds_node():
    """Short Deck has no small blind in this engine (ante + button blind), so the run above never reaches a
    push/fold node there. This puts a Short Deck bot on an NLHE-shaped SB node to test the variant guard itself."""
    def build(level):
        t, sb = hu_sb(level, 10, 'AKo')
        t.variant = Variant.SHORT_DECK          # the bot reads its variant from the game state
        return t, sb
    t1, b1 = build(BotLevel.EXPERT)
    t2, b2 = build(BotLevel.ADVANCED)
    assert decide(t1, b1) == decide(t2, b2)
    assert b1.expert_stats['pushfold_sb'] == 0
    # control: the same node in NLHE is a push/fold node (AKo shoves at 10 bb)
    t3, b3 = hu_sb(BotLevel.EXPERT, 10, 'AKo')
    assert decide(t3, b3)[0] == PlayerAction.ALL_IN and b3.expert_stats['pushfold_sb'] == 1


# ---------- legality ----------

STACKS = [x / 2 for x in range(2, 51)] + [30, 50, 100]


def test_every_action_is_legal_all_classes_and_stacks():
    count = 0
    for cls in expert_tables.CLASSES:
        for s in STACKS:
            for role in ('sb', 'bb_shove', 'bb_short_shove'):
                if role == 'sb':
                    t, b = hu_sb(BotLevel.EXPERT, s, cls)
                elif role == 'bb_shove':
                    t, b = hu_bb_vs_shove(BotLevel.EXPERT, s, cls)
                else:      # BB covers a shorter shove: the call is not all in
                    t, b = hu_bb_vs_shove(BotLevel.EXPERT, s + 3, cls, sb_stack=s)
                action, amount = decide(t, b, seed=count)
                assert_legal(t, b, action, amount)
                count += 1
    assert count == 169 * len(STACKS) * 3


def test_fallback_nodes_are_legal_all_classes():
    for cls in expert_tables.CLASSES:
        for s in (2, 6, 10, 20, 50):
            for role in (('limp',) if s < 6 else ('limp', 'raise')):
                t, (sb, bb) = new_table(2, [s, s], [None, BotLevel.EXPERT])
                if role == 'limp':
                    act(t, sb, PlayerAction.CALL)
                else:
                    act(t, sb, PlayerAction.RAISE, min(50, sb.chips + sb.current_bet - 1))
                bb.hole_cards = cards_of(cls)
                action, amount = decide(t, bb)
                assert_legal(t, bb, action, amount)


# ---------- loaders ----------

def _pushfold():
    with open(os.path.join(expert_tables.DATA_DIR, 'pushfold_hu.json'), encoding='utf-8') as f:
        return json.load(f)


@pytest.mark.parametrize('mutate', [
    lambda d: d.update(schema=2),
    lambda d: d['classes'].reverse(),
    lambda d: d['sb_shove'].pop('10.0'),
    lambda d: d['bb_call']['5.0'].pop(),
    lambda d: d['sb_shove']['10.0'].__setitem__(3, -0.1),
    lambda d: d['bb_call']['1.0'].__setitem__(3, 'x'),
    lambda d: d.update(blinds={'sb': 0.5, 'bb': 1.0, 'ante': 0.1}),
    lambda d: d['stacks_bb'].pop(),
])
def test_pushfold_loader_rejects_malformed(mutate):
    d = _pushfold()
    expert_tables.validate_pushfold(copy.deepcopy(d))
    mutate(d)
    with pytest.raises(ValueError):
        expert_tables.validate_pushfold(d)


def preflop_table(game, depth, nodes):
    return {'schema': 1, 'game': game, 'depth_bb': depth, 'blinds': {'sb': 0.5, 'bb': 1.0, 'ante': 0},
            'classes': list(expert_tables.CLASSES), 'nodes': nodes, 'meta': {}}


def node(actions, row):
    return {'actions': actions, 'probs': [list(row) for _ in range(169)]}


def hu_tables(tmp_path, nodes, depth=50):
    path = tmp_path / f'preflop_hu_{depth}bb.json'
    json.dump(preflop_table('hu', depth, nodes), open(path, 'w', encoding='utf-8'))
    shutil.copy(os.path.join(expert_tables.DATA_DIR, 'pushfold_hu.json'), tmp_path / 'pushfold_hu.json')
    return expert_tables.ExpertTables(str(tmp_path))


@pytest.mark.parametrize('mutate', [
    lambda d: d.update(schema=0),
    lambda d: d.update(depth_bb=100),
    lambda d: d['classes'].pop(),
    lambda d: d['nodes'].update({'XX:open': d['nodes']['SB:open']}),
    lambda d: d['nodes'].update({'SB:limp': d['nodes']['SB:open']}),
    lambda d: d['nodes']['SB:open'].update(actions=['fold', 'bet_3']),
    lambda d: d['nodes']['SB:open']['probs'].pop(),
    lambda d: d['nodes']['SB:open']['probs'][0].__setitem__(0, 0.5),
    lambda d: d['nodes']['SB:open']['probs'][7].pop(),
])
def test_preflop_loader_rejects_malformed(mutate):
    d = preflop_table('hu', 50, {'SB:open': node(['fold', 'call', 'raise_2.5'], [0, 0, 1])})
    expert_tables.validate_preflop(copy.deepcopy(d), 'hu', 50)
    mutate(d)
    with pytest.raises(ValueError):
        expert_tables.validate_preflop(d, 'hu', 50)


def test_malformed_preflop_file_falls_back(tmp_path):
    tables = hu_tables(tmp_path, {'SB:open': node(['fold', 'call', 'raise_2.5'], [0, 0.5, 0.4])})

    def build(level):
        t, b = hu_sb(level, 50, 'AA')
        b.expert_tables = tables
        return t, b
    same_as_advanced(build)


# ---------- a synthetic preflop table is followed ----------

def test_preflop_table_heads_up_nodes(tmp_path):
    tables = hu_tables(tmp_path, {
        'SB:open': node(['fold', 'call', 'raise_2.5', 'allin'], [0, 0, 1, 0]),
        'BB:vs_SB_open_2.5': node(['fold', 'call', 'raise_8'], [0, 0, 1]),
        'SB:vs_BB_3bet_8': node(['fold', 'call', 'raise_20', 'allin'], [0, 0, 1, 0]),
        'BB:vs_SB_4bet_20': node(['fold', 'call', 'allin'], [0, 1, 0]),
    })
    t, (sb, bb) = new_table(2, [50, 50], [BotLevel.EXPERT, BotLevel.EXPERT])
    sb.expert_tables = bb.expert_tables = tables
    sb.hole_cards, bb.hole_cards = cards_of('AKo'), cards_of('QQ')
    steps = []
    for p in (sb, bb, sb, bb):
        d = decide(t, p)
        steps.append(d)
        assert_legal(t, p, *d)
    assert steps == [(PlayerAction.RAISE, 50), (PlayerAction.RAISE, 160), (PlayerAction.RAISE, 400),
                     (PlayerAction.CALL, 240)]
    assert sb.expert_stats['preflop_table'] == 2 and bb.expert_stats['preflop_table'] == 2


def test_preflop_table_size_snapping_and_depth_window(tmp_path):
    tables = hu_tables(tmp_path, {'BB:vs_SB_open_2.5': node(['fold', 'call', 'raise_8'], [0, 1, 0])})
    for open_to, uses_table in ((60, True), (100, False)):     # 3 bb snaps to 2.5 (x1.2); 5 bb does not (x2)
        t, (sb, bb) = new_table(2, [50, 50], [None, BotLevel.EXPERT])
        bb.expert_tables = tables
        act(t, sb, PlayerAction.RAISE, open_to)
        bb.hole_cards = cards_of('72o')
        d = decide(t, bb)
        assert (bb.expert_stats['preflop_table'] == 1) == uses_table
        if uses_table:
            assert d == (PlayerAction.CALL, open_to - BB)
    # 20 bb is outside the 50 bb table's depth window (factor 1.5): ADVANCED
    t, (sb, bb) = new_table(2, [20, 20], [None, BotLevel.EXPERT])
    bb.expert_tables = tables
    act(t, sb, PlayerAction.RAISE, 50)
    decide(t, bb)
    assert bb.expert_stats['preflop_table'] == 0 and bb.expert_stats['advanced'] == 1


def test_preflop_table_six_max(tmp_path):
    path = tmp_path / 'preflop_6max_50bb.json'
    json.dump(preflop_table('6max', 50, {
        'UTG:open': node(['fold', 'call', 'raise_2.5'], [0, 0, 1]),
        'BTN:vs_UTG_open_2.5': node(['fold', 'call', 'raise_8'], [0, 0, 1]),
    }), open(path, 'w', encoding='utf-8'))
    tables = expert_tables.ExpertTables(str(tmp_path))
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    for p in ps:
        p.expert_tables = tables
    btn, utg, hj, co = ps[0], ps[3], ps[4], ps[5]
    d = decide(t, utg)
    assert d == (PlayerAction.RAISE, 50)
    assert_legal(t, utg, *d)
    act(t, hj, PlayerAction.FOLD)
    act(t, co, PlayerAction.FOLD)
    d = decide(t, btn)
    assert d == (PlayerAction.RAISE, 160)
    assert_legal(t, btn, *d)


def test_preflop_table_actions_legal_all_classes(tmp_path):
    rng = random.Random(3)
    nodes = {}
    for key, actions in (('SB:open', ['fold', 'call', 'raise_2.5', 'raise_3', 'allin']),
                         ('BB:vs_SB_open_2.5', ['fold', 'call', 'raise_8', 'allin'])):
        probs = []
        for _ in range(169):
            w = [rng.random() for _ in actions]
            probs.append([x / sum(w) for x in w])
        nodes[key] = {'actions': actions, 'probs': probs}
    tables = hu_tables(tmp_path, nodes)
    for cls in expert_tables.CLASSES:
        for s in (40, 50, 70):
            t, (sb, bb) = new_table(2, [s, s], [BotLevel.EXPERT, None])
            sb.expert_tables = tables
            sb.hole_cards = cards_of(cls)
            assert_legal(t, sb, *decide(t, sb))
            t, (sb, bb) = new_table(2, [s, s], [None, BotLevel.EXPERT])
            bb.expert_tables = tables
            act(t, sb, PlayerAction.RAISE, 50)
            bb.hole_cards = cards_of(cls)
            assert_legal(t, bb, *decide(t, bb))


def test_preflop_table_size_below_minimum_is_lifted(tmp_path):
    """A table size below the legal minimum raise becomes the minimum raise, never an illegal amount."""
    one = [[1.0] for _ in range(169)]
    tables = hu_tables(tmp_path, {'SB:open': {'actions': ['raise_1.5'], 'probs': one},
                                  'BB:vs_SB_open_2.5': {'actions': ['raise_3'], 'probs': one}})
    t, (sb, bb) = new_table(2, [50, 50], [BotLevel.EXPERT, None])
    sb.expert_tables = tables
    d = decide(t, sb)
    assert d == (PlayerAction.RAISE, 2 * BB) and sb.expert_stats['preflop_table'] == 1
    assert_legal(t, sb, *d)
    t, (sb, bb) = new_table(2, [50, 50], [None, BotLevel.EXPERT])
    bb.expert_tables = tables
    act(t, sb, PlayerAction.RAISE, 50)
    d = decide(t, bb)
    assert d == (PlayerAction.RAISE, 80) and bb.expert_stats['preflop_table'] == 1
    assert_legal(t, bb, *d)


def test_permutation_remaps_classes():
    perm = expert_tables.permutation(1)
    pt = expert_tables.ExpertTables(permutation=perm)
    for i in (0, 50, 168):
        assert pt.sb_shove(10.0, i) == TABLE.sb_shove(10.0, perm[i])
    assert sum(pt.sb_shove(10.0, i) != TABLE.sb_shove(10.0, i) for i in range(169)) > 30
