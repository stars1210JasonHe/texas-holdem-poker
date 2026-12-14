"""Run app.py with the older state keys removed from everything sent to browsers, so a page can only work by
reading the client state contract (table.state, your_cards.down_cards, your_turn.legal_actions).

Used by tests/test_browser_state_contract.py (run with the cwd set to a temp dir, like app.py itself). Removed:
  table state:  game_stage, community_cards, current_player_id, min_bet, min_raise_to, max_raise_to,
                players[*].hole_cards
  your_cards:   hole_cards
  your_turn:    current_bet, your_bet, min_bet, max_raise_to
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import app as A  # noqa: E402
from poker_engine.table import Table  # noqa: E402

LEGACY_STATE_KEYS = ('game_stage', 'community_cards', 'current_player_id', 'min_bet', 'min_raise_to',
                     'max_raise_to')
LEGACY_TURN_KEYS = ('current_bet', 'your_bet', 'min_bet', 'max_raise_to')

_state = Table.get_table_state


def contract_only_state(self, player_id=None):
    s = _state(self, player_id)
    for k in LEGACY_STATE_KEYS:
        s.pop(k, None)
    for p in s.get('players', []):
        p.pop('hole_cards', None)
    return s


Table.get_table_state = contract_only_state

if hasattr(A, 'private_cards_payload'):
    _cards = A.private_cards_payload
    A.private_cards_payload = lambda player: {k: v for k, v in _cards(player).items() if k != 'hole_cards'}

_emit = A.socketio.emit


def contract_only_emit(event, *args, **kwargs):
    if args and isinstance(args[0], dict):
        if event == 'your_turn':
            args = ({k: v for k, v in args[0].items() if k not in LEGACY_TURN_KEYS},) + args[1:]
        elif event == 'your_cards':
            args = ({k: v for k, v in args[0].items() if k != 'hole_cards'},) + args[1:]
    return _emit(event, *args, **kwargs)


A.socketio.emit = contract_only_emit

if __name__ == '__main__':
    A.socketio.run(A.app, host=A.POKER_HOST, port=A.POKER_PORT, debug=False, allow_unsafe_werkzeug=True)
