"""A disconnect mid-hand must not change a folded or all-in player's standing (review finding #6, 2026-12-14).

3-handed table (human + 2 bots). On the human's turn the human's state is set to FOLDED, or to ALL_IN (chips moved
into the bet and the pot), directly in the engine: a real action lets the bots answer and finish the hand at once.
The client then disconnects and a new client reconnects with the same nickname and re-joins.
Reported: status after the disconnect, whether the human is still a showdown contender, status after reconnect.
Run in a temp cwd (app.py opens SQLite by relative path).   usage: python tests/socket_disconnect.py
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
_real_sleep = time.sleep
GRACE = None   # None: the real 30 s reconnect grace period; a probe may shorten it
time.sleep = lambda s: _real_sleep(min(s, 0.02) if s < 10 else (GRACE if GRACE is not None else s))
with contextlib.redirect_stdout(io.StringIO()):
    import app as A
from poker_engine.player import PlayerStatus
from page_session import Browsers

B = Browsers(A)   # a reconnect is the same browser (same session cookie) coming back

LIVE = (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)


def setup(tag):
    nick = 'Dc' + tag
    with contextlib.redirect_stdout(io.StringIO()):
        c = B.socket(nick)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': nick})
    me = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    req = {'title': 'dc ' + tag, 'small_blind': 10, 'big_blind': 20, 'max_players': 3, 'initial_chips': 1000,
           'game_mode': 'blinds', 'bots': {'beginner': 2}}
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', req)
    tid = next(e['args'][0]['table_id'] for e in c.get_received()
               if e['name'] == 'room_created' and e['args'][0].get('success'))
    t = A.tables[tid]
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
    deadline = time.time() + 30
    while time.time() < deadline:
        _real_sleep(0.02)
        c.get_received()
        cur = t.get_current_player()
        if t.hand_in_progress() and cur is not None and cur.id == me:
            return c, t, me, nick
    raise SystemExit('RESULT ' + json.dumps({'setup_failed': tag, 'stage': t.game_stage.value}))


def probe(tag, prepare):
    c, t, me, nick = setup(tag)
    prepare(t.get_player(me), t)
    hand = t.hand_number
    with contextlib.redirect_stdout(io.StringIO()):
        c.disconnect()
    _real_sleep(0.2)
    p = t.get_player(me)
    after_dc = p.status.value
    contender = p.status in LIVE
    with contextlib.redirect_stdout(io.StringIO()):
        c2 = B.socket(nick)
    with contextlib.redirect_stdout(io.StringIO()):
        c2.emit('register_player', {'nickname': nick})
        c2.emit('join_table', {'table_id': t.id})
    _real_sleep(0.2)
    c2.get_received()
    out = {'status_after_disconnect': after_dc, 'contender_while_away': contender,
           'status_after_reconnect': t.get_player(me).status.value,
           'same_hand': t.hand_number == hand and t.hand_in_progress()}
    c2.disconnect()
    return out


def fold(p, t):
    p.status = PlayerStatus.FOLDED


def allin(p, t):
    t.pot += p.chips
    p.current_bet += p.chips
    p.total_bet = getattr(p, 'total_bet', 0) + p.chips
    p.chips = 0
    p.status = PlayerStatus.ALL_IN


def offline_before_next_hand():
    """Folded, then offline, never reconnects: before the next deal the player must become DISCONNECTED."""
    c, t, me, nick = setup('off')
    t.get_player(me).status = PlayerStatus.FOLDED
    with contextlib.redirect_stdout(io.StringIO()):
        c.disconnect()
    _real_sleep(0.2)
    before = t.get_player(me).status.value
    t.game_stage = A.GameStage.FINISHED          # the hand is over; what the next deal sees
    A.mark_offline_humans(t)
    return {'status_before_deal': before, 'status_at_deal': t.get_player(me).status.value}


def allin_setup(tag):
    """Two humans and a bot; A goes all-in through a real action, then B is left to answer it and never does.
    (Setting the all-in by hand used to flake: when the bot had folded, the engine's next check ran the board out
    without B acting.) Returns (a, b, ida, idb, table) or None."""
    with contextlib.redirect_stdout(io.StringIO()):
        a, b = B.socket('Dc%sA' % tag), B.socket('Dc%sB' % tag)
    with contextlib.redirect_stdout(io.StringIO()):
        a.emit('register_player', {'nickname': 'Dc%sA' % tag})
        b.emit('register_player', {'nickname': 'Dc%sB' % tag})
    ida = next(e['args'][0]['player_id'] for e in a.get_received() if e['name'] == 'register_response')
    idb = next(e['args'][0]['player_id'] for e in b.get_received() if e['name'] == 'register_response')
    with contextlib.redirect_stdout(io.StringIO()):
        a.emit('create_table', {'title': 'dc ' + tag, 'small_blind': 10, 'big_blind': 20, 'max_players': 3,
                                'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
    tid = next(e['args'][0]['table_id'] for e in a.get_received()
               if e['name'] == 'room_created' and e['args'][0].get('success'))
    t = A.tables[tid]
    with contextlib.redirect_stdout(io.StringIO()):
        b.emit('join_table', {'table_id': tid})
        a.emit('start_hand')
    a_done = False
    for _ in range(1000):
        _real_sleep(0.02)
        a.get_received(); b.get_received()
        cur = t.get_current_player()
        if not t.hand_in_progress() or cur is None:
            continue
        with contextlib.redirect_stdout(io.StringIO()):
            if not a_done and cur.id == ida:
                a.emit('player_action', {'action': 'all_in', 'amount': 0})
                a_done = True
            elif not a_done and cur.id == idb:
                b.emit('player_action', {'action': 'call' if t.current_bet > cur.current_bet else 'check',
                                         'amount': 0})
            elif a_done and cur.id == idb and t.get_player(ida).status == PlayerStatus.ALL_IN:
                return a, b, ida, idb, t
    return None


def end_hand_by_fold(b, t, ida):
    with contextlib.redirect_stdout(io.StringIO()):
        b.emit('player_action', {'action': 'fold', 'amount': 0})
    for _ in range(250):
        _real_sleep(0.02)
        b.get_received()
        if t.get_player(ida) is None:
            break


def allin_removal_waits_for_hand():
    """The grace period expires while the player is all-in and the hand is still running: they must stay seated
    (they are owed a share of the pot), however long the hand takes, and be removed once the hand is settled."""
    global GRACE
    setup = allin_setup('W')
    if setup is None:
        return {'setup_failed': True}
    a, b, ida, idb, t = setup
    GRACE = 0.3
    with contextlib.redirect_stdout(io.StringIO()):
        a.disconnect()
    # 16 s: past the old 600-step cap (each 1 s sleep is 0.02 s here, so the cap ran out after about 12 s)
    _real_sleep(16)
    during = t.get_player(ida) is not None and t.hand_in_progress()
    end_hand_by_fold(b, t, ida)   # the hand settles for real: the absent all-in player is removed now
    after = t.get_player(ida) is not None
    GRACE = None
    return {'seated_during_hand': during, 'seated_after_hand': after}


def reconnect_cancels_pending_removal():
    """Grace expires while all-in (removal recorded for the end of the hand), the player comes back, then drops
    again just before the hand ends: the new disconnect gets its own grace period, so they are still seated."""
    global GRACE
    setup = allin_setup('R')
    if setup is None:
        return {'setup_failed': True}
    a, b, ida, idb, t = setup
    GRACE = 0.3
    with contextlib.redirect_stdout(io.StringIO()):
        a.disconnect()
    _real_sleep(1.5)
    GRACE = None   # the next disconnect waits the real 30 s
    with contextlib.redirect_stdout(io.StringIO()):
        a2 = B.socket('DcRA')
    with contextlib.redirect_stdout(io.StringIO()):
        a2.emit('register_player', {'nickname': 'DcRA'})
    _real_sleep(0.3)
    with contextlib.redirect_stdout(io.StringIO()):
        a2.disconnect()
    end_hand_by_fold(b, t, ida)
    return {'seated_right_after_hand': t.get_player(ida) is not None}


print('RESULT ' + json.dumps({'folded': probe('fold', fold), 'all_in': probe('allin', allin),
                              'allin_removal': allin_removal_waits_for_hand(),
                              'reconnect_cancels': reconnect_cancels_pending_removal(),
                              'offline_next_hand': offline_before_next_hand()}, ensure_ascii=False),
      flush=True)
os._exit(0)   # do not wait for the 30 s removal threads
