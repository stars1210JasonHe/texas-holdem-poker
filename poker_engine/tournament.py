"""
单桌锦标赛（Sit & Go）
Single-table tournament (sit-and-go).

Rule choices (also in README):
- Blind levels are counted in HANDS, not wall-clock minutes: level k covers tournament hands
  (k-1)*hands_per_level + 1 .. k*hands_per_level. After the last scheduled level the last level stays.
- Everyone starts with the same stack (starting_stack); it is enforced when the first hand is dealt.
- Finishing order = bust order. Two or more players busting in the same hand: the one who STARTED that hand
  with more chips finishes higher; equal starting stacks are separated by seat order (the earlier seat finishes
  higher). Real tournaments would give equal stacks a shared place; this is a simplification.
- A player who leaves the table while still holding chips is eliminated (chips leave with them): at once if no
  hand is in progress (record_departures), otherwise when the hand in progress is settled. If that leaves one
  player with chips, the tournament finishes with that player 1st.
- Server restart: the state at the end of the last settled hand is restored (to_state / from_state); a hand cut
  off by the restart is void.
- Payouts are percentages of a notional prize pool only (no money moves): 2 entrants 100; 3+ entrants 50/30/20.
- Uses the "blinds" betting structure only (never "ante").
"""
from typing import Dict, List, Optional, Tuple

DEFAULT_HANDS_PER_LEVEL = 10
# Multipliers of the room's starting blinds: a "doubling-ish" schedule (x1.5 / x1.33 steps between doublings).
DEFAULT_MULTIPLIERS = [1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128]
MAX_LEVELS = 50
STATE_VERSION = 1   # format of Tournament.to_state(), stored in tables.tournament_state


def default_schedule(small_blind: int, big_blind: int) -> List[Tuple[int, int]]:
    """Default blind schedule starting at the room's blinds."""
    out: List[Tuple[int, int]] = []
    for m in DEFAULT_MULTIPLIERS:
        sb = max(1, int(round(small_blind * m)))
        bb = max(sb + 1, int(round(big_blind * m)))
        if out and (sb, bb) <= out[-1]:
            continue
        out.append((sb, bb))
    return out


def parse_schedule(text: str) -> List[Tuple[int, int]]:
    """Parse '10/20, 15/30, 20/40' into [(10, 20), (15, 30), (20, 40)]. Raises ValueError on bad input."""
    levels = []
    for part in str(text).replace(';', ',').split(','):
        part = part.strip()
        if not part:
            continue
        sb_s, sep, bb_s = part.partition('/')
        if not sep:
            raise ValueError(f'bad level {part!r}: expected SB/BB')
        levels.append((int(sb_s), int(bb_s)))
    return validate_schedule(levels)


def validate_schedule(levels) -> List[Tuple[int, int]]:
    out = []
    for lv in levels:
        sb, bb = int(lv[0]), int(lv[1])
        if sb <= 0 or bb <= sb:
            raise ValueError(f'bad level {sb}/{bb}: need 0 < SB < BB')
        if out and bb < out[-1][1]:
            raise ValueError(f'blinds must not decrease ({out[-1][0]}/{out[-1][1]} -> {sb}/{bb})')
        out.append((sb, bb))
    if not out:
        raise ValueError('empty blind schedule')
    if len(out) > MAX_LEVELS:
        raise ValueError(f'at most {MAX_LEVELS} levels')
    return out


def payout_percentages(entrants: int) -> List[int]:
    if entrants <= 1:
        return [100] if entrants == 1 else []
    if entrants == 2:
        return [100]
    return [50, 30, 20]


class Tournament:
    def __init__(self, starting_stack: int, schedule: List[Tuple[int, int]],
                 hands_per_level: int = DEFAULT_HANDS_PER_LEVEL):
        if hands_per_level < 1:
            raise ValueError('hands_per_level must be >= 1')
        self.starting_stack = int(starting_stack)
        self.schedule = validate_schedule(schedule)
        self.hands_per_level = int(hands_per_level)
        self.reset()

    def reset(self):
        self.started = False
        self.finished = False
        self.hands_played = 0           # tournament hands dealt so far
        self.entrants: List[Dict] = []  # [{'id', 'nickname', 'is_bot', 'seat'}]
        self.bust_order: List[Dict] = []  # first bust first: [{'id', 'nickname', 'is_bot', 'hand', 'start_chips'}]
        self.winner: Optional[Dict] = None
        self._hand_start_chips: Dict[str, int] = {}
        self._hand_seat_index: Dict[str, int] = {}
        self.last_eliminated: List[Dict] = []

    # ---- levels ----
    def level_index_for_hand(self, hand_no: int) -> int:
        """0-based level for the 1-based tournament hand number."""
        return min((max(1, hand_no) - 1) // self.hands_per_level, len(self.schedule) - 1)

    def blinds_for_hand(self, hand_no: int) -> Tuple[int, int]:
        return self.schedule[self.level_index_for_hand(hand_no)]

    # ---- hooks called by Table ----
    def before_hand(self, table, active_players) -> None:
        """Called by Table.start_new_hand before blinds are posted."""
        if not self.started:
            self.started = True
            seated = table._seat_order()
            for p in seated:
                p.chips = self.starting_stack
            self.entrants = [{'id': p.id, 'nickname': p.nickname, 'is_bot': p.is_bot, 'seat': i}
                             for i, p in enumerate(seated)]
        self.hands_played += 1
        sb, bb = self.blinds_for_hand(self.hands_played)
        table.small_blind = sb
        table.big_blind = bb
        table.min_raise = bb
        order = table._seat_order()
        self._hand_start_chips = {p.id: p.chips for p in active_players}
        self._hand_seat_index = {p.id: order.index(p) for p in active_players if p in order}
        self.last_eliminated = []

    def after_hand(self, table) -> List[Dict]:
        """Called by Table after a hand is settled. Records eliminations; returns those eliminated this hand."""
        if not self.started or self.finished:
            return []
        known = {b['id'] for b in self.bust_order}
        present = {p.id: p for p in table.players}
        busted = []
        for e in self.entrants:
            if e['id'] in known:
                continue
            p = present.get(e['id'])
            if p is None or p.chips <= 0:
                busted.append(e)
        # lower starting stack busts "first" (finishes lower); equal stacks: later seat busts first
        busted.sort(key=lambda e: (self._hand_start_chips.get(e['id'], 0),
                                   -self._hand_seat_index.get(e['id'], e['seat'])))
        out = []
        for e in busted:
            rec = {'id': e['id'], 'nickname': e['nickname'], 'is_bot': e['is_bot'],
                   'hand': self.hands_played, 'start_chips': self._hand_start_chips.get(e['id'], 0)}
            self.bust_order.append(rec)
            out.append(rec)
        alive = [present[e['id']] for e in self.entrants
                 if e['id'] in present and present[e['id']].chips > 0
                 and e['id'] not in {b['id'] for b in self.bust_order}]
        if len(alive) == 1:
            w = alive[0]
            self.winner = {'id': w.id, 'nickname': w.nickname, 'is_bot': w.is_bot}
            self.finished = True
        elif not alive:
            # cannot happen with chip conservation; never leave a finished tournament without a winner silently
            raise RuntimeError('tournament: no player with chips left')
        self.last_eliminated = out
        return out

    def record_departures(self, table) -> List[Dict]:
        """Between hands (no hand in progress): entrants no longer seated are eliminated now, as if a hand had been
        settled; if only one player with chips is left, the tournament finishes with that player 1st.
        A departure during a hand is recorded when that hand is settled (after_hand)."""
        if not self.started or self.finished:
            return []
        order = table._seat_order()
        self._hand_start_chips = {p.id: p.chips for p in table.players}
        self._hand_seat_index = {p.id: order.index(p) for p in table.players if p in order}
        return self.after_hand(table)

    # ---- checkpoint (database) ----
    def to_state(self) -> Dict:
        """JSON-able checkpoint, written to the database at the end of every settled hand. Per-hand bookkeeping
        (stacks at the start of the hand in progress) is not part of it: a hand cut off by a restart is void."""
        return {
            'version': STATE_VERSION,
            'starting_stack': self.starting_stack,
            'schedule': [list(s) for s in self.schedule],
            'hands_per_level': self.hands_per_level,
            'started': self.started,
            'finished': self.finished,
            'hands_played': self.hands_played,
            'entrants': [dict(e) for e in self.entrants],
            'bust_order': [dict(b) for b in self.bust_order],
            'winner': dict(self.winner) if self.winner else None,
        }

    @classmethod
    def from_state(cls, state: Dict) -> 'Tournament':
        """Inverse of to_state. Raises ValueError on a state it cannot trust (never guesses)."""
        if not isinstance(state, dict) or state.get('version') != STATE_VERSION:
            raise ValueError(f'unsupported tournament state version: {state.get("version") if isinstance(state, dict) else state!r}')
        try:
            t = cls(int(state['starting_stack']), state['schedule'], int(state['hands_per_level']))
            t.started = bool(state['started'])
            t.finished = bool(state['finished'])
            t.hands_played = int(state['hands_played'])
            t.entrants = [{'id': str(e['id']), 'nickname': e['nickname'], 'is_bot': bool(e['is_bot']),
                           'seat': int(e['seat'])} for e in state['entrants']]
            t.bust_order = [{'id': str(b['id']), 'nickname': b['nickname'], 'is_bot': bool(b['is_bot']),
                             'hand': int(b['hand']), 'start_chips': int(b['start_chips'])} for b in state['bust_order']]
            w = state.get('winner')
            t.winner = {'id': str(w['id']), 'nickname': w['nickname'], 'is_bot': bool(w['is_bot'])} if w else None
        except (KeyError, TypeError) as e:
            raise ValueError(f'malformed tournament state: {e!r}')
        ids = [e['id'] for e in t.entrants]
        busted = [b['id'] for b in t.bust_order]
        if t.hands_played < 0 or len(set(ids)) != len(ids) or len(set(busted)) != len(busted):
            raise ValueError('malformed tournament state: negative hand count or duplicate players')
        if not set(busted) <= set(ids):
            raise ValueError('malformed tournament state: an eliminated player is not an entrant')
        if not t.started and (t.entrants or t.bust_order or t.hands_played or t.finished):
            raise ValueError('malformed tournament state: progress recorded but not started')
        if t.finished != (t.winner is not None):
            raise ValueError('malformed tournament state: finished and winner disagree')
        if t.winner is not None and (t.winner['id'] not in ids or t.winner['id'] in busted):
            raise ValueError('malformed tournament state: winner is not a surviving entrant')
        return t

    # ---- results ----
    def standings(self) -> List[Dict]:
        """1st, 2nd, ... Only complete once finished; before that, lists the places decided so far."""
        n = len(self.entrants)
        pcts = payout_percentages(n)
        rows = []
        if self.winner:
            rows.append(dict(self.winner, place=1))
        for i, b in enumerate(reversed(self.bust_order)):
            place = n - len(self.bust_order) + 1 + i
            rows.append({'id': b['id'], 'nickname': b['nickname'], 'is_bot': b['is_bot'], 'place': place,
                         'bust_hand': b['hand']})
        for r in rows:
            r['payout_pct'] = pcts[r['place'] - 1] if r['place'] - 1 < len(pcts) else 0
        return rows

    def to_dict(self) -> Dict:
        hand_no = max(1, self.hands_played)
        idx = self.level_index_for_hand(hand_no)
        sb, bb = self.schedule[idx]
        nxt = self.schedule[idx + 1] if idx + 1 < len(self.schedule) else None
        # hands left in the current level, counting the hand in progress / just played
        hands_left = (idx + 1) * self.hands_per_level - self.hands_played if nxt else None
        return {
            'started': self.started,
            'finished': self.finished,
            'hands_played': self.hands_played,
            'hands_per_level': self.hands_per_level,
            'level': idx + 1,
            'small_blind': sb,
            'big_blind': bb,
            'next_blinds': list(nxt) if nxt else None,
            'hands_left_in_level': hands_left,
            'schedule': [list(s) for s in self.schedule],
            'starting_stack': self.starting_stack,
            'entrants': len(self.entrants),
            'remaining': len(self.entrants) - len(self.bust_order) if self.started else None,
            'bust_order': list(self.bust_order),
            'standings': self.standings() if self.finished else [],
            'payouts': payout_percentages(len(self.entrants)),
        }
