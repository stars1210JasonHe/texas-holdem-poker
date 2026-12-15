"""Client state contract (poker_engine/state_contract.py), engine side.

1. The validator: a hand-written valid state passes, and each planted defect is reported (negative controls).
2. Every view the Hold'em engine produces (each seat and a spectator, every street, NLHE / Short Deck / PLO)
   validates, and agrees with the legacy keys it sits beside.
3. Card visibility, judged against the engine's real cards (not against the contract's own 'shown' flag): a view
   for player X, or for a spectator, carries no face-down card of anyone else, except the cards shown at a real
   showdown. Checked preflop, after the flop, after a fold win, and after a showdown in which one player had folded.
   The whole get_table_state payload is scanned, not only the 'state' key.
4. legal_actions agrees with the engine: at every decision point of seeded bot games, each listed action is
   accepted by Table._execute_action(strict=True) at its bounds and the values just outside them are refused,
   and each action type that is not listed is refused (one documented exception: a raise that cannot exceed a
   call is accepted by the engine as an all-in call, and all_in is listed for it).
5. The family registry: every current variant is Hold'em and is played by Table; other families are refused.
"""
import contextlib
import copy
import io
import os
import random
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.player import Player, PlayerAction as A, PlayerStatus  # noqa: E402
from poker_engine.table import Table, GameStage  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402
from poker_engine import state_contract as sc  # noqa: E402

VARIANTS = [Variant.NLHE, Variant.SHORT_DECK, Variant.PLO]
IDS = [v.name for v in VARIANTS]


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def make(variant, n=3, chips=1000):
    t = Table('t', 't', 10, 20, 9, 1000, variant=variant)
    ps = [Player(f'p{i}', f'P{i}', chips) for i in range(n)]
    for p in ps:
        quiet(t.add_player, p)
    assert quiet(t.start_new_hand)
    return t, ps


def card_key(c):
    return (c['suit'], c['value'])


def found_cards(obj, path='$'):
    """Every card dict anywhere in a payload: (path, key)."""
    out = []
    if isinstance(obj, dict):
        if set(obj) >= {'suit', 'rank', 'value'}:
            out.append((path, card_key(obj)))
        for k, v in obj.items():
            out += found_cards(v, f'{path}.{k}')
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            out += found_cards(v, f'{path}[{i}]')
    return out


def truth(t):
    """The engine's real cards: who holds what, and the board."""
    holes = {p.id: {(c.suit.value, c.rank.numeric_value) for c in p.hole_cards} for p in t.players}
    board = {(c.suit.value, c.rank.numeric_value) for c in t.community_cards}
    return holes, board


def leaks(payload, t, viewer, shown_ids=()):
    """Cards in the payload that the viewer may not see: another seat's hole card that was not shown,
    or a card that is neither on the board nor in anyone's hand (a deck card)."""
    holes, board = truth(t)
    bad = []
    for path, key in found_cards(payload):
        if key in board or (viewer and key in holes.get(viewer, ())):
            continue
        owner = next((pid for pid, h in holes.items() if key in h), None)
        if owner is not None and owner in shown_ids:
            continue
        bad.append((path, key, owner))
    return bad


def views(t):
    return [p.id for p in t.players] + [None]


# ---------------------------------------------------------------- 1. validator

def _valid_state():
    c = lambda s, v: {'suit': s, 'rank': sc.RANK_SYMBOLS[v], 'value': v}
    seat = lambda pid, down, shown=False: {
        'id': pid, 'nickname': pid, 'chips': 100, 'status': 'playing', 'player_id': pid, 'seat': 0,
        'up_cards': [], 'down_cards': down, 'down_count': 2, 'draw_count': None, 'shown': shown}
    return {
        'schema_version': 1, 'family': 'holdem', 'variant': 'nlhe', 'hand_number': 1,
        'street': {'index': 2, 'name': 'flop'}, 'board': [c('♥', 2), c('♥', 3), c('♥', 4)],
        'pot': 40, 'current_bet': 0, 'to_act': 'a',
        'legal_actions': [{'type': 'fold'}, {'type': 'check'}, {'type': 'bet', 'min': 20, 'max': 100},
                          {'type': 'all_in', 'amount': 100}],
        'viewer': 'a', 'seats': [seat('a', [c('♠', 14), c('♠', 13)]), seat('b', None)],
    }


def test_validator_accepts_a_valid_state():
    assert sc.validate_state(_valid_state()) == []


@pytest.mark.parametrize('defect', [
    'other_down_cards', 'street_index', 'unknown_family', 'board_in_stud', 'action_type', 'min_above_max',
    'duplicate_card', 'missing_key', 'legal_without_actor', 'viewer_not_seated', 'draw_count_in_holdem',
    'bad_card', 'schema_version'])
def test_validator_reports_each_planted_defect(defect):
    s = _valid_state()
    if defect == 'other_down_cards':      # b's cards in a's view, no showdown
        s['seats'][1]['down_cards'] = [{'suit': '♦', 'rank': '9', 'value': 9}, {'suit': '♦', 'rank': '8', 'value': 8}]
    elif defect == 'street_index':
        s['street'] = {'index': 3, 'name': 'flop'}
    elif defect == 'unknown_family':
        s['family'] = 'lowball'
    elif defect == 'board_in_stud':
        s['family'] = 'stud'
        s['street'] = sc.street('stud', 'third_street')
    elif defect == 'action_type':
        s['legal_actions'].append({'type': 'draw', 'min': 0, 'max': 5})
    elif defect == 'min_above_max':
        s['legal_actions'][2] = {'type': 'bet', 'min': 120, 'max': 100}
    elif defect == 'duplicate_card':
        s['seats'][0]['down_cards'][0] = dict(s['board'][0])
    elif defect == 'missing_key':
        del s['legal_actions']
    elif defect == 'legal_without_actor':
        s['to_act'] = None
    elif defect == 'viewer_not_seated':
        s['viewer'] = 'zz'
    elif defect == 'draw_count_in_holdem':
        s['seats'][0]['draw_count'] = 1
    elif defect == 'bad_card':
        s['board'][0] = {'suit': '♥', 'rank': 'A', 'value': 2}
    elif defect == 'schema_version':
        s['schema_version'] = 2
    errs = sc.validate_state(s)
    assert errs, defect


def test_validator_allows_shown_cards_of_others():
    s = _valid_state()
    s['seats'][1]['down_cards'] = [{'suit': '♦', 'rank': '9', 'value': 9}, {'suit': '♦', 'rank': '8', 'value': 8}]
    s['seats'][1]['shown'] = True
    assert sc.validate_state(s) == []


# ---------------------------------------------------------------- 2. shape of every view

def _check_views(t):
    for viewer in views(t):
        full = t.get_table_state(viewer)
        st = full['state']
        assert sc.validate_state(st) == [], (viewer, sc.validate_state(st))
        assert st['schema_version'] == 1 and st['family'] == 'holdem'
        assert st['variant'] == t.variant.name
        assert st['street']['name'] == full['game_stage']
        assert st['board'] == full['community_cards']
        assert st['viewer'] == viewer
        assert [s['player_id'] for s in st['seats']] == [p['id'] for p in full['players']]
        assert st['to_act'] == full['current_player_id']
        assert (st['pot'], st['current_bet'], st['hand_number']) == (full['pot'], full['current_bet'],
                                                                     full['hand_number'])
        for seat, legacy in zip(st['seats'], full['players']):
            for k, v in legacy.items():
                if k != 'hole_cards':
                    assert seat[k] == v, (k, seat[k], v)
            assert seat['up_cards'] == [] and seat['draw_count'] is None
            if seat['player_id'] == viewer:
                assert seat['down_cards'] == legacy['hole_cards']


@pytest.mark.parametrize('variant', VARIANTS, ids=IDS)
def test_every_view_validates_on_every_street(variant):
    t, ps = make(variant, 3)
    _check_views(t)
    seen = {t.game_stage}
    while t.game_stage != GameStage.FINISHED:
        p = t.get_current_player()
        legal = {a['type'] for a in t.get_table_state(p.id)['state']['legal_actions']}
        r = quiet(t.process_player_action, p.id, A.CHECK if 'check' in legal else A.CALL, 0)
        assert r['success'], r
        _check_views(t)
        seen.add(t.game_stage)
    assert {GameStage.PRE_FLOP, GameStage.FLOP, GameStage.TURN, GameStage.RIVER, GameStage.FINISHED} <= seen


# ---------------------------------------------------------------- 3. card visibility

def _assert_no_leak(t, shown_ids=()):
    for viewer in views(t):
        payload = t.get_table_state(viewer)
        bad = leaks(payload, t, viewer, shown_ids)
        assert not bad, f'viewer {viewer} sees {bad}'


def _play_to(t, stage):
    while t.game_stage != stage and t.game_stage != GameStage.FINISHED:
        p = t.get_current_player()
        owe = t.current_bet - p.current_bet      # engine values: this helper must not depend on the contract
        assert quiet(t.process_player_action, p.id, A.CHECK if owe == 0 else A.CALL, 0)['success']


@pytest.mark.parametrize('variant', VARIANTS, ids=IDS)
def test_preflop_and_flop_views_hide_other_hole_cards(variant):
    t, ps = make(variant, 4)
    _assert_no_leak(t)
    _play_to(t, GameStage.FLOP)
    assert t.game_stage == GameStage.FLOP and len(t.community_cards) == 3
    _assert_no_leak(t)


@pytest.mark.parametrize('variant', VARIANTS, ids=IDS)
def test_fold_win_shows_nobody_s_cards(variant):
    t, ps = make(variant, 3)
    _play_to(t, GameStage.FLOP)
    while t.game_stage != GameStage.FINISHED:
        p = t.get_current_player()
        # the first player to act bets, everyone else folds
        if t.current_bet == 0:
            assert quiet(t.process_player_action, p.id, A.BET, t.min_bet())['success']
        else:
            assert quiet(t.process_player_action, p.id, A.FOLD, 0)['success']
    winner = [p for p in ps if p.status != PlayerStatus.FOLDED]
    assert len(winner) == 1 and len(winner[0].hole_cards) == variant.hole_cards
    _assert_no_leak(t)                      # the winner's unshown cards stay private
    for viewer in views(t):
        seat = next(s for s in t.get_table_state(viewer)['state']['seats'] if s['player_id'] == winner[0].id)
        assert seat['shown'] is False
        assert (seat['down_cards'] is not None) == (viewer == winner[0].id)


@pytest.mark.parametrize('variant', VARIANTS, ids=IDS)
def test_showdown_shows_contenders_only(variant):
    t, ps = make(variant, 3)
    folder = t.get_current_player()
    assert quiet(t.process_player_action, folder.id, A.FOLD, 0)['success']
    _play_to(t, GameStage.FINISHED)
    contenders = [p for p in ps if p.status != PlayerStatus.FOLDED]
    assert len(contenders) == 2
    shown = {p.id for p in contenders}
    _assert_no_leak(t, shown_ids=shown)     # the folded player's cards stay private
    # positive control: without the showdown allowance the same scan does see the shown cards
    assert leaks(t.get_table_state(None), t, None), 'scanner saw no shown cards at a showdown'
    for viewer in views(t):
        st = t.get_table_state(viewer)['state']
        for seat in st['seats']:
            if seat['player_id'] in shown:
                assert seat['shown'] is True
                assert len(seat['down_cards']) == variant.hole_cards
            elif seat['player_id'] != viewer:
                assert seat['shown'] is False and seat['down_cards'] is None
    # the next hand starts with nothing shown
    t.game_stage = GameStage.WAITING
    assert quiet(t.start_new_hand)
    _assert_no_leak(t)


def test_scanner_flags_a_planted_leak():
    """Known-positive for the scan itself: a payload carrying everyone's hole cards must be flagged."""
    t, ps = make(Variant.NLHE, 3)
    payload = t.get_table_state(ps[0].id)
    payload['planted'] = [p.to_dict(include_hole_cards=True) for p in ps]
    bad = leaks(payload, t, ps[0].id)
    assert {owner for _, _, owner in bad} == {ps[1].id, ps[2].id}


def test_down_count_counts_live_cards():
    t, ps = make(Variant.PLO, 3)
    folder = t.get_current_player()
    quiet(t.process_player_action, folder.id, A.FOLD, 0)
    st = t.get_table_state(None)['state']
    counts = {s['player_id']: s['down_count'] for s in st['seats']}
    assert counts[folder.id] == 0
    assert all(counts[p.id] == 4 for p in ps if p is not folder)


# ---------------------------------------------------------------- 4. legal_actions vs the engine

def _probe(t, player, action, amount):
    """Run one strict action on a copy of the table: (accepted, player chips left after)."""
    tc = copy.deepcopy(t)
    pc = tc.get_player(player.id)
    with contextlib.redirect_stdout(io.StringIO()):
        r = tc._execute_action(pc, action, amount, strict=True)
    return bool(r.get('success')), pc.chips


def _check_legal(t, player, cover):
    st = t.get_table_state()['state']
    assert st['to_act'] == player.id
    legal = {a['type']: a for a in st['legal_actions']}
    max_to = player.current_bet + player.chips
    owe = t.current_bet - player.current_bet
    problems = []

    def expect(action, amount, ok, why):
        got, _ = _probe(t, player, action, amount)
        if got != ok:
            problems.append(f'{why}: {action.value} {amount} engine={got} expected={ok} legal={st["legal_actions"]}')

    expect(A.FOLD, 0, 'fold' in legal, 'fold')
    expect(A.CHECK, 0, 'check' in legal, 'check')
    expect(A.CALL, 0, 'call' in legal, 'call')
    if 'call' in legal:
        assert legal['call']['amount'] == owe
        if player.chips <= owe:
            cover['call_all_in'] += 1
    for kind, action in (('bet', A.BET), ('raise', A.RAISE)):
        if kind in legal:
            lo, hi = legal[kind]['min'], legal[kind]['max']
            assert hi <= max_to
            for amt in {lo, hi, (lo + hi) // 2}:
                expect(action, amt, True, f'{kind} in range')
            expect(action, lo - 1, False, f'{kind} below min')
            if t.is_pot_limit and hi < max_to:
                cover['pl_cap_binding'] += 1
                expect(action, hi + 1, False, f'{kind} above pot limit')
            if not t.is_pot_limit:
                assert hi == max_to
            if lo == hi == max_to:
                cover['all_in_for_less'] += 1
        else:
            candidates = {t.min_bet(), t.min_raise_to(), max_to}
            if kind == 'raise' and t.current_bet > 0 and max_to <= t.current_bet:
                # documented exception: the engine takes it as an all-in call
                cover['raise_is_all_in_call'] += 1
                assert 'all_in' in legal
                continue
            if kind == 'raise' and t.current_bet > 0:
                cover['raise_closed'] += 1
            for amt in candidates:
                expect(action, amt, False, f'{kind} not listed')
    ok, chips_after = _probe(t, player, A.ALL_IN, 0)
    if 'all_in' in legal:
        assert legal['all_in']['amount'] == max_to
        if not (ok and chips_after == 0):
            problems.append(f'all_in listed but engine accepted={ok} chips_after={chips_after}')
    elif not t.is_pot_limit:
        # no limit lists all in unless it would be a raise the player may not make (acted, then faced only
        # incomplete all-in raises); the engine must refuse it there
        assert 'raise' not in legal and max_to > t.current_bet and not t.betting_reopened_for(player), legal
        cover['all_in_closed'] += 1
        if ok:
            problems.append('all_in not listed (betting not reopened) but the engine accepted it')
    else:
        cover['all_in_capped'] += 1
        if ok and chips_after == 0:
            problems.append('all_in not listed but the engine put every chip in')
    assert not problems, problems
    cover['decisions'] += 1


@pytest.mark.parametrize('variant', VARIANTS, ids=IDS)
def test_legal_actions_match_the_engine(variant):
    state = random.getstate()
    real_sleep = time.sleep
    time.sleep = lambda s: None
    cover = dict.fromkeys(['decisions', 'call_all_in', 'pl_cap_binding', 'all_in_for_less', 'raise_closed',
                           'raise_is_all_in_call', 'all_in_capped', 'all_in_closed'], 0)
    try:
        for g in range(20):
            random.seed(7000 + g)
            t = Table('t', 't', 10, 20, 9, 1000, variant=variant)
            bots = [Bot(f'b{i}', f'B{i}', 1000, random.choice(list(BotLevel))) for i in range(random.randint(2, 6))]
            for b in bots:
                quiet(t.add_player, b)
                b.chips = random.choice([25, 60, 150, 400, 1000])
            for h in range(4):
                if not quiet(t.start_new_hand):
                    break
                guard = 0
                while t.game_stage != GameStage.FINISHED and guard < 200:
                    guard += 1
                    p = t.get_current_player()
                    if p is None:
                        quiet(t.process_game_flow)
                        continue
                    _check_legal(t, p, cover)
                    act = quiet(p.decide_action, t._bot_game_state(p))
                    quiet(t._execute_action, p, act[0], act[1], strict=False)
                    quiet(t.process_game_flow)
                    if t.get_table_state()['state']['to_act'] is None:
                        assert t.get_table_state()['state']['legal_actions'] == []
                if t.game_stage != GameStage.FINISHED:
                    break
                t.game_stage = GameStage.WAITING
    finally:
        time.sleep = real_sleep
        random.setstate(state)
    print(variant.name, cover)
    assert cover['decisions'] > 300, cover
    # the instrument reached the cells where a mistake would hide
    for cell in ('call_all_in', 'all_in_for_less', 'raise_closed', 'raise_is_all_in_call'):
        assert cover[cell] > 0, (cell, cover)
    if variant.betting == 'pot_limit':
        assert cover['pl_cap_binding'] > 0 and cover['all_in_capped'] > 0, cover
    else:
        assert cover['all_in_capped'] == 0 and cover['all_in_closed'] > 0, cover


# ---------------------------------------------------------------- 5. family registry

def test_every_current_variant_is_holdem_and_played_by_table():
    from poker_engine import families
    for v in VARIANTS:
        assert v.family == 'holdem'
        assert families.engine_for(v) is Table


def test_other_families_are_refused_until_registered():
    from poker_engine import families
    for fam in ('stud', 'draw'):
        with pytest.raises(NotImplementedError):
            families.engine_class(fam)
    with pytest.raises(ValueError):
        families.engine_class('lowball')
