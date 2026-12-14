"""Mode B: heads-up (2-seat) table.

The engine's heads-up rules are covered in test_table_rules.py section 7; here: the 2-seat room type
(engine seat cap, the create_table socket path the lobby UI uses, a human + 1 bot playing a hand to the end)
and the lobby label in both languages.
"""
import contextlib, io, json, os, re, subprocess, sys, tempfile, time

import pytest

from poker_engine.table import Table, GameStage
from poker_engine.bot import Bot, BotLevel
from poker_engine.player import Player, PlayerAction as A

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def run_driver(mode, timeout=300):
    """Run tests/socket_driver.py in a temp cwd (app.py opens its SQLite files by relative path)."""
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE='threading')
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_driver.py'), mode], cwd=cwd, env=env,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'driver printed no RESULT (rc={r.returncode}):\n{(r.stdout or "")[-2000:]}\n{(r.stderr or "")[-2000:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert 'exception' not in out, out['exception']
    return out


def test_two_seat_table_caps_at_two():
    t = Table('hu', 'hu', 10, 20, max_players=2, initial_chips=1000)
    assert quiet(t.add_player, Player('h', 'Human', 1000))
    assert quiet(t.add_player, Bot('b1', 'Bot1', 1000, BotLevel.BEGINNER))
    assert not quiet(t.add_player, Bot('b2', 'Bot2', 1000, BotLevel.BEGINNER))
    assert len(t.players) == 2


def test_heads_up_hand_human_and_bot_engine(monkeypatch):
    monkeypatch.setattr(time, 'sleep', lambda s: None)
    t = Table('hu', 'hu', 10, 20, max_players=2, initial_chips=1000)
    h, b = Player('h', 'Human', 1000), Bot('b1', 'Bot1', 1000, BotLevel.INTERMEDIATE)
    quiet(t.add_player, h)
    quiet(t.add_player, b)
    for hand in range(4):   # button alternates; play several hands
        assert quiet(t.start_new_hand)
        dealer = h if h.is_dealer else b
        assert dealer.is_small_blind and not dealer.is_big_blind
        assert t.get_current_player() is dealer   # small blind = button acts first preflop
        for _ in range(200):
            if t.game_stage == GameStage.FINISHED:
                break
            cur = t.get_current_player()
            if cur is h:
                act = A.CALL if t.current_bet > h.current_bet else A.CHECK
                assert quiet(t.process_player_action, 'h', act)['success']
            else:
                quiet(t.process_bot_actions)
        assert t.game_stage == GameStage.FINISHED, f'hand {hand + 1} not finished'
        assert h.chips + b.chips == 2000
        if min(h.chips, b.chips) == 0:
            break
        t.game_stage = GameStage.WAITING


def test_heads_up_room_via_socket_path():
    out = run_driver('headsup')
    assert out['errors'] == []
    assert out['room_created'] is True
    assert out['max_players'] == 2 and out['seated'] == 2 and out['bots'] == 1
    assert out['tournament'] is False
    assert out['hands_ended'] == 1 and out['stage'] == 'finished'
    assert out['your_cards_counts'] == [2]
    assert out['chips_total'] == 2 * 200


def test_lobby_has_heads_up_option_in_both_languages():
    html = open(os.path.join(REPO, 'templates', 'lobby.html'), encoding='utf-8').read()
    m = re.search(r'<option value="2"[^>]*data-i18n="([^"]+)"', html)
    assert m, 'max-players option 2 has no i18n label'
    key = m.group(1)
    assert '单挑' in key
    i18n = open(os.path.join(REPO, 'static', 'js', 'i18n.js'), encoding='utf-8').read()
    m2 = re.search(r"'" + re.escape(key) + r"'\s*:\s*'([^']+)'", i18n)
    assert m2 and 'Heads-up' in m2.group(1), f'no English string for {key!r}'
