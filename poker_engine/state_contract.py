"""
Client state contract, schema version 1.

Every table state sent to a browser (Table.get_table_state) carries the contract under the key ``state``.
The older top-level keys (``game_stage``, ``community_cards``, ``players[*].hole_cards``, ``min_raise_to``,
``max_raise_to``, ...) are still sent unchanged for older clients; new code reads ``state``.

The shape is the same for every game family, so one client can render Hold'em games (NLHE, Short Deck, PLO),
Stud games (seven-card stud, stud hi-lo, razz) and Draw games (2-7 triple draw, badugi). Only the Hold'em family
has an engine today; ``stud`` and ``draw`` are reserved and their street names are fixed here so their engines
emit the same shape.

    {
      "schema_version": 1,
      "family": "holdem",                 # holdem | stud | draw
      "variant": "nlhe",                  # Variant.name
      "hand_number": 3,
      "street": {"index": 2, "name": "flop"},   # index = position in STREETS[family]
      "board": [card, ...],               # community cards; always [] for families without a board
      "pot": 120, "current_bet": 40,
      "to_act": "p2" | null,              # player whose turn it is
      "legal_actions": [action, ...],     # what to_act may do now; [] when nobody is to act
      "viewer": "p1" | null,              # whose private view this is; null = spectator / room broadcast
      "seats": [seat, ...]
    }

    card   = {"suit": "♥", "rank": "A", "value": 14}          (Card.to_dict)
    seat   = the existing player fields (id, nickname, chips, status, current_bet, total_bet, is_dealer,
             is_small_blind, is_big_blind, has_acted, is_bot, [bot_level]) plus
             {"player_id": "p1", "seat": 0 | null,
              "up_cards":   [card, ...],   # face up, visible to everyone (stud); [] for holdem and draw
              "down_cards": [card, ...] | null,
                                           # face-down cards: a list only for the seat's owner (viewer) or when
                                           # the cards were shown at showdown (shown = true); null otherwise
              "down_count": 2,             # live face-down cards held (0 once folded); always sent
              "draw_count": null | int,    # cards exchanged on the last draw (draw family); null otherwise
              "shown": false}              # true when this seat's down cards were shown at showdown
    action = {"type": "fold"} | {"type": "check"}
           | {"type": "call", "amount": n}         # n = amount owed; a player with fewer chips calls all-in
           | {"type": "bet" | "raise", "min": a, "max": b}
                                                   # totals this street ("bet/raise to"); b = all chips means all-in
           | {"type": "all_in", "amount": n}       # n = total this street after going all-in
           reserved for later families:
           | {"type": "bring_in", "amount": n} | {"type": "complete", "min": a, "max": b}     (stud)
           | {"type": "draw", "min": a, "max": b} | {"type": "stand_pat"}                  (draw: cards to discard)

Visibility rule (the reason this module exists): a seat's down cards reach a client only if that client is the
seat's owner, or the cards were shown at a showdown. validate_state() checks the shape and that rule as far as the
payload itself can tell (down_cards set => viewer or shown); the tests compare against the engine's real cards.

A change to the shape that an existing client could misread bumps SCHEMA_VERSION.
"""

from typing import Dict, List, Optional

SCHEMA_VERSION = 1

FAMILY_HOLDEM = 'holdem'
FAMILY_STUD = 'stud'
FAMILY_DRAW = 'draw'
FAMILIES = (FAMILY_HOLDEM, FAMILY_STUD, FAMILY_DRAW)

# Streets per family, in order; street.index is the position in this tuple.
STREETS = {
    FAMILY_HOLDEM: ('waiting', 'pre_flop', 'flop', 'turn', 'river', 'showdown', 'finished'),
    FAMILY_STUD: ('waiting', 'third_street', 'fourth_street', 'fifth_street', 'sixth_street', 'seventh_street',
                  'showdown', 'finished'),
    # one betting round before the first draw, then one after each of the three draws (badugi uses the same)
    FAMILY_DRAW: ('waiting', 'pre_draw', 'first_draw', 'second_draw', 'third_draw', 'showdown', 'finished'),
}

# families that deal community cards
HAS_BOARD = {FAMILY_HOLDEM: True, FAMILY_STUD: False, FAMILY_DRAW: False}

# action type -> the fields it carries (besides "type")
ACTION_FIELDS = {
    'fold': (), 'check': (), 'stand_pat': (),
    'call': ('amount',), 'all_in': ('amount',), 'bring_in': ('amount',),
    'bet': ('min', 'max'), 'raise': ('min', 'max'), 'complete': ('min', 'max'), 'draw': ('min', 'max'),
}
FAMILY_ACTIONS = {
    FAMILY_HOLDEM: {'fold', 'check', 'call', 'bet', 'raise', 'all_in'},
    FAMILY_STUD: {'fold', 'check', 'call', 'bet', 'raise', 'all_in', 'bring_in', 'complete'},
    FAMILY_DRAW: {'fold', 'check', 'call', 'bet', 'raise', 'all_in', 'draw', 'stand_pat'},
}

SUITS = {'♥', '♦', '♣', '♠'}
RANK_SYMBOLS = {2: '2', 3: '3', 4: '4', 5: '5', 6: '6', 7: '7', 8: '8', 9: '9', 10: '10',
                11: 'J', 12: 'Q', 13: 'K', 14: 'A'}

SEAT_FIELDS = ('player_id', 'seat', 'up_cards', 'down_cards', 'down_count', 'draw_count', 'shown')
STATE_FIELDS = ('schema_version', 'family', 'variant', 'hand_number', 'street', 'board', 'pot', 'current_bet',
                'to_act', 'legal_actions', 'viewer', 'seats')


def street(family: str, name: str) -> Dict:
    return {'index': STREETS[family].index(name), 'name': name}


def cards(card_list) -> List[Dict]:
    return [c.to_dict() for c in card_list]


def seat_entry(player_dict: Dict, *, seat: Optional[int], up_cards: List[Dict], down_cards: Optional[List[Dict]],
               down_count: int, draw_count: Optional[int], shown: bool) -> Dict:
    """One seat: the existing player fields (without hole_cards: the contract carries down_cards instead)."""
    entry = {k: v for k, v in player_dict.items() if k != 'hole_cards'}
    entry.update(player_id=player_dict['id'], seat=seat, up_cards=up_cards, down_cards=down_cards,
                 down_count=down_count, draw_count=draw_count, shown=shown)
    return entry


# ---------------------------------------------------------------- validation

def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _card_errors(card, where: str) -> List[str]:
    if not isinstance(card, dict) or set(card) != {'suit', 'rank', 'value'}:
        return [f'{where}: not a card {card!r}']
    if card['suit'] not in SUITS or RANK_SYMBOLS.get(card['value']) != card['rank']:
        return [f'{where}: bad card {card!r}']
    return []


def _card_list_errors(value, where: str) -> List[str]:
    if not isinstance(value, list):
        return [f'{where}: not a list']
    errs = []
    for i, c in enumerate(value):
        errs += _card_errors(c, f'{where}[{i}]')
    return errs


def _action_errors(action, family: str, where: str) -> List[str]:
    if not isinstance(action, dict) or 'type' not in action:
        return [f'{where}: not an action {action!r}']
    t = action['type']
    if t not in FAMILY_ACTIONS[family]:
        return [f'{where}: action {t!r} not used by family {family}']
    fields = ACTION_FIELDS[t]
    if set(action) != {'type', *fields}:
        return [f'{where}: {t} carries {sorted(action)}, expected {sorted(("type",) + fields)}']
    errs = [f'{where}.{f}: not a non-negative int' for f in fields if not (_is_int(action[f]) and action[f] >= 0)]
    if not errs and 'min' in fields and action['min'] > action['max']:
        errs.append(f'{where}: min {action["min"]} > max {action["max"]}')
    return errs


def validate_state(state) -> List[str]:
    """Every way the payload breaks the contract (empty list = valid)."""
    if not isinstance(state, dict):
        return ['state is not a dict']
    missing = [k for k in STATE_FIELDS if k not in state]
    if missing:
        return [f'missing keys {missing}']
    errs = []
    if state['schema_version'] != SCHEMA_VERSION:
        errs.append(f'schema_version {state["schema_version"]!r} != {SCHEMA_VERSION}')
    family = state['family']
    if family not in FAMILIES:
        return errs + [f'unknown family {family!r}']
    st = state['street']
    if (not isinstance(st, dict) or set(st) != {'index', 'name'} or st['name'] not in STREETS[family]
            or st['index'] != STREETS[family].index(st['name'])):
        errs.append(f'bad street {st!r} for family {family}')
    errs += _card_list_errors(state['board'], 'board')
    if not HAS_BOARD[family] and state['board']:
        errs.append(f'family {family} has no board but board = {state["board"]}')
    for k in ('hand_number', 'pot', 'current_bet'):
        if not (_is_int(state[k]) and state[k] >= 0):
            errs.append(f'{k}: not a non-negative int')
    seats = state['seats']
    if not isinstance(seats, list):
        return errs + ['seats: not a list']
    ids = []
    seen_cards = [(c.get('suit'), c.get('value')) for c in state['board'] if isinstance(c, dict)]
    for i, seat in enumerate(seats):
        where = f'seats[{i}]'
        if not isinstance(seat, dict) or any(k not in seat for k in SEAT_FIELDS):
            errs.append(f'{where}: missing seat fields')
            continue
        ids.append(seat['player_id'])
        errs += _card_list_errors(seat['up_cards'], f'{where}.up_cards')
        if family != FAMILY_STUD and seat['up_cards']:
            errs.append(f'{where}: up cards in family {family}')
        if seat['down_cards'] is not None:
            errs += _card_list_errors(seat['down_cards'], f'{where}.down_cards')
            if seat['player_id'] != state['viewer'] and not seat['shown']:
                errs.append(f'{where}: down cards of {seat["player_id"]} sent to viewer {state["viewer"]!r} '
                            f'without a showdown')
            seen_cards += [(c.get('suit'), c.get('value')) for c in seat['down_cards'] if isinstance(c, dict)]
        seen_cards += [(c.get('suit'), c.get('value')) for c in seat['up_cards'] if isinstance(c, dict)]
        if not (_is_int(seat['down_count']) and seat['down_count'] >= 0):
            errs.append(f'{where}.down_count: not a non-negative int')
        if family == FAMILY_DRAW:
            if seat['draw_count'] is not None and not (_is_int(seat['draw_count']) and seat['draw_count'] >= 0):
                errs.append(f'{where}.draw_count: not null or a non-negative int')
        elif seat['draw_count'] is not None:
            errs.append(f'{where}: draw_count set in family {family}')
        if not isinstance(seat['shown'], bool):
            errs.append(f'{where}.shown: not a bool')
    if len(set(ids)) != len(ids):
        errs.append('duplicate player_id in seats')
    if len(set(seen_cards)) != len(seen_cards):
        errs.append('the same card appears twice in board/up/down cards')
    if state['viewer'] is not None and state['viewer'] not in ids:
        errs.append(f'viewer {state["viewer"]!r} is not seated')
    if state['to_act'] is not None and state['to_act'] not in ids:
        errs.append(f'to_act {state["to_act"]!r} is not seated')
    legal = state['legal_actions']
    if not isinstance(legal, list):
        errs.append('legal_actions: not a list')
    else:
        if state['to_act'] is None and legal:
            errs.append('legal_actions given while nobody is to act')
        types = [a.get('type') for a in legal if isinstance(a, dict)]
        if len(set(types)) != len(types):
            errs.append(f'duplicate action types {types}')
        for i, a in enumerate(legal):
            errs += _action_errors(a, family, f'legal_actions[{i}]')
    return errs
