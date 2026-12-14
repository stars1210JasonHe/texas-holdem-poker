"""Card visibility over the real socket paths: every payload app.py emits, as each client receives it.

Not a pytest file: tests/test_card_visibility_socket.py runs it in a subprocess with a temp cwd (the SQLite files
are relative to the cwd). Prints one JSON line 'RESULT {...}'.

Clients: two seated humans (A, B) and a spectator (S: logged in, not seated, joined the room through
get_table_state). For NLHE, Short Deck and PLO:
  - humans only: hand 1 is checked/called down to a real showdown; hand 2 ends with a fold;
  - with bots: A and two bots play three hands (A checks or calls), so the bot paths (per-action broadcast,
    your_turn, hand end from the bot thread) are covered too.
After every step all received events are drained and every card object in them is classified against the
engine's real cards at that moment:
  - the receiver's own hole cards, or board cards: fine;
  - another player's hole card: fine only after a real showdown (two or more players not folded at the end of the
    hand) in a hand_ended event or a table state at the finished/showdown street; otherwise a LEAK;
  - a card that is nobody's and not on the board (a deck card): UNEXPECTED.
Also: every contract state found validates and its viewer is the receiver or null; your_cards carries down_cards;
your_turn carries legal_actions; table_from_db_row goes through the family registry.
"""
import contextlib, io, json, os, sys, time, traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02) if s < 10 else s)

with contextlib.redirect_stdout(io.StringIO()):
    import app as A
from poker_engine.player import PlayerStatus
from poker_engine.table import GameStage

try:
    from poker_engine.state_contract import validate_state
except ImportError:            # the commit before the contract: the scan still runs, the contract checks report
    validate_state = None

out = {'leaks': [], 'unexpected': [], 'invalid_states': [], 'foreign_viewer': [], 'errors': [],
       'events': 0, 'cards': 0, 'shown_seen': 0, 'states': 0, 'state_missing': 0,
       'your_cards': 0, 'your_cards_with_down_cards': 0, 'your_turn': 0, 'your_turn_with_legal': 0,
       'scenarios': []}

STATE_EVENTS_AFTER_SHOWDOWN = ('hand_ended',)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def client(nick):
    c = A.socketio.test_client(A.app)
    quiet(c.emit, 'register_player', {'nickname': nick})
    pid = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    return c, pid


def card_key(c):
    return (c['suit'], c['value'])


def walk_cards(obj, path='$'):
    if isinstance(obj, dict):
        if set(obj) >= {'suit', 'rank', 'value'}:
            yield path, card_key(obj)
        for k, v in obj.items():
            yield from walk_cards(v, f'{path}.{k}')
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from walk_cards(v, f'{path}[{i}]')


def walk_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_dicts(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from walk_dicts(v)


def truth(table):
    """The engine's cards now, and whether this hand reached a real showdown."""
    holes = {p.id: {(c.suit.value, c.rank.numeric_value) for c in p.hole_cards} for p in table.players}
    board = {(c.suit.value, c.rank.numeric_value) for c in table.community_cards}
    dealt = [p for p in table.players if len(p.hole_cards) == table.variant.hole_cards]
    live = [p for p in dealt if p.status != PlayerStatus.FOLDED]
    showdown = table.game_stage == GameStage.FINISHED and len(live) >= 2
    return holes, board, ({p.id for p in live} if showdown else set())


def stage_of(payload):
    """The street a table-state payload says it is at (legacy key or contract)."""
    for d in walk_dicts(payload):
        if 'game_stage' in d:
            return d['game_stage']
        if 'street' in d and isinstance(d['street'], dict):
            return d['street'].get('name')
    return None


def classify(event, viewer_id, holes, board, shown, sink):
    name, args = event['name'], event['args']
    payload = args[0] if args else None
    after_showdown = bool(shown) and (name in STATE_EVENTS_AFTER_SHOWDOWN
                                      or stage_of(payload) in ('finished', 'showdown'))
    for path, key in walk_cards(payload):
        sink['cards'] += 1
        if key in board or key in holes.get(viewer_id, ()):
            continue
        owner = next((pid for pid, h in holes.items() if key in h), None)
        if owner is None:
            sink['unexpected'].append([name, path, list(key)])
        elif after_showdown and owner in shown:
            sink['shown_seen'] += 1
        else:
            sink['leaks'].append([name, path, list(key), owner, viewer_id])


def check_event(event, viewer_id, holes, board, shown):
    out['events'] += 1
    classify(event, viewer_id, holes, board, shown, out)
    payload = event['args'][0] if event['args'] else None
    if event['name'] == 'your_cards':
        out['your_cards'] += 1
        out['your_cards_with_down_cards'] += isinstance(payload, dict) and 'down_cards' in payload
    if event['name'] == 'your_turn':
        out['your_turn'] += 1
        out['your_turn_with_legal'] += isinstance(payload, dict) and isinstance(payload.get('legal_actions'), list)
    for d in walk_dicts(payload):
        if 'game_stage' in d and 'players' in d and 'state' not in d:
            out['state_missing'] += 1
        if 'schema_version' in d and validate_state is not None:
            out['states'] += 1
            errs = validate_state(d)
            if errs:
                out['invalid_states'].append([event['name'], errs[:3]])
            if d.get('viewer') not in (None, viewer_id):
                out['foreign_viewer'].append([event['name'], d.get('viewer'), viewer_id])


def drain(table, clients):
    holes, board, shown = truth(table)
    for name, (c, pid) in clients.items():
        for ev in c.get_received():
            if ev['name'] == 'error':
                out['errors'].append([name, ev['args'][0].get('message') if ev['args'] else None])
            check_event(ev, pid, holes, board, shown)


def act_for(table, clients):
    """The human to act checks when nothing is owed, else calls."""
    p = table.get_current_player()
    if p is None or p.is_bot:
        return False
    c = next(c for c, pid in clients.values() if pid == p.id)
    owe = table.current_bet - p.current_bet
    quiet(c.emit, 'player_action', {'action': 'check' if owe == 0 else 'call', 'amount': 0})
    return True


def fold_for(table, clients):
    p = table.get_current_player()
    c = next(c for c, pid in clients.values() if pid == p.id)
    quiet(c.emit, 'player_action', {'action': 'fold', 'amount': 0})


def wait(cond, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        _real_sleep(0.02)
    return False


def setup(variant, tag, bots=None):
    a = client(f'A{tag}')
    req = {'title': f'vis {tag}', 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
           'initial_chips': 1000, 'game_mode': 'blinds', 'variant': variant}
    if bots:
        req['bots'] = bots
    quiet(a[0].emit, 'create_table', req)
    made = next(e['args'][0] for e in a[0].get_received() if e['name'] == 'room_created')
    tid = made['table_id']
    clients = {'A': a}
    if not bots:
        b = client(f'B{tag}')
        quiet(b[0].emit, 'join_table', {'table_id': tid, 'position': 2})
        clients['B'] = b
    s = client(f'S{tag}')
    quiet(s[0].emit, 'get_table_state', {'table_id': tid})
    clients['S'] = s
    table = A.tables[tid]
    drain(table, clients)
    return tid, table, clients


def humans_only(variant):
    tid, table, clients = setup(variant, f'h_{variant}')
    quiet(clients['A'][0].emit, 'start_hand')
    wait(lambda: table.game_stage == GameStage.PRE_FLOP)
    _real_sleep(0.1)
    drain(table, clients)
    steps = 0
    while table.game_stage != GameStage.FINISHED and steps < 30:       # hand 1: check/call to a showdown
        steps += 1
        act_for(table, clients)
        drain(table, clients)
    sd = bool(truth(table)[2])
    _real_sleep(0.1)
    drain(table, clients)
    for name in ('A', 'B'):                                              # hand 2: the first to act folds
        quiet(clients[name][0].emit, 'vote_next_round', {'table_id': tid})
    wait(lambda: table.game_stage == GameStage.PRE_FLOP)
    _real_sleep(0.1)
    drain(table, clients)
    hand2 = table.hand_number
    fold_for(table, clients)
    drain(table, clients)
    fold_win = table.game_stage == GameStage.FINISHED and table.hand_number == hand2
    out['scenarios'].append({'variant': variant, 'kind': 'humans', 'showdown': sd, 'fold_win': fold_win})


def with_bots(variant):
    tid, table, clients = setup(variant, f'b_{variant}', bots={'beginner': 2})
    quiet(clients['A'][0].emit, 'start_hand')
    hands = 0
    for _ in range(3):
        start = table.hand_number
        deadline = time.time() + 60
        while time.time() < deadline:
            if table.game_stage == GameStage.FINISHED:
                break
            if not act_for(table, clients):
                _real_sleep(0.03)
            drain(table, clients)
        if table.game_stage != GameStage.FINISHED:
            out['errors'].append([variant, f'bot hand {start} did not finish'])
            break
        _real_sleep(0.2)
        drain(table, clients)
        hands += 1
        if len([p for p in table.players if p.chips > 0]) < 2:
            break
        quiet(clients['A'][0].emit, 'vote_next_round', {'table_id': tid})
        wait(lambda: table.hand_number > start and table.game_stage != GameStage.FINISHED)
    _real_sleep(0.2)
    drain(table, clients)
    out['scenarios'].append({'variant': variant, 'kind': 'bots', 'hands': hands})


def planted_control():
    """Known positive for the classifier: B's hole card planted in an event A receives must be flagged."""
    tid, table, clients = setup('nlhe', 'ctl')
    quiet(clients['A'][0].emit, 'start_hand')
    wait(lambda: table.game_stage == GameStage.PRE_FLOP)
    _real_sleep(0.1)
    drain(table, clients)
    holes, board, shown = truth(table)
    b_card = table.get_player(clients['B'][1]).hole_cards[0].to_dict()
    sink = {'cards': 0, 'leaks': [], 'unexpected': [], 'shown_seen': 0}
    ev = {'name': 'table_updated', 'args': [{**table.get_table_state(), 'planted': [b_card]}]}
    classify(ev, clients['A'][1], holes, board, shown, sink)
    deck_card = table.deck.cards[0].to_dict() if getattr(table.deck, 'cards', None) else None
    if deck_card:
        classify({'name': 'x', 'args': [{'planted': deck_card}]}, clients['A'][1], holes, board, shown, sink)
    out['control'] = {'leak_flagged': len(sink['leaks']) == 1 and sink['leaks'][0][3] == clients['B'][1],
                      'deck_card_flagged': deck_card is None or len(sink['unexpected']) == 1}
    fold_for(table, clients)
    drain(table, clients)


def registry_dispatch():
    """table_from_db_row builds the room through the family registry (a substituted engine class is used)."""
    try:
        from poker_engine import families
    except ImportError as e:
        out['registry'] = f'no registry: {e}'
        return
    a = client('Reg')
    quiet(a[0].emit, 'create_table', {'title': 'reg', 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                                      'initial_chips': 1000, 'game_mode': 'blinds', 'variant': 'plo'})
    tid = next(e['args'][0]['table_id'] for e in a[0].get_received() if e['name'] == 'room_created')
    row = A.db.get_table(tid)
    base = families.engine_class('holdem')

    class Marked(base):
        pass

    families.register('holdem', Marked)
    try:
        t = A.table_from_db_row(row)
    finally:
        families.register('holdem', base)
    out['registry'] = {'used_registry': type(t) is Marked, 'variant': t.variant.name}


def run():
    for variant in ('nlhe', 'short_deck', 'plo'):
        humans_only(variant)
        with_bots(variant)
    planted_control()
    registry_dispatch()


try:
    run()
except Exception:
    out['crash'] = traceback.format_exc()[-1500:]
out['leaks'] = out['leaks'][:20]
out['unexpected'] = out['unexpected'][:20]
out['invalid_states'] = out['invalid_states'][:10]
out['foreign_viewer'] = out['foreign_viewer'][:10]
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
print('RESULT ' + json.dumps(out, ensure_ascii=False), flush=True)
os._exit(0)
