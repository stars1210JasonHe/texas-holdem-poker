"""Drives app.py through flask_socketio's test client, the same socket events the browser UI sends.

Not a pytest file (no test_ prefix): tests/test_mode_headsup.py and tests/test_mode_sng.py run it in a
subprocess whose cwd is a temp dir, because app.py opens its SQLite files by relative path.
Prints one JSON line 'RESULT {...}' at the end.

usage: python tests/socket_driver.py headsup|sng
"""
import json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))   # bot "thinking" delays, shortened

import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    import app as A

mode = sys.argv[1]
SNG_SCHEDULE = '10/20, 20/40, 50/100, 100/200, 250/500'
out = {'mode': mode, 'errors': []}


def drain(c, sink):
    for ev in c.get_received():
        sink.append(ev)
        if ev['name'] == 'error':
            out['errors'].append(ev['args'][0].get('message'))
    return sink


def run():
    c = A.socketio.test_client(A.app)
    events = []
    c.emit('register_player', {'nickname': 'Tester' + mode})
    drain(c, events)
    me = next(e['args'][0]['player_id'] for e in events if e['name'] == 'register_response')
    req = {'title': f'{mode} room', 'small_blind': 10, 'big_blind': 20, 'max_players': 2,
           'initial_chips': 200, 'game_mode': 'blinds', 'bots': {'beginner': 1}}
    if mode == 'sng':
        # 3 seats, 2 entrants: a free seat, so the late-entry guard (not 'room full') is what refuses add_bot
        req.update(tournament=True, hands_per_level=2, blind_schedule=SNG_SCHEDULE, max_players=3,
                   initial_chips=500)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', req)
    drain(c, events)
    created = [e['args'][0] for e in events if e['name'] == 'room_created']
    out['room_created'] = bool(created and created[0].get('success'))
    if not out['room_created']:
        return
    tid = created[0]['table_id']
    table = A.tables[tid]
    out['max_players'] = table.max_players
    out['seated'] = len(table.players)
    out['bots'] = sum(p.is_bot for p in table.players)
    out['tournament'] = table.tournament is not None

    hands_ended = 0
    cards_seen = []
    blinds_seen = []
    game_over = None
    target_hands = 1 if mode == 'headsup' else 999
    deadline = time.time() + (60 if mode == 'headsup' else 240)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
        if mode == 'sng':
            c.emit('add_bot', {'level': 'beginner'})   # tournament running: must be refused
        while time.time() < deadline and hands_ended < target_hands and game_over is None:
            _real_sleep(0.02)
            new = drain(c, [])
            events.extend(new)
            for e in new:
                if e['name'] == 'your_cards':
                    cards_seen.append(len(e['args'][0]['hole_cards']))
                if e['name'] in ('hand_started', 'new_hand_started'):
                    st = e['args'][0].get('table', e['args'][0])
                    blinds_seen.append((st['hand_number'], st['small_blind'], st['big_blind']))
                if e['name'] == 'hand_ended':
                    hands_ended += 1
                if e['name'] == 'show_next_round_vote' and hands_ended < target_hands:
                    c.emit('vote_next_round', {'table_id': tid})
                if e['name'] == 'game_over':
                    game_over = e['args'][0]
            cur = table.get_current_player()
            if cur is not None and cur.id == me and table.game_stage.value not in ('finished', 'waiting'):
                # passive (call / check): the tournament ends because blinds rise, which is what we test
                act = 'call' if table.current_bet > cur.current_bet else 'check'
                c.emit('player_action', {'action': act, 'amount': 0})
    out['hands_ended'] = hands_ended
    out['your_cards_counts'] = cards_seen
    out['blinds_seen'] = blinds_seen
    out['stage'] = table.game_stage.value
    out['chips_total'] = sum(p.chips for p in table.players)
    out['seated_after'] = len(table.players)
    if game_over is not None:
        out['game_over'] = game_over
    if table.tournament is not None:
        out['tournament_state'] = table.tournament.to_dict()
    c.disconnect()


try:
    run()
except Exception as e:  # report, never a silent empty result
    import traceback
    out['exception'] = traceback.format_exc()
print('RESULT ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
