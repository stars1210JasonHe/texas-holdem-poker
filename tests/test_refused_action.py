"""A refused action gives the turn back. The page hides its buttons when it sends an action; the server used to answer a refused one
(a raise below the minimum) with nothing, so the buttons never came back and the table waited forever (found 2026-12-22 by playing)."""
import json, os, subprocess, sys, textwrap

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = textwrap.dedent('''
    import contextlib, io, json, os, sys, time
    sys.path.insert(0, REPO)
    quiet = lambda: contextlib.redirect_stdout(io.StringIO())
    with quiet():
        import app as A
        cs = [A.socketio.test_client(A.app) for _ in range(2)]
        for i, c in enumerate(cs):
            c.emit('register_player', {'nickname': 'Ref%d' % i})
        cs[0].emit('create_table', {'title': 'ref', 'small_blind': 10, 'big_blind': 20, 'max_players': 2,
                                    'initial_chips': 1000, 'game_mode': 'blinds'})
        table = next(iter(A.tables.values()))
        cs[1].emit('join_table', {'table_id': table.id})
        cs[0].emit('start_hand')
        actor = table.get_current_player()
        by_name = {'Ref0': cs[0], 'Ref1': cs[1]}
        mine, other = by_name[actor.nickname], next(c for n, c in by_name.items() if n != actor.nickname)
        mine.get_received(); other.get_received()

        def act(c, action, amount=0):
            c.emit('player_action', {'action': action, 'amount': amount})
            return [(e['name'], e['args'][0] if e['args'] else None) for e in c.get_received()]
        low = act(mine, 'raise', 21)
        still = table.get_current_player().id == actor.id
        wrong_turn = act(other, 'call')
        ok = act(mine, 'raise', 60)
        moved = table.get_current_player().id != actor.id
    turn = next((d for n, d in low if n == 'your_turn'), None)
    print('RESULT ' + json.dumps({
        'low': [n for n, _ in low], 'legal': bool(turn and turn.get('legal_actions')), 'still': still,
        'why': next((d.get('message') for n, d in low if n == 'error'), None),
        'wrong_turn': [n for n, _ in wrong_turn], 'ok': [n for n, _ in ok], 'moved': moved}), flush=True)
    os._exit(0)
''')


def test_refused_raise_gives_the_turn_back(tmp_path):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert out['still'], out                                  # the refused raise did not use up the turn
    assert out['low'] == ['your_turn', 'error'], out          # buttons back first, the reason last (the newest notice is the one shown)
    assert out['legal'] and out['why'], out
    assert out['wrong_turn'] == [], out                       # not their turn: silent, as before
    assert 'action_processed' in out['ok'] and out['moved'], out
