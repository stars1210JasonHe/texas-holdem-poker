"""WS6: absent humans. Drives app.py through the Socket.IO test client; one scenario per run, because the settings
(POKER_ABSENT_TOURNAMENT, POKER_RESTORE_ABSENT_TIMEOUT, POKER_RECONNECT_GRACE) are read at import.

A restart is simulated in-process: the in-memory tables and sessions are dropped, then the lobby list
(/api/tables) and join_table restore the room from the database, as after a real restart.

usage: python tests/socket_absent.py <scenario>   -> prints 'RESULT {...}'
  restore_eliminate   eliminate mode, restore timeout 0.5 s: the absent player leaves, the heads-up finishes
  restore_never       eliminate mode, restore timeout 0: the absent player stays (today's behaviour)
  restore_blind_off   blind-off mode: the absent player is dealt in and acted for; hands keep going
  disconnect_blind_off  blind-off mode, plain disconnect (no restart), grace 0.3 s: seat kept, dealt in
  cash_grace          cash table, grace 0.3 s: the absent player leaves after the grace
  reconnect_clears    blind-off: an absent player who comes back acts for themselves again
  vote_disconnect     blind-off, 3 players: two vote, the third disconnects -> the next hand starts
  lobby_absent        tournament not started yet, grace 0.3 s: the absent player leaves as before
  finished_absent     blind-off: the absent player is kept while it runs, and leaves once it is over
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A
from poker_engine.table import GameStage
from page_session import Browsers

B = Browsers(A)   # a returning player is the same browser (same session cookie) coming back

SCENARIO = sys.argv[1]
out = {'scenario': SCENARIO, 'errors': []}
events = {}


def client(name):
    with contextlib.redirect_stdout(io.StringIO()):
        c = B.socket(name)
    c.emit('register_player', {'nickname': name})
    ev = c.get_received()
    pid = next(e['args'][0]['player_id'] for e in ev if e['name'] == 'register_response')
    events[pid] = ev
    return c, pid


def drain(c, pid):
    ev = c.get_received()
    events.setdefault(pid, []).extend(ev)
    for e in ev:
        if e['name'] == 'error':
            out['errors'].append(e['args'][0].get('message'))
    return ev


def names(pid):
    return [e['name'] for e in events.get(pid, [])]


def wait_for(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def setup(tournament=True, max_players=2, chips=500):
    ca, a = client('Alice')
    req = {'title': 'absent room', 'small_blind': 10, 'big_blind': 20, 'max_players': max_players,
           'initial_chips': chips, 'game_mode': 'blinds', 'bots': {}}
    if tournament:
        req.update(tournament=True, hands_per_level=50, blind_schedule='10/20, 20/40, 50/100')
    ca.emit('create_table', req)
    tid = next(e['args'][0]['table_id'] for e in drain(ca, a) if e['name'] == 'room_created')
    cb, b = client('Bob')
    cb.emit('join_table', {'table_id': tid})
    drain(cb, b)
    return tid, (ca, a), (cb, b)


def act(clients, table, shove=False):
    """The human to act (if we hold their socket) checks when free, else calls; shove=True: goes all in."""
    cur = table.get_current_player()
    if cur is None or cur.id not in clients:
        return False
    to_call = table.current_bet - cur.current_bet
    move = 'all_in' if shove else 'check' if to_call <= 0 else 'call'
    clients[cur.id].emit('player_action', {'action': move})
    drain(clients[cur.id], cur.id)
    return True


def play_hand(tid, clients, limit=60, shove=False):
    """Drive one hand to its end; returns the hand number played."""
    table = A.tables[tid]
    n = table.hand_number
    for _ in range(limit):
        if table.game_stage in (GameStage.WAITING, GameStage.FINISHED) and table.hand_number == n:
            return n
        if not act(clients, table, shove):
            time.sleep(0.1)          # someone we do not drive (an absent player, the bot loop) is acting
    return n


def restart():
    """Drop the in-memory state as a restart does (the database keeps rooms, seats and the checkpoint)."""
    A.tables.clear()
    A.player_sessions.clear()
    A.session_tables.clear()
    A.next_round_votes.clear()


def first_hand(tid, ca, a, cb, b):
    ca.emit('start_hand')
    drain(ca, a)
    play_hand(tid, {a: ca, b: cb})


try:
    with contextlib.redirect_stdout(io.StringIO()):
        if SCENARIO in ('restore_eliminate', 'restore_never', 'restore_blind_off'):
            tid, (ca, a), (cb, b) = setup()
            first_hand(tid, ca, a, cb, b)
            out['checkpointed'] = bool(A.db.get_table(tid).get('tournament_state'))
            restart()
            ca2, a2 = client('Alice')
            flask_client = A.app.test_client()
            flask_client.get('/api/tables')                       # the lobby list restores the room
            ca2.emit('join_table', {'table_id': tid})
            drain(ca2, a2)
            table = A.tables[tid]
            out['restored_bob_status'] = table.get_player(b).status.value if table.get_player(b) else None
            if SCENARIO == 'restore_eliminate':
                out['bob_removed'] = wait_for(lambda: A.tables.get(tid) is None or A.tables[tid].get_player(b) is None)
                # the seat goes first, the departure is recorded right after: wait for the outcome itself
                out['tournament_finished'] = wait_for(lambda: bool(table.tournament and table.tournament.finished))
                wait_for(lambda: 'game_over' in names(a2) or bool(drain(ca2, a2)) and 'game_over' in names(a2), 3)
                out['alice_got_game_over'] = 'game_over' in names(a2)
            elif SCENARIO == 'restore_never':
                time.sleep(1.5)
                out['bob_still_seated'] = table.get_player(b) is not None
                out['tournament_finished'] = bool(table.tournament.finished)
            else:
                hands = []
                for _ in range(3):
                    ca2.emit('start_hand') if table.game_stage == GameStage.WAITING else \
                        ca2.emit('vote_next_round', {'table_id': tid})
                    drain(ca2, a2)
                    if not wait_for(lambda: table.hand_in_progress(), 5):
                        break
                    hands.append({'hand': table.hand_number,
                                  'bob_dealt': table.get_player(b) in getattr(table, 'hand_players', []),
                                  'bob_away': b in getattr(table, 'away_ids', ())})
                    play_hand(tid, {a2: ca2})
                    if table.tournament.finished:
                        break
                out['hands'] = hands
                vote_prompts = [e['args'][0].get('required_votes') for e in events[a2]
                                if e['name'] == 'show_next_round_vote']
                out['vote_required'] = vote_prompts[-1] if vote_prompts else None

        elif SCENARIO == 'disconnect_blind_off':
            tid, (ca, a), (cb, b) = setup()
            first_hand(tid, ca, a, cb, b)
            cb.disconnect()
            time.sleep(1.0)                                       # longer than the 0.3 s grace
            table = A.tables[tid]
            out['bob_still_seated'] = table.get_player(b) is not None
            ca.emit('vote_next_round', {'table_id': tid})
            drain(ca, a)
            out['next_hand_started'] = wait_for(lambda: table.hand_in_progress(), 5)
            out['bob_dealt'] = table.get_player(b) in getattr(table, 'hand_players', [])
            out['bob_away'] = b in getattr(table, 'away_ids', ())
            play_hand(tid, {a: ca})
            out['hand_finished'] = table.game_stage in (GameStage.WAITING, GameStage.FINISHED)

        elif SCENARIO == 'cash_grace':
            tid, (ca, a), (cb, b) = setup(tournament=False)
            cb.disconnect()
            out['bob_removed'] = wait_for(lambda: A.tables.get(tid) is None or A.tables[tid].get_player(b) is None, 3)

        elif SCENARIO == 'reconnect_clears':
            tid, (ca, a), (cb, b) = setup()
            first_hand(tid, ca, a, cb, b)
            cb.disconnect()
            time.sleep(0.5)
            table = A.tables[tid]
            ca.emit('vote_next_round', {'table_id': tid})
            drain(ca, a)
            wait_for(lambda: table.hand_in_progress(), 5)
            out['away_before'] = b in getattr(table, 'away_ids', ())
            cb2, b2 = client('Bob')
            cb2.emit('join_table', {'table_id': tid})
            drain(cb2, b2)
            out['same_player'] = b2 == b
            out['away_after'] = b in getattr(table, 'away_ids', ())
        elif SCENARIO == 'vote_disconnect':
            tid, (ca, a), (cb, b) = setup(max_players=3)
            cc, c = client('Carol')
            cc.emit('join_table', {'table_id': tid})
            drain(cc, c)
            ca.emit('start_hand')
            drain(ca, a)
            table = A.tables[tid]
            play_hand(tid, {a: ca, b: cb, c: cc})
            n = table.hand_number
            ca.emit('vote_next_round', {'table_id': tid})
            drain(ca, a)
            cc.emit('vote_next_round', {'table_id': tid})
            drain(cc, c)
            out['started_before_disconnect'] = table.hand_number != n
            cb.disconnect()
            out['next_hand_started'] = wait_for(lambda: table.hand_number != n, 3)

        elif SCENARIO == 'lobby_absent':
            tid, (ca, a), (cb, b) = setup()
            cb.disconnect()
            out['bob_removed'] = wait_for(lambda: A.tables.get(tid) is None or A.tables[tid].get_player(b) is None, 3)

        elif SCENARIO == 'finished_absent':
            tid, (ca, a), (cb, b) = setup(chips=100)
            first_hand(tid, ca, a, cb, b)
            table = A.tables[tid]
            cb.disconnect()
            time.sleep(0.6)                                       # past the 0.3 s grace: kept, it is running
            out['kept_while_running'] = table.get_player(b) is not None
            for _ in range(30):
                if table.tournament.finished:
                    break
                ca.emit('start_hand') if table.game_stage == GameStage.WAITING else \
                    ca.emit('vote_next_round', {'table_id': tid})
                drain(ca, a)
                if not wait_for(lambda: table.hand_in_progress() or table.tournament.finished, 3):
                    break
                play_hand(tid, {a: ca}, shove=True)
            out['finished'] = table.tournament.finished
            out['bob_removed_after'] = wait_for(
                lambda: A.tables.get(tid) is None or A.tables[tid].get_player(b) is None, 3)
        else:
            raise SystemExit(f'unknown scenario {SCENARIO}')
except Exception:
    import traceback
    out['exception'] = traceback.format_exc()[-2500:]
print('RESULT ' + json.dumps(out, ensure_ascii=False), file=sys.__stdout__, flush=True)
