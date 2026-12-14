"""Bots act only on their turn.

Measured 2026-12-14 (dc9e6ad, real sleeps): dealer = human A (first to act preflop 3-handed), small blind = a bot,
big blind = human B. process_bot_actions stopped correctly at A ("轮到人类玩家 DcPA 行动"), then its
"补充处理" pass made the small-blind bot call out of turn ("补充处理: 跟注 $10") and the turn jumped to B: the bot
acted before A, and B was asked to act before A.
"""
import contextlib
import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.player import Player, PlayerAction, PlayerStatus  # noqa: E402
from poker_engine.table import Table  # noqa: E402


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def make(seats):
    """seats: 'H' human / 'B' bot, in seat order; seat 0 is the first dealer."""
    t = Table('t', 't', 10, 20, 9, 1000)
    t.sleep_unlocked = lambda s: None          # no bot thinking delay in tests
    players = []
    for i, kind in enumerate(seats):
        p = Bot(f'b{i}', f'B{i}', 1000, BotLevel.BEGINNER) if kind == 'B' else Player(f'h{i}', f'H{i}', 1000)
        quiet(t.add_player, p)
        players.append(p)
    return t, players


def run_bots(t):
    real = time.sleep
    time.sleep = lambda s: None                # the supplementary pass sleeps 1 s per bot
    try:
        return quiet(t.process_bot_actions)
    finally:
        time.sleep = real


def test_bot_behind_a_human_waits_for_the_human():
    # 3-handed: seat 0 (human) is the dealer and acts first preflop; seat 1 (bot) small blind; seat 2 (human) big blind
    t, (a, bot, b) = make('HBH')
    assert quiet(t.start_new_hand)
    assert t.get_current_player() is a
    bot_bet = bot.current_bet
    run_bots(t)
    assert t.get_current_player() is a, t.get_current_player().nickname
    assert bot.current_bet == bot_bet and not bot.has_acted, (bot.current_bet, bot.has_acted)


def test_one_human_first_then_two_bots():
    # heads-up order with 3: human dealer first, both bots (blinds) must wait for the human's action
    t, (h, b1, b2) = make('HBB')
    assert quiet(t.start_new_hand)
    assert t.get_current_player() is h
    before = [(p.current_bet, p.chips) for p in (b1, b2)]
    run_bots(t)
    assert t.get_current_player() is h
    assert [(p.current_bet, p.chips) for p in (b1, b2)] == before
    # after the human calls, the bots act in order and the round goes on
    r = quiet(t.process_player_action, h.id, PlayerAction.CALL, 0)
    assert r['success'], r
    run_bots(t)
    assert b1.has_acted or b1.status != PlayerStatus.PLAYING or t.game_stage.value != 'pre_flop'


def test_loop_cut_short_lets_only_the_current_bot_act():
    # The main loop can stop early (iteration cap / 30 s timeout) with a bot to act. Simulate the timeout by making
    # time jump 100 s per call, so the loop body never runs and only the supplementary pass acts.
    t, (b0, b1, b2) = make('BBB')
    assert quiet(t.start_new_hand)
    assert t.get_current_player() is b0
    later = [(p.current_bet, p.chips, p.has_acted) for p in (b1, b2)]
    real_time, clock = time.time, [time.time()]

    def jump():
        clock[0] += 100
        return clock[0]
    time.time = jump
    try:
        run_bots(t)
    finally:
        time.time = real_time
    assert b0.has_acted or b0.status != PlayerStatus.PLAYING
    assert [(p.current_bet, p.chips, p.has_acted) for p in (b1, b2)] == later


def test_bots_still_play_when_no_human_is_to_act():
    # a bot is first to act: the loop processes bots until a human's turn
    t, (b0, h, b2) = make('BHB')
    assert quiet(t.start_new_hand)
    first = t.get_current_player()
    run_bots(t)
    cur = t.get_current_player()
    assert first is b0 and (cur is h or t.game_stage.value != 'pre_flop'), (first.nickname, cur and cur.nickname)
