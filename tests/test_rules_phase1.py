"""Phase 1 rules regressions: action order after a bet/raise, and bot equity that compares kickers.

Expected equities come from PokerKit (Socrates, 2026-12-13, 20 000 boards, seed 1, tie counted half):
AsAh vs 2c2d 0.8131 · AsKh vs AdQc 0.7413 · AsKh vs AdKc 0.4995 (control: almost always a tie).
"""
import contextlib, io, random

import pytest

from poker_engine.table import Table, GameStage
from poker_engine.player import Player, PlayerAction as A
from poker_engine.card import Card, Suit, Rank
from poker_engine.bot import Bot, BotLevel
from poker_engine.equity import equity_vs_known

SU = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
RK = {r.symbol if r.symbol != '10' else 'T': r for r in Rank}


def cards(s):
    return [Card(SU[x[1]], RK[x[0]]) for x in s.split()]


def table(n):
    t = Table('t', 't', 10, 20, max_players=9, initial_chips=1000)
    ps = []
    for i in range(n):
        p = Player(f'p{i}', f'P{i}', 1000)
        with contextlib.redirect_stdout(io.StringIO()):
            t.add_player(p)
        ps.append(p)
    with contextlib.redirect_stdout(io.StringIO()):
        assert t.start_new_hand()
    return t, ps


def act(t, who, action, amount=0):
    cur = t.get_current_player()
    assert cur is who, f'expected {who.id} to act, engine says {cur.id if cur else None}'
    with contextlib.redirect_stdout(io.StringIO()):
        r = t.process_player_action(who.id, action, amount)
    assert r['success'], r


def seats(t, ps):
    """dealer, SB, BB, UTG for a 4-handed table, read from the engine."""
    d = next(p for p in ps if p.is_dealer)
    i = ps.index(d)
    return [ps[(i + k) % 4] for k in range(4)]


def test_postflop_bet_passes_action_clockwise():
    # 4-handed flop: SB checks, BB bets -> UTG, then dealer, then SB (not back to SB first)
    t, ps = table(4)
    D, SB, BB, UTG = seats(t, ps)
    act(t, UTG, A.CALL); act(t, D, A.CALL); act(t, SB, A.CALL); act(t, BB, A.CHECK)
    assert t.game_stage == GameStage.FLOP
    act(t, SB, A.CHECK)
    act(t, BB, A.BET, 40)
    assert t.get_current_player() is UTG
    act(t, UTG, A.CALL)
    assert t.get_current_player() is D
    act(t, D, A.CALL)
    assert t.get_current_player() is SB
    act(t, SB, A.CALL)
    assert t.game_stage == GameStage.TURN


def test_preflop_reraise_passes_action_clockwise():
    # UTG raises, dealer calls, SB re-raises -> BB, then UTG, then dealer
    t, ps = table(4)
    D, SB, BB, UTG = seats(t, ps)
    act(t, UTG, A.RAISE, 60)
    act(t, D, A.CALL)
    act(t, SB, A.RAISE, 200)
    assert t.get_current_player() is BB
    act(t, BB, A.FOLD)
    assert t.get_current_player() is UTG
    act(t, UTG, A.CALL)
    assert t.get_current_player() is D
    act(t, D, A.CALL)
    assert t.game_stage == GameStage.FLOP


def test_new_street_starts_left_of_button():
    t, ps = table(4)
    D, SB, BB, UTG = seats(t, ps)
    act(t, UTG, A.CALL); act(t, D, A.CALL); act(t, SB, A.CALL); act(t, BB, A.CHECK)
    assert t.get_current_player() is SB  # the last preflop actor (BB) must not carry over


@pytest.mark.parametrize('hero,villain,expected', [
    ('As Ah', '2c 2d', 0.8131),
    ('As Kh', 'Ad Qc', 0.7413),   # fails if kickers are ignored
    ('As Kh', 'Ad Kc', 0.4995),   # control: a chop
])
def test_god_bot_equity_matches_pokerkit(hero, villain, expected):
    eq = equity_vs_known(cards(hero), [cards(villain)], [], max_boards=20000, rng=random.Random(1))
    assert abs(eq - expected) <= 0.02, eq


def _exact_river_equity_vs_random(hole, board):
    """Exact equity vs one random hand on a complete board, by PokerKit over every opponent hand."""
    import itertools
    from pokerkit import StandardHighHand
    used = set(hole.split() + board.split())
    deck = [r + s for r in '23456789TJQKA' for s in 'hdcs' if r + s not in used]
    b = board.replace(' ', '')
    me = StandardHighHand.from_game(hole.replace(' ', ''), b)
    total = 0.0
    combos = list(itertools.combinations(deck, 2))
    for o in combos:
        opp = StandardHighHand.from_game(''.join(o), b)
        total += 1.0 if me > opp else 0.5 if me == opp else 0.0
    return total / len(combos)


@pytest.mark.parametrize('hole', ['As Kh', 'As Qh', 'As 4h'])
def test_bot_call_site_equity_matches_exact(hole):
    # through the bot's own Monte Carlo path (bot.py _improved_monte_carlo -> equity_vs_random).
    # A category-only comparison ties AK with every other ace (~8% of opponent hands) and drops ~0.04.
    board = 'Ad 7c 2s 9h 3d'
    ref = _exact_river_equity_vs_random(hole, board)
    b = Bot('b', 'B', 1000, BotLevel.ADVANCED)
    b.hole_cards = cards(hole)
    random.seed(5)
    mc = b._improved_monte_carlo(cards(board), 1, 8000)
    assert abs(mc - ref) <= 0.015, (hole, mc, ref)


def test_moving_button_skips_busted_seat():
    # Dead-button choice (plan v0.2): simplified moving button. The button moves to the next seat that still
    # has chips; the next two live seats post the blinds.
    t, ps = table(4)
    D, SB, BB, UTG = seats(t, ps)
    act(t, UTG, A.FOLD); act(t, D, A.FOLD); act(t, SB, A.FOLD)
    assert t.game_stage == GameStage.FINISHED
    SB.chips = 0                     # the small blind of hand 1 busts between hands
    t.game_stage = GameStage.WAITING
    with contextlib.redirect_stdout(io.StringIO()):
        assert t.start_new_hand()
    dealer = next(p for p in ps if p.is_dealer)
    assert dealer is BB              # D's next seat (SB) is busted, so the button goes to BB's seat
    assert UTG.is_small_blind and D.is_big_blind
    assert SB not in t.hand_players
