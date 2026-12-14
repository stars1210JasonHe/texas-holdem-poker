"""Mode A: single-table sit-and-go (poker_engine/tournament.py).

The full-run test plays a seeded 6-bot sit-and-go to one winner and checks, every hand:
chips conserved; hand finished within MAX_ACTIONS actions (freeze definition, plan Gate 1/2);
the blinds actually posted match the level for that tournament hand; heads-up hands use heads-up
blind rules. At the end: one winner, finishing order == bust order as observed by THIS test
(independently of the tournament's own bookkeeping), standings 1st..6th.
"""
import contextlib, io, random, time

import pytest

from poker_engine.table import Table, GameStage
from poker_engine.bot import Bot, BotLevel
from poker_engine.player import Player, PlayerStatus
from poker_engine.tournament import (Tournament, default_schedule, parse_schedule, payout_percentages)

MAX_ACTIONS = 200
STACK = 1000
HANDS_PER_LEVEL = 4
SCHEDULE = [(10, 20), (15, 30), (25, 50), (50, 100), (75, 150), (100, 200), (150, 300), (200, 400),
            (300, 600), (500, 1000)]


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def make_sng(n, levels, stack=STACK, schedule=SCHEDULE, hpl=HANDS_PER_LEVEL):
    t = Table('sng', 'sng', schedule[0][0], schedule[0][1], max_players=9, initial_chips=stack,
              tournament=Tournament(stack, schedule, hpl))
    bots = [Bot(f'b{i}', f'B{i}', stack, levels[i % len(levels)]) for i in range(n)]
    for b in bots:
        quiet(t.add_player, b)
    return t, bots


def play_hand(t):
    """Play one bot-only hand; returns the number of actions it took (raises on freeze)."""
    actions = [0]
    orig = t._execute_action

    def counting(player, action, amount=0, strict=True):
        actions[0] += 1
        return orig(player, action, amount, strict)
    t._execute_action = counting  # instance attribute: does not leak into other tests
    try:
        guard = 0
        while t.game_stage != GameStage.FINISHED:
            guard += 1
            assert guard <= MAX_ACTIONS and actions[0] <= MAX_ACTIONS, \
                f'freeze: hand {t.hand_number} not finished after {actions[0]} actions / {guard} loops'
            quiet(t.process_bot_actions)
    finally:
        del t._execute_action
    # one process_bot_actions() call can play a whole hand, so the count is checked again after the loop
    assert actions[0] <= MAX_ACTIONS, f'freeze: hand {t.hand_number} took {actions[0]} actions'
    return actions[0]


def expected_bb(tournament_hand):
    # written out from the definition "level k = hands (k-1)*N+1 .. k*N; last level stays"
    level = (tournament_hand - 1) // HANDS_PER_LEVEL
    return SCHEDULE[min(level, len(SCHEDULE) - 1)][1]


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', lambda s: None)


# Seeds chosen on the merged tree (after the 6b512da action-order fix): 35 = 1 same-hand double bust and 3
# heads-up hands at raised levels; 12 = 16 heads-up hands. Same-hand busts are rare in bot play and depend on
# the seed, so the deterministic case is test_double_bust_through_real_settlement; here they are only counted.
@pytest.mark.parametrize('seed,min_multi_bust', [(35, 0), (12, 0)])
def test_full_sng_six_bots(no_sleep, seed, min_multi_bust):
    random.seed(seed)
    levels = [BotLevel.BEGINNER, BotLevel.INTERMEDIATE, BotLevel.ADVANCED]
    t, bots = make_sng(6, levels)
    total = 6 * STACK
    observed_busts = []          # bust order as this test sees it
    hu_hands = hu_raised_level = double_busts = total_actions = 0
    seen_levels = set()
    for hand in range(1, 501):
        alive_before = {b.id: b.chips for b in bots if b.chips > 0}
        if len(alive_before) < 2:
            break
        assert quiet(t.start_new_hand), f'hand {hand} did not start with {len(alive_before)} players alive'
        tn = t.tournament.hands_played
        assert tn == hand
        # blinds for this hand: attribute AND what was actually posted
        assert t.big_blind == expected_bb(hand), (hand, t.big_blind)
        sb_p = next(p for p in bots if p.is_small_blind)
        bb_p = next(p for p in bots if p.is_big_blind)
        assert bb_p.current_bet == min(t.big_blind, alive_before[bb_p.id])
        assert sb_p.current_bet == min(t.small_blind, alive_before[sb_p.id])
        seen_levels.add(t.tournament.level_index_for_hand(hand))
        dealt = [p for p in bots if p.status in (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)]
        assert {p.id for p in dealt} == set(alive_before), 'busted player dealt in / live player skipped'
        if len(dealt) == 2:
            hu_hands += 1
            dealer = next(p for p in bots if p.is_dealer)
            assert dealer is sb_p, 'heads-up: dealer must post the small blind'
            if dealer.chips > 0 and bb_p.chips > 0:   # nobody all-in from posting a blind
                assert t.get_current_player() is dealer, 'heads-up: dealer (small blind) acts first preflop'
            if t.big_blind > SCHEDULE[0][1]:
                hu_raised_level += 1
        total_actions += play_hand(t)
        assert sum(b.chips for b in bots) == total, f'chips not conserved in hand {hand}'
        busted = [pid for pid in alive_before if next(b for b in bots if b.id == pid).chips == 0]
        if len(busted) > 1:
            double_busts += 1
        # lower start-of-hand stack busts first; equal: later seat first (rule stated in tournament.py)
        seat = {b.id: i for i, b in enumerate(bots)}
        busted.sort(key=lambda pid: (alive_before[pid], -seat[pid]))
        observed_busts += busted
        t.game_stage = GameStage.WAITING
    alive = [b for b in bots if b.chips > 0]
    assert len(alive) == 1, f'no single winner after {t.tournament.hands_played} hands'
    assert alive[0].chips == total
    tour = t.tournament
    assert tour.finished and tour.winner['id'] == alive[0].id
    assert [b['id'] for b in tour.bust_order] == observed_busts
    st = tour.standings()
    assert [r['place'] for r in st] == [1, 2, 3, 4, 5, 6]
    assert [r['id'] for r in st] == [alive[0].id] + observed_busts[::-1]
    assert [r['payout_pct'] for r in st] == [50, 30, 20, 0, 0, 0]
    # no further hand once the tournament is over
    assert quiet(t.start_new_hand) is False
    # the run must actually exercise the edge case "blinds rising while seats shrink"
    assert len(seen_levels) >= 3, seen_levels
    assert hu_hands >= 1 and hu_raised_level >= 1, (hu_hands, hu_raised_level)
    assert double_busts >= min_multi_bust, double_busts
    assert total_actions >= tour.hands_played, f'action counter saw only {total_actions} actions'
    print(f'seed {seed}: {tour.hands_played} hands, levels {sorted(seen_levels)}, heads-up hands {hu_hands} '
          f'(at raised level {hu_raised_level}), multi-bust hands {double_busts}')


def _four_player_table():
    t = Table('t', 't', 10, 20, max_players=9, initial_chips=STACK,
              tournament=Tournament(STACK, [(10, 20), (20, 40)], 2))
    ps = [Player(f'p{i}', f'P{i}', STACK) for i in range(4)]
    for p in ps:
        quiet(t.add_player, p)
    return t, ps


def test_starting_stacks_enforced_equal():
    t, ps = _four_player_table()
    for p, c in zip(ps, (100, 300, 2600, 1000)):
        p.chips = c
    assert quiet(t.start_new_hand)
    assert [p.chips + p.current_bet for p in ps] == [STACK] * 4


def test_same_hand_bust_bigger_start_finishes_higher():
    t, (a, b, c, d) = _four_player_table()
    assert quiet(t.start_new_hand)
    # settle by hand: a (started with 100) and b (started with 300) both bust in this hand
    t.tournament._hand_start_chips = {a.id: 100, b.id: 300, c.id: 2600, d.id: 1000}
    a.chips, b.chips, c.chips, d.chips = 0, 0, 3000, 1000
    out = t.tournament.after_hand(t)
    assert [r['id'] for r in out] == [a.id, b.id]          # a busts first -> 4th, b -> 3rd
    assert not t.tournament.finished
    d.chips, c.chips = 0, 4000
    t.tournament.after_hand(t)
    st = t.tournament.standings()
    assert [(r['place'], r['id']) for r in st] == [(1, c.id), (2, d.id), (3, b.id), (4, a.id)]


def test_same_hand_bust_equal_stacks_earlier_seat_higher():
    t, (a, b, c, d) = _four_player_table()
    assert quiet(t.start_new_hand)
    t.tournament._hand_start_chips = {p.id: 500 for p in (a, b, c, d)}
    c.chips = 4000
    a.chips = b.chips = d.chips = 0
    out = t.tournament.after_hand(t)
    # equal start: later seat busts first -> d, then b, then a; a finishes 2nd
    assert [r['id'] for r in out] == [d.id, b.id, a.id]
    assert t.tournament.finished and t.tournament.winner['id'] == c.id


def test_levels_and_schedule_helpers():
    tour = Tournament(1000, SCHEDULE, 10)
    assert [tour.blinds_for_hand(h)[1] for h in (1, 10, 11, 20, 21, 95, 1000)] == [20, 20, 30, 30, 50, 1000, 1000]
    sched = default_schedule(10, 20)
    assert sched[0] == (10, 20) and sched[1] == (15, 30) and sched[2] == (20, 40)
    assert all(x[1] <= y[1] for x, y in zip(sched, sched[1:]))
    assert parse_schedule('10/20, 15/30;25/50') == [(10, 20), (15, 30), (25, 50)]
    for bad in ('', '20/10', '10/20, 5/10', '10-20'):
        with pytest.raises(ValueError):
            parse_schedule(bad)
    assert payout_percentages(2) == [100] and payout_percentages(6) == [50, 30, 20]


def test_tournament_refuses_ante():
    with pytest.raises(ValueError):
        Table('t', 't', 10, 20, game_mode='ante', tournament=Tournament(1000, SCHEDULE, 10))


def test_sng_room_via_socket_path():
    """Human + 1 bot sit-and-go through app.py's socket handlers (create_table with tournament=True)."""
    from test_mode_headsup import run_driver
    out = run_driver('sng')
    assert out['room_created'] is True and out['tournament'] is True
    # add_bot while the tournament runs is refused by the tournament guard (a seat was free)
    assert out['errors'] == ['锦标赛已开始，不能再加入']
    assert out['seated_after'] == 2
    sched = [(10, 20), (20, 40), (50, 100), (100, 200), (250, 500)]   # socket_driver.SNG_SCHEDULE
    for hand_no, sb, bb in out['blinds_seen']:
        assert (sb, bb) == sched[min((hand_no - 1) // 2, len(sched) - 1)], (hand_no, sb, bb)
    assert len({bb for _, _, bb in out['blinds_seen']}) >= 2, 'level never advanced'
    assert out['chips_total'] == 2 * 500
    go = out['game_over']
    assert go['tournament'] is True
    assert [r['place'] for r in go['standings']] == [1, 2]
    assert go['standings'][0]['chips'] == 1000 and go['standings'][1]['chips'] == 0
    assert go['champion'] == go['standings'][0]['nickname']
    ts = out['tournament_state']
    assert ts['finished'] and len(ts['bust_order']) == 1
    assert ts['bust_order'][0]['nickname'] == go['standings'][1]['nickname']


def test_double_bust_through_real_settlement():
    """Two short stacks all-in against a big stack that wins (stacked deck): the bust order comes from the real
    settlement path (_determine_winner -> Tournament.after_hand), not from calling after_hand by hand."""
    from poker_engine.card import Card, Suit, Rank
    from poker_engine.player import PlayerAction as PA
    S, R = Suit, Rank
    t = Table('dd', 'dd', 10, 20, max_players=9, initial_chips=STACK,
              tournament=Tournament(STACK, [(10, 20), (20, 40)], 2))
    a, b, c = (Player(f'p{i}', f'P{i}', STACK) for i in range(3))
    for p in (a, b, c):
        quiet(t.add_player, p)
    assert quiet(t.start_new_hand)          # hand 1 only starts the tournament; undo it
    for p in (a, b, c):
        p.chips += p.current_bet
    t.pot = 0
    t.game_stage = GameStage.WAITING
    a.chips, b.chips, c.chips = 200, 500, 2300
    assert quiet(t.start_new_hand)          # hand 2
    a.deal_hole_cards([Card(S.HEARTS, R.TWO), Card(S.SPADES, R.SEVEN)])
    b.deal_hole_cards([Card(S.SPADES, R.THREE), Card(S.HEARTS, R.FOUR)])
    c.deal_hole_cards([Card(S.SPADES, R.ACE), Card(S.DIAMONDS, R.ACE)])
    # whatever is burnt, the board comes from these: no straight or flush for a/b, aces always win
    t.deck.cards = [Card(S.CLUBS, R.KING), Card(S.DIAMONDS, R.KING), Card(S.CLUBS, R.QUEEN),
                    Card(S.DIAMONDS, R.QUEEN), Card(S.CLUBS, R.JACK), Card(S.HEARTS, R.NINE),
                    Card(S.DIAMONDS, R.NINE), Card(S.CLUBS, R.EIGHT)]
    for _ in range(50):
        if t.game_stage == GameStage.FINISHED:
            break
        cur = t.get_current_player()
        if cur is None:
            quiet(t.process_game_flow)
            continue
        act = PA.CALL if cur is c else PA.ALL_IN
        if cur is c and t.current_bet <= c.current_bet:
            act = PA.CHECK
        assert quiet(t.process_player_action, cur.id, act)['success']
    assert t.game_stage == GameStage.FINISHED
    assert (a.chips, b.chips, c.chips) == (0, 0, 3000)
    tour = t.tournament
    assert [r['id'] for r in tour.bust_order] == [a.id, b.id]   # smaller start stack busts first
    assert tour.finished and [(r['place'], r['id']) for r in tour.standings()] == [(1, c.id), (2, b.id), (3, a.id)]
