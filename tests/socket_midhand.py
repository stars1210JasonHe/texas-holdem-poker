"""Mid-hand requests that must not end or reset the hand in progress (review findings 2026-12-14).

vote_next_round : sent while the hand is still being played (it is the human's turn).
restart_game    : sent while one player is all-in (0 chips behind) and the other still has chips, i.e. the hand
                  is not over. The all-in is applied to the engine state directly (chips moved into the bet and
                  the pot, status ALL_IN), because a real all-in lets the bot answer and settle at once.

For each: did a new hand start / did the restart happen, and are chips conserved (stacks + pot unchanged).
Run in a temp cwd (app.py opens SQLite by relative path).   usage: python tests/socket_midhand.py
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))
with contextlib.redirect_stdout(io.StringIO()):
    import app as A
from poker_engine.player import PlayerStatus


def setup(tag):
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': 'Mid' + tag})
    me = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    req = {'title': 'mid ' + tag, 'small_blind': 10, 'big_blind': 20, 'max_players': 2, 'initial_chips': 1000,
           'game_mode': 'blinds', 'bots': {'beginner': 1}}
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', req)
    tid = next(e['args'][0]['table_id'] for e in c.get_received()
               if e['name'] == 'room_created' and e['args'][0].get('success'))
    t = A.tables[tid]
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
    deadline = time.time() + 30
    while time.time() < deadline:      # wait until the hand is live and it is the human's turn
        _real_sleep(0.02)
        c.get_received()
        cur = t.get_current_player() if hasattr(t, 'get_current_player') else None
        if t.game_stage.value in ('pre_flop', 'flop', 'turn', 'river') and cur is not None and cur.id == me:
            return c, t, me
    raise SystemExit('RESULT ' + json.dumps({'setup_failed': tag, 'stage': t.game_stage.value}))


def total(t):
    # the pot is only live while a hand is being played: after settlement t.pot keeps its last value for display
    return sum(p.chips for p in t.players) + (t.pot if t.hand_in_progress() else 0)


def probe(name, event, prepare):
    c, t, me = setup(name)
    prepare(t, me)
    before = {'hand': t.hand_number, 'total': total(t), 'stage': t.game_stage.value}
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit(event, {'table_id': t.id})
    _real_sleep(0.3)
    ev = c.get_received()
    names = [e['name'] for e in ev]
    after = {'hand': t.hand_number, 'total': total(t), 'stage': t.game_stage.value}
    c.disconnect()
    return {'before': before, 'after': after,
            'new_hand': after['hand'] != before['hand'],
            'restarted': 'game_restarted' in names,
            'errors': [e['args'][0].get('message') for e in ev if e['name'] == 'error'],
            'chips_conserved': after['total'] == before['total']}


def allin_human(t, me):
    p = t.get_player(me)
    t.pot += p.chips
    p.current_bet += p.chips
    p.total_bet = getattr(p, 'total_bet', 0) + p.chips
    p.chips = 0
    p.status = PlayerStatus.ALL_IN


def cleanup_mid_allin():
    """The 180 s maintenance job runs while one player is all-in: that player must stay at the table."""
    c, t, me = setup('cleanup')
    allin_human(t, me)
    before = total(t)
    with contextlib.redirect_stdout(io.StringIO()):
        A.cleanup_empty_tables()
    still = t.get_player(me) is not None and A.tables.get(t.id) is t
    c.disconnect()
    return {'all_in_player_still_seated': still, 'chips_conserved': total(t) == before}


out = {'cleanup_mid_allin': cleanup_mid_allin(),
       'vote_mid_hand': probe('vote', 'vote_next_round', lambda t, me: None),
       'restart_mid_allin': probe('restart', 'restart_game', allin_human)}
print('RESULT ' + json.dumps(out, ensure_ascii=False))
