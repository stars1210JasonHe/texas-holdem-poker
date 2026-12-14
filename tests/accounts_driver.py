"""WS5 accounts: drives app.py through Flask and Socket.IO test clients (with cookie jars) and records what happened.
One scenario per process: settings (POKER_NAME_CLAIM, POKER_REQUIRE_ACCOUNTS, POKER_RECONNECT_GRACE ...) are read at
import. Every check records status codes / outcomes instead of raising, so the same script also measures the code
before accounts existed (where the new endpoints answer 404).

usage: python tests/accounts_driver.py <scenario> [args]   (run in a temp cwd)  -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A

SCENARIO = sys.argv[1]
out = {'scenario': SCENARIO}


def web():
    return A.app.test_client()


def csrf(c):
    r = c.get('/api/me')
    body = r.get_json(silent=True) or {}
    return body.get('csrf', '')


def post(c, path, body):
    r = c.post(path, json=body, headers={'X-CSRF-Token': csrf(c)})
    return r.status_code, (r.get_json(silent=True) or {})


def me(c):
    r = c.get('/api/me')
    return (r.get_json(silent=True) or {}).get('user') if r.status_code == 200 else None


def sock(c=None):
    return A.socketio.test_client(A.app, flask_test_client=c) if c is not None else A.socketio.test_client(A.app)


def register(s, nickname):
    """register_player on socket s -> ('ok', player_id) or ('error', code/message)."""
    s.get_received()
    s.emit('register_player', {'nickname': nickname})
    for e in s.get_received():
        if e['name'] == 'register_response':
            return ('ok', e['args'][0]['player_id'])
        if e['name'] == 'error':
            a = e['args'][0]
            return ('error', a.get('code') or a.get('message'))
    return ('none', None)


def guest(nickname):
    """A browser that entered as a guest name (cookie when the server sets one) with a registered socket."""
    c = web()
    post(c, '/api/join', {'nickname': nickname})
    s = sock(c)
    status, pid = register(s, nickname)
    assert status == 'ok', (status, pid)
    return c, s, pid


def room_with_bot(c, s, title='r'):
    s.emit('create_table', {'title': title, 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                            'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
    tid = next(e['args'][0]['table_id'] for e in s.get_received() if e['name'] == 'room_created')
    return tid


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


try:
    with contextlib.redirect_stdout(io.StringIO()):
        if SCENARIO == 'live_name':
            # Dora is a guest connected in the lobby, not seated anywhere: only her socket holds the name
            cd_, sd, dora = guest('Dora')
            out['dora_seated'] = any(t.get_player(dora) for t in A.tables.values())
            out['lobby_name_taken'] = register(sock(), 'Dora')
            out['lobby_name_join'] = post(web(), '/api/join', {'nickname': 'Dora'})[0]
            # Alice is a guest seated in a hand that is being played
            ca, sa, alice = guest('Alice')
            tid = room_with_bot(ca, sa)
            sa.emit('start_hand')
            sa.get_received()
            table = A.tables[tid]
            out['hand_live'] = A.hand_unsettled(table)
            # another browser types Alice's name while she is connected
            out['taken_while_connected'] = register(sock(), 'Alice')
            out['join_while_connected'] = post(web(), '/api/join', {'nickname': 'Alice'})[0]
            # Alice's page reloads: same cookie, new socket
            sr = sock(ca)
            out['same_cookie_reconnect'] = register(sr, 'Alice')
            out['alice_id_ok'] = out['same_cookie_reconnect'] == ('ok', alice)
            # Alice disconnects (both tabs); her seat is still in the unsettled hand and is all that holds the name
            sa.disconnect()
            sr.disconnect()
            out['alice_sockets_left'] = sum(1 for i in A.player_sessions.values()
                                            if isinstance(i, dict) and i.get('player_id') == alice)
            out['hand_still_live'] = A.hand_unsettled(table)
            out['taken_in_grace_mid_hand'] = register(sock(), 'Alice')
            out['same_cookie_in_grace'] = register(sock(ca), 'Alice')

        elif SCENARIO == 'free_name':
            # Carol sits at a table with no hand dealt and leaves (grace 0.3 s); the name is free again
            cc, sc, carol = guest('Carol')
            room_with_bot(cc, sc, 'free')
            sc.disconnect()
            time.sleep(0.8)
            out['retaken_after_grace'] = register(sock(), 'Carol')
            out['same_id'] = out['retaken_after_grace'] == ('ok', carol)

        elif SCENARIO == 'per_player_api':
            ca, sa, alice = guest('Alice')
            tid = room_with_bot(ca, sa)
            sa.emit('start_hand')
            sa.get_received()
            body = {'table_id': tid, 'player_id': alice}
            anon = web()
            out['wp_anon_no_csrf'] = anon.post('/api/win_probability', json=body).status_code
            out['wp_anon'] = post(anon, '/api/win_probability', body)[0]
            cb, sb, bob = guest('Bob')
            out['wp_other_session'] = post(cb, '/api/win_probability', body)[0]
            out['wp_own'] = post(ca, '/api/win_probability', body)[0]
            out['wp_own_no_id'] = post(ca, '/api/win_probability', {'table_id': tid})[0]
            for name in ('player_showdown_summary', 'player_showdown_history'):
                out[f'{name}_anon'] = web().get(f'/api/{name}/{alice}').status_code
                out[f'{name}_other'] = cb.get(f'/api/{name}/{alice}').status_code
                out[f'{name}_own'] = ca.get(f'/api/{name}/{alice}').status_code

        elif SCENARIO == 'table_players':
            # the seat list for the seat picker, asked by an anonymous caller while a hand is being played
            ca, sa, alice = guest('Alice')
            tid = room_with_bot(ca, sa)
            sa.emit('start_hand')
            sa.get_received()
            table = A.tables[tid]
            out['hand_live'] = A.hand_unsettled(table)
            out['engine_hole_cards'] = {p.id: len(p.hole_cards) for p in table.players}
            r = web().get(f'/api/table_players?table_id={tid}')
            out['status'] = r.status_code
            rows = (r.get_json(silent=True) or {}).get('players') or []
            out['seats'] = len(rows)
            out['rows_with_cards'] = [x.get('player_id') for x in rows if x.get('hole_cards')]
            out['row_keys'] = sorted(set().union(*(x.keys() for x in rows))) if rows else []

        elif SCENARIO == 'grace_name':
            # a guest seated at a cash table between hands drops out: inside the reconnect grace her seat and chips
            # are still hers (POKER_RECONNECT_GRACE set short by the test)
            c, s, eve = guest('Eve')
            s.emit('create_table', {'title': 'g', 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                                    'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
            tid = next(e['args'][0]['table_id'] for e in s.get_received() if e['name'] == 'room_created')
            t = A.tables[tid]
            out['hand_unsettled'] = A.hand_unsettled(t)
            s.disconnect()
            time.sleep(0.2)
            out['seated_chips_after_drop'] = getattr(t.get_player(eve), 'chips', None)
            c2 = web()
            out['stranger_join_in_grace'] = post(c2, '/api/join', {'nickname': 'Eve'})[0]
            out['stranger_socket_in_grace'] = register(sock(c2), 'Eve')
            s_back = sock(c)                                                    # control: her own browser
            out['owner_back_in_grace'] = register(s_back, 'Eve')
            s_back.disconnect()   # gone again (the first drop's timer still runs: removal ~grace after drop 1)
            time.sleep(0.2)
            out['stranger_socket_regrace'] = register(sock(web()), 'Eve')
            # the pending-departure clause alone (state set directly: grace over, departure waiting for its hand)
            saved = A.absent_until.get(eve)
            A.absent_until[eve] = 0.0
            A.pending_departures.setdefault(tid, set()).add(eve)
            out['live_use_pending_only'] = A.name_in_live_use(eve)
            A.pending_departures[tid].discard(eve)
            out['live_use_neither'] = A.name_in_live_use(eve)                    # control
            A.absent_until[eve] = saved
            time.sleep(float(os.environ['POKER_RECONNECT_GRACE']) + 1.5)       # control: the grace runs out
            out['seated_after_grace'] = t.get_player(eve) is not None
            c3 = web()
            out['stranger_join_after_grace'] = post(c3, '/api/join', {'nickname': 'Eve'})[0]

        elif SCENARIO == 'hardening':
            c = web()
            csrf(c)
            out['csrf_non_ascii'] = c.post('/api/join', json={'nickname': 'Zed'},
                                           headers={'X-CSRF-Token': 'caf\u00e9'}).status_code
            out['csrf_right'] = post(c, '/api/join', {'nickname': 'Zed'})[0]          # control
            import auth as _auth
            lim = _auth.RateLimiter(2, 60, max_keys=3)
            for i in range(10):
                lim.fail(('ip', f'name{i}'), now=1000.0 + i)
            out['limiter_keys'] = len(lim._fails)
            out['limiter_newest_kept'] = ('ip', 'name9') in lim._fails
            lim2 = _auth.RateLimiter(2, 60, max_keys=3)                               # control: a hot key stays
            lim2.fail(('ip', 'hot'), now=1000.0)
            lim2.fail(('ip', 'hot'), now=1001.0)
            out['limiter_hot_blocked'] = lim2.blocked(('ip', 'hot'), now=1002.0)
            _auth.login_limit._fails.clear()
            post(web(), '/api/login', {'nickname': 'x' * 5000, 'password': 'whatever-123'})
            out['login_key_lengths'] = [len(k[1]) for k in _auth.login_limit._fails]

        elif SCENARIO == 'card_tracking_removed':
            # the card-tracking helper is gone: no endpoint, no button on any page (a seated player's table page too)
            ca, sa, alice = guest('Alice')
            tid = room_with_bot(ca, sa)
            out['endpoint'] = post(ca, '/api/card_tracking', {'table_id': tid})[0]
            out['control_endpoint'] = post(ca, '/api/win_probability', {'table_id': tid})[0]
            pages = {p: ca.get(p) for p in ('/', '/lobby', f'/table/{tid}')}
            out['pages'] = {p: r.status_code for p, r in pages.items()}
            out['pages_with_button'] = [p for p, r in pages.items() if 'cardHelperBtn' in r.get_data(as_text=True)]
            out['pages_with_control'] = [p for p, r in pages.items() if 'startHandBtn' in r.get_data(as_text=True)]

        elif SCENARIO == 'account':
            c1 = web()
            out['join'] = post(c1, '/api/join', {'nickname': 'Ann'})[0]
            out['register_own_guest'] = post(c1, '/api/register', {'nickname': 'Ann', 'password': 'correct-horse'})[0]
            ann = (me(c1) or {}).get('id')
            out['me_account'] = bool((me(c1) or {}).get('account'))
            from database import db
            row = db.get_user(ann) if ann else {}
            out['hash_scheme'] = (row.get('password_hash') or '')[:7]
            out['hash_has_password'] = 'correct-horse' in (row.get('password_hash') or '')
            out['other_join_account_name'] = post(web(), '/api/join', {'nickname': 'Ann'})
            out['socket_without_cookie'] = register(sock(), 'Ann')
            c2 = web()
            csrf_before = csrf(c2)
            out['login'] = post(c2, '/api/login', {'nickname': 'Ann', 'password': 'correct-horse'})[0]
            out['csrf_rotated_at_login'] = csrf(c2) != csrf_before
            s2 = sock(c2)
            out['socket_with_cookie'] = register(s2, 'somebody-else')
            out['socket_is_ann'] = out['socket_with_cookie'] == ('ok', ann)
            # forged / tampered cookie
            c3 = web()
            jar = c2.get_cookie('session')
            c3.set_cookie('session', (jar.value[:-3] + 'AAA') if jar else 'x')
            out['tampered_cookie_user'] = me(c3)
            # password change on c1: c2's session and socket end, c1 continues
            c4 = web()
            post(c4, '/api/login', {'nickname': 'Ann', 'password': 'correct-horse'})
            s4 = sock(c4)
            register(s4, 'Ann')
            out['pw_change'] = post(c1, '/api/password', {'old_password': 'correct-horse',
                                                         'new_password': 'battery-staple'})[0]
            out['c1_after_pw'] = bool(me(c1))
            out['c2_after_pw'] = bool(me(c2))
            out['s2_connected_after_pw'] = s2.is_connected()
            out['old_password_login'] = post(web(), '/api/login', {'nickname': 'Ann', 'password': 'correct-horse'})[0]
            # logout ends this login's socket only
            c5 = web()
            post(c5, '/api/login', {'nickname': 'Ann', 'password': 'battery-staple'})
            s5 = sock(c5)
            register(s5, 'Ann')
            c6 = web()
            post(c6, '/api/login', {'nickname': 'Ann', 'password': 'battery-staple'})
            s6 = sock(c6)
            register(s6, 'Ann')
            out['logout'] = post(c5, '/api/logout', {})[0]
            out['c5_after_logout'] = bool(me(c5))
            out['s5_connected_after_logout'] = s5.is_connected()
            out['s6_connected_after_other_logout'] = s6.is_connected()
            # CSRF: a token from another session is refused
            r = c6.post('/api/logout', json={}, headers={'X-CSRF-Token': csrf(web())})
            out['foreign_csrf'] = r.status_code
            out['cookie_for_restart'] = c6.get_cookie('session').value if c6.get_cookie('session') else None

        elif SCENARIO == 'after_restart':
            c = web()
            c.set_cookie('session', sys.argv[2])
            out['user_after_restart'] = (me(c) or {}).get('nickname')

        elif SCENARIO == 'rate_limit':
            c = web()
            post(c, '/api/join', {'nickname': 'Rae'})
            post(c, '/api/register', {'nickname': 'Rae', 'password': 'right-password'})
            att = web()
            out['wrong'] = [post(att, '/api/login', {'nickname': 'Rae', 'password': f'wrong-{i}xx'})[0]
                            for i in range(6)]
            out['right_while_limited'] = post(att, '/api/login', {'nickname': 'Rae', 'password': 'right-password'})[0]

        elif SCENARIO == 'claim':
            from database import db
            import manage
            old = db.create_user('Oldtimer')                  # a name from before accounts
            with db.get_connection() as conn:
                conn.execute('UPDATE users SET chips = 4321 WHERE id = ?', (old,))
                conn.commit()
            c1 = web()
            out['no_code'] = post(c1, '/api/register', {'nickname': 'Oldtimer', 'password': 'pw-12345678'})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                out['cli_rc'] = manage.main(['claim-code', 'Oldtimer'])
            code = buf.getvalue().strip().splitlines()[-1] if buf.getvalue().strip() else ''
            out['wrong_code'] = post(c1, '/api/register', {'nickname': 'Oldtimer', 'password': 'pw-12345678',
                                                          'claim_code': 'not-the-code'})[0]
            out['right_code'] = post(c1, '/api/register', {'nickname': 'Oldtimer', 'password': 'pw-12345678',
                                                          'claim_code': code})[0]
            u = me(c1) or {}
            out['kept_id'] = u.get('id') == old
            out['kept_chips'] = u.get('chips')
            out['code_reused'] = post(web(), '/api/register', {'nickname': 'Oldtimer', 'password': 'pw-87654321',
                                                              'claim_code': code})[0]

        elif SCENARIO == 'require_accounts':
            s = sock()
            out['socket_without_session_connected'] = s.is_connected()
            out['guest_join'] = post(web(), '/api/join', {'nickname': 'Gus'})[0]
            c = web()
            out['register'] = post(c, '/api/register', {'nickname': 'Acc', 'password': 'pw-12345678'})[0]
            s_acc = sock(c)
            out['socket_with_session_connected'] = s_acc.is_connected()
            # the account's sessions are voided elsewhere (manage.py reset-password bumps the epoch, another process):
            # the open socket must not fall back to a guest name
            from database import db as _db
            out['stale_register_account'] = register(s_acc, 'Acc')
            uid = out['stale_register_account'][1] if out['stale_register_account'][0] == 'ok' else None
            if uid:
                _db.bump_session_epoch(uid)
            out['stale_session_as_guest'] = register(s_acc, 'Guesty')
        elif SCENARIO == 'origins':
            # the engine.io handshake through the whole WSGI stack (Socket.IO's own origin check), per Origin header
            def handshake(origin):
                h = {'Origin': origin} if origin else {}
                r = web().get('/socket.io/?EIO=4&transport=polling', headers=h, base_url='http://localhost')
                out.setdefault('bodies', {})[origin or '-'] = r.get_data(as_text=True)[:80]
                return r.status_code
            out['no_origin'] = handshake(None)
            out['same_origin'] = handshake('http://localhost')
            out['foreign_origin'] = handshake('http://evil.example')
            out['listed_origin'] = handshake('http://friend.example')
        else:
            raise SystemExit(f'unknown scenario {SCENARIO}')
except Exception:
    import traceback
    out['exception'] = traceback.format_exc()[-2500:]
print('RESULT ' + json.dumps(out, ensure_ascii=False, default=str), file=sys.__stdout__, flush=True)
