"""Rule 3 of table_locks: no sleep while a table lock is held. The bot loop's supplementary pass ("补充处理") slept
time.sleep(1.0) under the table lock the app holds around process_bot_actions; the main loop already goes through
the table's sleep_unlocked hook. The pass is reached by letting the main loop's 30 s guard expire at once."""
import contextlib
import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.player import Player  # noqa: E402
from poker_engine.table import Table  # noqa: E402


def test_supplementary_pass_sleeps_through_the_unlocked_hook():
    t = Table('t', 't', 10, 20, 9, 1000)
    hooked, raw = [], []
    t.sleep_unlocked = hooked.append
    for p in (Bot('b0', 'B0', 1000, BotLevel.BEGINNER), Bot('b1', 'B1', 1000, BotLevel.BEGINNER), Player('h2', 'H2', 1000)):
        with contextlib.redirect_stdout(io.StringIO()):
            t.add_player(p)
    with contextlib.redirect_stdout(io.StringIO()):
        assert t.start_new_hand()
    first = t.get_current_player()
    assert first.is_bot                      # 3-handed: the dealer (seat 0, a bot) acts first preflop
    real_time, real_sleep = time.time, time.sleep
    calls = iter([0.0])
    time.time = lambda: next(calls, 1e9)     # first read sets the 30 s guard at 30.0; every later read is past it
    time.sleep = raw.append
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            t.process_bot_actions()
    finally:
        time.time, time.sleep = real_time, real_sleep
    # the pass ran for the bot to act (whichever sleep it used): the test reaches the code it is about
    assert first.has_acted and len(hooked) + len(raw) == 1, (hooked, raw)
    assert raw == [] and hooked == [1.0], (hooked, raw)
