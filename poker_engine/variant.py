"""
扑克玩法（Variant）
Poker variants: one object that says which deck, how many hole cards, which hand ranking (for settlement and
for the bots' equity), which betting limit and which forced bets a table plays.

Variant.NLHE reproduces the original Texas Hold'em engine exactly (tests/test_variant_nlhe_unchanged.py
and tests/test_golden_master.py prove it). Variant.SHORT_DECK is Short Deck (6+) Hold'em. Variant.PLO is
Pot-Limit Omaha: 4 hole cards, a hand is exactly 2 hole + 3 board (poker_engine/omaha.py), pot-limit betting
(poker_engine/pot_limit.py), small + big blind like NLHE.

game_mode ("blinds" / "ante" proportional betting) is an older, NLHE-only table option; it is not a variant.
"""

from dataclasses import dataclass, replace
from typing import Callable, Dict, Optional, Tuple

NO_LIMIT = 'no_limit'
POT_LIMIT = 'pot_limit'

BLINDS = 'blinds'                         # small blind + big blind
ANTE_BUTTON_BLIND = 'ante_button_blind'   # every player antes, the button posts one blind

KIND_HOLDEM = 'holdem'
KIND_SHORT_DECK = 'short_deck'
KIND_OMAHA = 'omaha'


@dataclass(frozen=True)
class Variant:
    name: str                       # stable id, stored in the DB and sent to clients
    label_zh: str
    label_en: str
    kind: str                       # which evaluator family
    ranks: Tuple[int, ...]          # numeric ranks in the deck (2..14 for a full deck)
    hole_cards: int
    betting: str = NO_LIMIT
    forced_bets: str = BLINDS
    # Short Deck only: False = trips beat a straight (the default, as on some online '6+' sites),
    # True = a straight beats trips (Triton's order, and the classic one)
    straight_beats_trips: bool = False

    # ---- derived ----
    @property
    def deck_size(self) -> int:
        return 4 * len(self.ranks)

    @property
    def evaluator(self):
        """Settlement evaluator: a class with evaluate_hand / compare_hands / hand_to_string / strength."""
        from .hand_evaluator import HandEvaluator, short_deck_evaluator
        if self.kind == KIND_HOLDEM:
            return HandEvaluator
        if self.kind == KIND_SHORT_DECK:
            return short_deck_evaluator(self.straight_beats_trips)
        if self.kind == KIND_OMAHA:
            from .omaha import OmahaEvaluator
            return OmahaEvaluator
        raise ValueError(f'unknown variant kind {self.kind!r}')

    @property
    def family(self) -> str:
        """Game family (poker_engine/state_contract.py FAMILIES): which engine plays it and the client state shape.
        Every variant defined today deals hole cards and a board, so all are Hold'em-family."""
        from .state_contract import FAMILY_HOLDEM
        if self.kind in (KIND_HOLDEM, KIND_SHORT_DECK, KIND_OMAHA):
            return FAMILY_HOLDEM
        raise ValueError(f'unknown variant kind {self.kind!r}')

    @property
    def bot_eval(self) -> Callable:
        """Fast evaluator used by the bots' equity: int-encoded cards -> comparable tuple.
        Omaha has none (a 5..7-card evaluator would score hold'em hands): equity.py dispatches Omaha to the
        plo_* functions in omaha.py, and asking for this raises ValueError."""
        from .equity import bot_evaluator
        return bot_evaluator(self.kind, self.straight_beats_trips)

    @property
    def full_deck_ints(self) -> Tuple[int, ...]:
        from .equity import full_deck_ints
        return full_deck_ints(self.ranks)

    @property
    def key(self) -> str:
        """Identifies everything that changes equity (used as a cache key)."""
        if self.kind == KIND_SHORT_DECK:
            return f'{self.name}:{"straight>trips" if self.straight_beats_trips else "trips>straight"}'
        return self.name

    def with_options(self, **changes) -> 'Variant':
        return replace(self, **changes)

    def to_dict(self) -> Dict:
        return {
            'name': self.name, 'label_zh': self.label_zh, 'label_en': self.label_en,
            'hole_cards': self.hole_cards, 'deck_size': self.deck_size, 'min_rank': min(self.ranks),
            'betting': self.betting, 'forced_bets': self.forced_bets,
            'straight_beats_trips': self.straight_beats_trips,
        }

    # Room options per variant kind: option name -> type. Stored per room (tables.variant_options, JSON).
    ROOM_OPTIONS = {KIND_SHORT_DECK: {'straight_beats_trips': bool}}
    # What a NEW room gets when the creator does not choose. Rooms stored before an option existed keep the
    # dataclass default (Short Deck: trips > straight), so a restart never changes a running room's rules.
    NEW_ROOM_DEFAULTS = {KIND_SHORT_DECK: {'straight_beats_trips': True}}

    def room_options(self) -> Dict:
        """This variant's room options and their current values (what is stored and sent to clients)."""
        return {k: getattr(self, k) for k in self.ROOM_OPTIONS.get(self.kind, {})}

    @staticmethod
    def for_room(name: str, options: Optional[Dict] = None, new_room: bool = False) -> 'Variant':
        """The variant a room plays. options: the creator's choices (or the stored ones). new_room: fill options the
        creator left out with NEW_ROOM_DEFAULTS. Raises ValueError on an unknown option or a value of the wrong type."""
        base = Variant.by_name(name)
        allowed = Variant.ROOM_OPTIONS.get(base.kind, {})
        chosen = dict(Variant.NEW_ROOM_DEFAULTS.get(base.kind, {})) if new_room else {}
        for k, v in (options or {}).items():
            if k not in allowed:
                raise ValueError(f'unknown option {k!r} for {base.name}')
            if type(v) is not allowed[k]:
                raise ValueError(f'option {k!r} must be {allowed[k].__name__}')
            chosen[k] = v
        return base.with_options(**chosen) if chosen else base

    @staticmethod
    def by_name(name: str) -> 'Variant':
        try:
            return _REGISTRY[(name or 'nlhe').strip().lower()]
        except KeyError:
            raise ValueError(f'unknown variant {name!r}; known: {sorted(_REGISTRY)}')

    @staticmethod
    def names():
        return sorted(_REGISTRY)


Variant.NLHE = Variant(
    name='nlhe', label_zh='德州扑克', label_en="Texas Hold'em", kind=KIND_HOLDEM,
    ranks=tuple(range(2, 15)), hole_cards=2, betting=NO_LIMIT, forced_bets=BLINDS,
)

Variant.SHORT_DECK = Variant(
    name='short_deck', label_zh='短牌（6+）', label_en='Short Deck (6+)', kind=KIND_SHORT_DECK,
    ranks=tuple(range(6, 15)), hole_cards=2, betting=NO_LIMIT, forced_bets=ANTE_BUTTON_BLIND,
    straight_beats_trips=False,
)

Variant.PLO = Variant(
    name='plo', label_zh='底池限注奥马哈', label_en='Pot-Limit Omaha', kind=KIND_OMAHA,
    ranks=tuple(range(2, 15)), hole_cards=4, betting=POT_LIMIT, forced_bets=BLINDS,
)

_REGISTRY = {v.name: v for v in (Variant.NLHE, Variant.SHORT_DECK, Variant.PLO)}
