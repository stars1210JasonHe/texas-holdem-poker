"""WS6: absent humans (restart and plain disconnect).

Settings: POKER_ABSENT_TOURNAMENT (blind_off default | eliminate), POKER_RESTORE_ABSENT_TIMEOUT (300 s, 0 = never,
eliminate mode), POKER_RECONNECT_GRACE (30 s; cash tables and eliminate mode).

Measured on 87ce8f4 (before WS6) with tests/socket_absent.py: restore_eliminate -> Bob never removed, tournament
never finished; restore_blind_off -> 'start failed', no hand dealt; disconnect_blind_off -> no next hand;
cash_grace -> Bob still seated (fixed 30 s); reconnect_clears -> nobody marked away.
"""
import contextlib, io, json, os, subprocess, sys, tempfile

import pytest

from poker_engine import Player, Table, Bot, BotLevel
from poker_engine.player import PlayerStatus

HERE = os.path.dirname(os.path.abspath(__file__))


def scenario(name, **env):
    full = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE='threading',
                **{k: str(v) for k, v in env.items()})
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_absent.py'), name], cwd=cwd, env=full,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stderr or "")[-2500:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert 'exception' not in out, out['exception']
    return out


def test_restore_eliminate_removes_the_absent_player_and_finishes_heads_up():
    out = scenario('restore_eliminate', POKER_ABSENT_TOURNAMENT='eliminate', POKER_RESTORE_ABSENT_TIMEOUT=0.5)
    assert out['checkpointed'] and out['restored_bob_status'] == 'disconnected', out     # the restart happened
    assert out['bob_removed'] and out['tournament_finished'] and out['alice_got_game_over'], out


def test_restore_eliminate_timeout_zero_keeps_the_seat():
    out = scenario('restore_never', POKER_ABSENT_TOURNAMENT='eliminate', POKER_RESTORE_ABSENT_TIMEOUT=0)
    assert out['restored_bob_status'] == 'disconnected', out
    assert out['bob_still_seated'] and not out['tournament_finished'], out


def test_restore_blind_off_deals_the_absent_player_in():
    out = scenario('restore_blind_off', POKER_ABSENT_TOURNAMENT='blind_off')
    assert out['restored_bob_status'] == 'disconnected', out
    assert len(out['hands']) >= 2, out                                   # the table keeps going
    assert all(h['bob_dealt'] and h['bob_away'] for h in out['hands']), out
    assert out['vote_required'] == 1, out                                # Bob's missing vote does not hold it up


def test_plain_disconnect_in_a_blind_off_tournament_keeps_the_seat():
    out = scenario('disconnect_blind_off', POKER_RECONNECT_GRACE=0.3)
    assert out['bob_still_seated'], out
    assert out['next_hand_started'] and out['bob_dealt'] and out['bob_away'], out
    assert out['hand_finished'], out


def test_cash_table_grace_is_configurable():
    out = scenario('cash_grace', POKER_RECONNECT_GRACE=0.3)
    assert out['bob_removed'], out


def test_a_returning_player_acts_for_themselves():
    out = scenario('reconnect_clears', POKER_RECONNECT_GRACE=0.3)
    assert out['away_before'] and out['same_player'], out
    assert not out['away_after'], out


def test_a_disconnect_can_complete_the_next_hand_vote():
    out = scenario('vote_disconnect', POKER_RECONNECT_GRACE=30)
    assert not out['started_before_disconnect'], out                    # Bob had not voted yet
    assert out['next_hand_started'], out


def test_absent_before_the_tournament_starts_leaves_after_the_grace():
    out = scenario('lobby_absent', POKER_RECONNECT_GRACE=0.3)
    assert out['bob_removed'], out


def test_absent_player_kept_while_running_and_leaves_once_finished():
    out = scenario('finished_absent', POKER_RECONNECT_GRACE=0.3)
    assert out['kept_while_running'] and out['finished'], out
    assert out['bob_removed_after'], out


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def test_engine_deals_absent_players_only_when_asked_and_acts_for_them():
    def table_with_absent():
        t = Table('ab', 'ab', 10, 20, max_players=3, initial_chips=1000)
        h, gone, bot = Player('h', 'H', 1000), Player('gone', 'Gone', 1000), Bot('b', 'B', 1000, BotLevel.BEGINNER)
        for p in (h, gone, bot):
            quiet(t.add_player, p)
        gone.status = PlayerStatus.DISCONNECTED
        t.sleep_unlocked = lambda s: None
        return t, gone

    t, gone = table_with_absent()                       # default: not dealt in (cash rule unchanged)
    assert quiet(t.start_new_hand)
    assert gone not in t.hand_players and not getattr(t, 'away_ids', set())

    t, gone = table_with_absent()
    t.deal_in_absent = True
    assert quiet(t.start_new_hand)
    assert gone in t.hand_players and t.away_ids == {'gone'}
    for _ in range(30):                                 # whenever it is their turn, the engine acts for them
        cur = t.get_current_player()
        if cur is None or not t.hand_in_progress():
            break
        if cur.id == 'h':
            to_call = t.current_bet - cur.current_bet
            from poker_engine.player import PlayerAction
            r = quiet(t.process_player_action, 'h', PlayerAction.CHECK if to_call <= 0 else PlayerAction.CALL, 0)
            assert r['success'], r
        quiet(t.process_bot_actions)
        assert t.get_current_player() is None or t.get_current_player().id != 'gone', 'stalled on the absent player'
    assert gone.status in (PlayerStatus.FOLDED, PlayerStatus.PLAYING, PlayerStatus.ALL_IN, PlayerStatus.WAITING,
                           PlayerStatus.BROKE)
