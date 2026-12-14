"""Security regressions (plan v0.2, Gate 0 / Socrates M4).

1. A player's table state never contains another player's hole cards.
2. An action from a player whose turn it is not is rejected.
3. app.py carries no hard-coded SECRET_KEY (control: the same check finds the old literal key).
4. Flask debug is off when POKER_DEBUG is unset (control: on when POKER_DEBUG=1).
"""
import contextlib, io, os, re, subprocess, sys
import pytest

from poker_engine.table import Table
from poker_engine.player import Player, PlayerAction as A

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_table(n=3):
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


def test_state_shows_only_own_hole_cards():
    t, ps = make_table(4)
    for viewer in ps:
        state = t.get_table_state(viewer.id)
        for pd in state['players']:
            if pd['id'] == viewer.id:
                assert len(pd.get('hole_cards') or []) == 2, 'own cards missing'
            else:
                assert not pd.get('hole_cards'), f"{viewer.id} sees {pd['id']}'s cards"
    # a broadcast state (no viewer) shows nobody's cards
    for pd in t.get_table_state()['players']:
        assert not pd.get('hole_cards')


def test_out_of_turn_action_rejected():
    t, ps = make_table(3)
    cur = t.get_current_player()
    other = next(p for p in ps if p is not cur)
    chips_before = other.chips
    with contextlib.redirect_stdout(io.StringIO()):
        r = t.process_player_action(other.id, A.ALL_IN, 0)
    assert not r['success']
    assert other.chips == chips_before
    assert t.get_current_player() is cur


HARDCODED_KEY = re.compile(r"""SECRET_KEY['"]\s*\]\s*=\s*['"]""")


def test_no_hardcoded_secret_key():
    src = open(os.path.join(REPO, 'app.py'), encoding='utf-8').read()
    assert not HARDCODED_KEY.search(src)


def test_hardcoded_secret_key_pattern_control():
    # the pattern must catch the literal key the fork had at app.py:52
    assert HARDCODED_KEY.search("app.config['SECRET_KEY'] = 'poker_game_secret_key_2025'")


def _debug_flag(env_extra):
    env = {k: v for k, v in os.environ.items() if k != 'POKER_DEBUG'}
    env.update(env_extra, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    code = "import app; print('POKER_DEBUG=' + str(app.POKER_DEBUG))"
    r = subprocess.run([sys.executable, '-c', code], cwd=REPO, env=env, capture_output=True,
                       encoding='utf-8', errors='replace', timeout=120)
    m = re.search(r'POKER_DEBUG=(True|False)', r.stdout or '')
    assert m, f'could not read POKER_DEBUG: rc={r.returncode} {r.stderr[-500:]}'
    return m.group(1) == 'True'


def test_debug_off_by_default():
    assert _debug_flag({}) is False


def test_debug_on_when_asked_control():
    assert _debug_flag({'POKER_DEBUG': '1'}) is True
