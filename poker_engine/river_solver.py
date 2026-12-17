"""Live river solve for the EXPERT bot with GTOpen's postflop solver (optional external program `pfsolve`).

Treatment (pre-registered in docs/bots_expert/EXPECTED_RIVER.md; do not change it here without a new
pre-registration):
- heads-up NLHE river only; the tree starts at the start of the river with the pot and effective stack there;
- menu for both players: bet 33% / 75% pot, raise 3x, all-in always offered;
- a real bet or raise that is not on the menu is put into the tree at its exact pot percentage (the whole river is
  re-solved from its start), then the real river line is walked to the current decision;
- ranges: both players' preflop-chart ranges for the preflop line actually played (product of the chart's action
  probabilities along the line, per class), board cards removed, NOT narrowed by flop or turn actions (the
  narrowed variant, ranges='narrow', is pre-registered separately in docs/bots_expert/EXPECTED_RANGE.md and lives
  in poker_engine/river_ranges.py);
- accuracy target 0.5% of the pot, a time cap per solve; the bot samples its action from the solved strategy of
  its own two cards.
Anything that cannot be handled this way (feature off, no chart line, a line the tree cannot hold, a solver
timeout, error or dead process) returns None and the bot plays ADVANCED's river for that decision.

The solver binary: tools/pfsolve (README there). One `pfsolve serve` process per Python process, started lazily
and restarted lazily after a failure. `serve` keeps the last solve, so a second decision in the same river spot
(same tree, ranges and board) is answered from it without solving again.

Implementation choices the pre-registration does not fix (stated so they can be checked, not tuned):
- GTOpen tree settings: all-in threshold 0.85 (a size above 85% of the stack becomes all in) and at most 3 raises
  on the river, the values of the river spot the timing basis was measured on. A real non-all-in size above the
  threshold lifts the threshold for that solve so the size stays exact.
- A real bet/raise within 1 chip of a tree size counts as that size (engine chips are integers).
- Hands dealt to exactly two players (the heads-up chart). With the 6-max setting (POKER_EXPERT_6MAX, default off;
  docs/bots_expert/EXPECTED_MULTIWAY.md) also hands dealt to exactly six players with exactly two players live on
  the river, ranges from the 6-max chart for each player's seat and line; the other four must only have folded
  preflop (a chart line), else river_no_line. The pot includes the folded players' dead money; OOP is the player
  who acts first after the flop.
- **The solver is two-player only** (one OOP range, one IP range): a river with three or more live players is never
  solved (river_multiway, ADVANCED), and hands dealt to 3-5 players play ADVANCED.
- A solve stopped by the time or iteration cap above the target is still used and counted (river_capped).
- The ranges read the chart rows as stored (the permuted= control's class permutation is not applied to them).

Settings (environment):
  POKER_PFSOLVE              path to the pfsolve binary; unset, empty or not a file = feature off
  POKER_PFSOLVE_THREADS      solver threads per solve (default 2)
  POKER_PFSOLVE_MAX_SECONDS  per-solve time cap passed to the solver as max_seconds (default 5)
  POKER_PFSOLVE_TIMEOUT      hard timeout for one request/response in seconds (default MAX_SECONDS + 10)
  POKER_PFSOLVE_TARGET       accuracy target in % of the pot (default 0.5, the pre-registered value)
  POKER_PFSOLVE_MAX_ITERS    iteration cap per solve (default 2000)
  POKER_EXPERT_6MAX          1 = also solve 6-max rivers with two live players (and read the 6-max charts); default 0
  POKER_EXPERT_RIVER_RANGES  chart (default) | narrow | freq (6-max: the opponent's range on the "called one open"
                             line from its observed preflop frequencies, poker_engine/freq_ranges.py)
"""
import atexit
import json
import math
import os
import queue
import random
import subprocess
import threading
import time
import zlib
from typing import Dict, List, Optional, Sequence, Tuple

from . import expert_tables
from .player import PlayerAction, PlayerStatus

# ----- the pre-registered tree menu (EXPECTED_RIVER.md) -----
MENU_BET_PCT = (33.0, 75.0)
MENU_RAISE_MULT = 3.0
# GTOpen tree settings not fixed by the pre-registration; values of the river spot the timing basis was measured on
ALLIN_THRESHOLD = 0.85
MAX_RAISES = 3
# a real bet/raise within this many chips of a tree size counts as that size (integer chips vs float tree sizes)
MATCH_TOL_CHIPS = 1.0

SUIT_CHAR = {'♠': 's', '♥': 'h', '♦': 'd', '♣': 'c'}
RANK_CHAR = {'10': 'T'}
SUITS = 'cdhs'


class SolverError(Exception):
    """The solver did not give a usable answer (timeout, error response, dead process, malformed reply)."""


class Unmapped(Exception):
    """The real hand cannot be expressed in the pre-registered treatment (no chart line, line not in the tree)."""


# ---------- settings ----------

def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def binary() -> Optional[str]:
    path = os.environ.get('POKER_PFSOLVE') or ''
    return path if path and os.path.isfile(path) else None


def available() -> bool:
    return binary() is not None


def status_line() -> str:
    """One line for the game's start-up log: whether EXPERT's live river solve can run with the current settings
    (POKER_EXPERT_RIVER default on since 2026-12-17; without the binary EXPERT plays ADVANCED's river, silently per
    hand, so this line is where a missing binary shows)."""
    if os.environ.get('POKER_EXPERT_RIVER', '1').strip().lower() not in ('1', 'on', 'scrambled'):
        return 'EXPERT river solve: off (POKER_EXPERT_RIVER)'
    exe = binary()
    if exe is None:
        return ('EXPERT river solve: on, but POKER_PFSOLVE does not name the pfsolve binary, '
                "so EXPERT plays ADVANCED's river")
    return f'EXPERT river solve: on, solver {exe}'


def settings() -> Dict:
    cap = _env_float('POKER_PFSOLVE_MAX_SECONDS', 5.0)
    return {'threads': max(1, int(_env_float('POKER_PFSOLVE_THREADS', 2))),
            'max_seconds': cap,
            'timeout': _env_float('POKER_PFSOLVE_TIMEOUT', cap + 10.0),
            'target': _env_float('POKER_PFSOLVE_TARGET', 0.5),
            'max_iterations': max(10, int(_env_float('POKER_PFSOLVE_MAX_ITERS', 2000)))}


# ---------- cards ----------

def card_str(card) -> str:
    """poker_engine.card.Card -> GTOpen's 'Ah' / 'Td' form."""
    return RANK_CHAR.get(card.rank.symbol, card.rank.symbol) + SUIT_CHAR[card.suit.value]


def class_combos(name: str) -> List[str]:
    """All two-card combos of a class ('AA' 6, 'AKs' 4, 'AKo' 12) as 'AhKh' strings."""
    hi, lo = name[0], name[1]
    if len(name) == 2:
        return [hi + SUITS[i] + lo + SUITS[j] for i in range(4) for j in range(i + 1, 4)]
    if name[2] == 's':
        return [hi + s + lo + s for s in SUITS]
    return [hi + a + lo + b for a in SUITS for b in SUITS if a != b]


def _fmt_weight(w: float) -> str:
    s = f'{w:.8f}'.rstrip('0').rstrip('.')
    return s


def range_string(class_weights: Sequence[float], dead: Sequence[str]) -> str:
    """GTOpen range text from 169 class weights (expert_tables.CLASSES order); combos touching a dead card (the
    board) are left out; weights that round to 0 at 8 decimals are left out."""
    dead = set(dead)
    toks = []
    for name, w in zip(expert_tables.CLASSES, class_weights):
        ws = _fmt_weight(w) if w > 0 else ''
        if not ws or float(ws) <= 0:
            continue
        for combo in class_combos(name):
            if combo[0:2] in dead or combo[2:4] in dead:
                continue
            toks.append(f'{combo}:{ws}')
    return ','.join(toks)


def scrambled_board(board: Sequence[str], hero: Sequence[str]) -> List[str]:
    """The negative control's wrong board: 5 cards that are neither the real board nor the hero's cards, drawn
    with a private RNG seeded from the real board and hand (the global random is not touched)."""
    rng = random.Random(zlib.crc32((''.join(board) + '|' + ''.join(hero)).encode()))
    deck = [r + s for r in expert_tables.RANKS for s in SUITS if r + s not in board and r + s not in hero]
    return rng.sample(deck, 5)


# ---------- the preflop line -> chart ranges ----------

def preflop_ranges(log: Sequence[Dict], players: Sequence, bb: int, tables) -> Dict[str, List[float]]:
    """Per heads-up position ('SB' = the dealer, 'BB'): 169 class weights = the product of the preflop chart's
    probabilities of the actions that player actually took. Raises Unmapped when the line is not a chart line.
    log: the table's hand_actions entries with stage 'pre_flop' (blinds are not in it)."""
    if len(players) != 2:
        raise Unmapped('not a heads-up hand')
    dealer = [p for p in players if p.is_dealer]
    if len(dealer) != 1:
        raise Unmapped('no dealer')
    pos = {p.id: ('SB' if p.is_dealer else 'BB') for p in players}
    stack = min(p.chips + p.total_bet for p in players) / bb
    table = tables.preflop('hu', stack)
    if table is None:
        raise Unmapped(f'no hu preflop table for {stack:.1f} bb')
    nodes = table['nodes']
    weights = {'SB': [1.0] * 169, 'BB': [1.0] * 169}
    put = {'SB': 0.5, 'BB': 1.0}
    node, actor, next_kind, closed = nodes.get('SB:open'), 'SB', 'open', False
    for e in log:
        who = pos.get(e['player'])
        if closed or node is None or who != actor:
            raise Unmapped('line leaves the chart')
        other = 'BB' if who == 'SB' else 'SB'
        y = e['to'] / bb
        actions = node['actions']
        if e['action'] == 'fold':
            raise Unmapped('fold')
        if y <= put[other] + 1e-9:
            label, closed = 'call', True
        elif e['all_in']:
            label = 'allin'
        else:
            label, best = None, math.log(expert_tables.SIZE_TOLERANCE)
            for a in actions:
                if a.startswith('raise_'):
                    err = abs(math.log(y / float(a[len('raise_'):])))
                    if err <= best:
                        label, best = a, err
        if label not in actions:
            raise Unmapped(f'{who} action {label} not in the chart node')
        k = actions.index(label)
        weights[who] = [w * row[k] for w, row in zip(weights[who], node['probs'])]
        put[who] = max(put[who], y)
        if not closed:
            if next_kind is None:
                raise Unmapped('5-bet')
            node = tables.preflop_node(table, other, next_kind, who, y, bool(e['all_in']))
            next_kind = {'open': '3bet', '3bet': '4bet'}.get(next_kind)
            actor = other
    if not closed:
        raise Unmapped('preflop line not closed by a call')
    return weights


# ---------- 6-max: seats, and the preflop line of the two players left -> 6-max chart ranges ----------

SIXMAX_NAMES = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')          # by seat offset from the button
POSTFLOP_ORDER = ('SB', 'BB', 'UTG', 'HJ', 'CO', 'BTN')        # who acts first after the flop
BLIND_BB = {'SB': 0.5, 'BB': 1.0}


def sixmax_positions(dealt: Sequence) -> Optional[Dict[str, str]]:
    """Seat names by player id for a hand dealt to six players (seat order, one dealer), else None."""
    dealer = [i for i, p in enumerate(dealt) if p.is_dealer]
    if len(dealt) != 6 or len(dealer) != 1:
        return None
    return {dealt[(dealer[0] + k) % 6].id: name for k, name in enumerate(SIXMAX_NAMES)}


def preflop_ranges_6max(log: Sequence[Dict], dealt: Sequence, finalists: Sequence, bb: int,
                        tables) -> Dict[str, List[float]]:
    """{seat name: 169 class weights} for the two finalists of a hand dealt to six players: the product of the 6-max
    chart's probabilities of the actions each took. log: the whole hand log. A chart line: every other player only
    folds (preflop; nothing after it), the first finalist to act opens (`<P>:open`, every player before folded), the
    other faces that raise (`<Q>:vs_<P>_open_<size>`), then 3-bet / 4-bet nodes, closed by a call. Raises Unmapped
    otherwise (counted as river_no_line by the caller)."""
    pos = sixmax_positions(dealt)
    if pos is None or len(finalists) != 2:
        raise Unmapped('not a 6-max hand with two players left')
    fin = {p.id for p in finalists}
    if any(e['player'] not in fin for e in log if e['stage'] != 'pre_flop'):
        raise Unmapped('a third player acted after the flop')
    name = {p.id: pos[p.id] for p in finalists}
    stack = min(p.chips + p.total_bet for p in finalists) / bb
    table = tables.preflop('6max', stack)
    if table is None:
        raise Unmapped(f'no 6max preflop table for {stack:.1f} bb')
    weights = {name[pid]: [1.0] * 169 for pid in name}
    put = {n: BLIND_BB.get(n, 0.0) for n in weights}
    node, actor, next_kind, closed = None, None, 'open', False
    for e in log:
        if e['stage'] != 'pre_flop':
            continue
        if e['player'] not in fin:
            if e['action'] != 'fold':
                raise Unmapped('a third player entered the pot')
            continue
        who = name[e['player']]
        other = next(n for n in weights if n != who)
        if closed or (actor is not None and who != actor):
            raise Unmapped('line leaves the chart')
        if node is None:
            node = table['nodes'].get(f'{who}:open')          # the first finalist to act must be first in
            if node is None:
                raise Unmapped(f'no {who}:open node')
        if e['action'] == 'fold':
            raise Unmapped('fold')
        y = e['to'] / bb
        actions = node['actions']
        if y <= max(1.0, put[other]) + 1e-9:
            label, closed = 'call', True
        elif e['all_in']:
            label = 'allin'
        else:
            label, best = None, math.log(expert_tables.SIZE_TOLERANCE)
            for a in actions:
                if a.startswith('raise_'):
                    err = abs(math.log(y / float(a[len('raise_'):])))
                    if err <= best:
                        label, best = a, err
        if label not in actions:
            raise Unmapped(f'{who} action {label} not in the chart node')
        k = actions.index(label)
        weights[who] = [w * row[k] for w, row in zip(weights[who], node['probs'])]
        put[who] = max(put[who], y)
        if not closed:
            if next_kind is None:
                raise Unmapped('5-bet')
            node = tables.preflop_node(table, other, next_kind, who, y, bool(e['all_in']))
            if node is None:
                raise Unmapped(f'no {other} node facing {who}')
            next_kind = {'open': '3bet', '3bet': '4bet'}.get(next_kind)
            actor = other
    if not closed:
        raise Unmapped('preflop line not closed by a call')
    return weights


# ---------- the river tree (a replica of GTOpen's tree.rs legal_actions for a river-root tree) ----------

class RiverTree:
    """River-root tree of GTOpen (crates/solver/src/tree.rs, legal_actions / apply_action) for walking the real
    line and checking the solver's node. Players: 0 = OOP (acts first), 1 = IP. Amounts are totals this street."""

    def __init__(self, pot: float, stack: float, bets=None, raises=None, threshold: float = ALLIN_THRESHOLD,
                 max_raises: int = MAX_RAISES):
        self.pot, self.stack = float(pot), float(stack)
        self.bets = bets or {0: [], 1: []}            # extra PotPct bet sizes per player (injected)
        self.raises = raises or {0: [], 1: []}        # extra PotPct raise sizes per player (injected)
        self.threshold = threshold
        self.max_raises = max_raises

    def root(self) -> Dict:
        return {'to_act': 0, 'sb': [0.0, 0.0], 'inc': 0.0, 'nraises': 0, 'checked': False}

    def bet_pcts(self, p):
        return list(MENU_BET_PCT) + list(self.bets[p])

    def raise_sizes(self, p):
        return [('mult', MENU_RAISE_MULT)] + [('pct', x) for x in self.raises[p]]

    def legal(self, st: Dict) -> List[Tuple[str, float]]:
        me = st['to_act']
        opp = 1 - me
        sb = st['sb']
        stack_me = self.stack - sb[me]
        facing = sb[opp] - sb[me]
        out = []
        if facing > 1e-9:
            out += [('fold', 0.0), ('call', sb[opp])]
            if stack_me > facing + 1e-9 and st['nraises'] < self.max_raises:
                pot_after_call = self.pot + sb[0] + sb[1] + facing
                max_to = sb[me] + stack_me
                cands = [sb[opp] * v if k == 'mult' else sb[opp] + v / 100.0 * pot_after_call
                         for k, v in self.raise_sizes(me)] + [max_to]
                min_to = sb[opp] + max(st['inc'], 1e-9)
                tos = []
                for to in cands:
                    to = max(to, min_to)
                    if to >= max_to - 1e-9 or to >= self.threshold * max_to - 1e-9:
                        to = max_to
                    if to > sb[opp] + 1e-9:
                        tos.append(to)
                out += [('raise', to) for to in _dedupe(tos)]
        else:
            out.append(('check', 0.0))
            if stack_me > 1e-9:
                pot = self.pot + sb[0] + sb[1]
                max_to = stack_me
                tos = []
                for to in [p / 100.0 * pot for p in self.bet_pcts(me)] + [max_to]:
                    if to <= 1e-9:
                        continue
                    if to >= max_to - 1e-9 or to >= self.threshold * max_to - 1e-9:
                        to = max_to
                    tos.append(to)
                out += [('bet', to) for to in _dedupe(tos)]
        return out

    def is_allin(self, st: Dict, kind: str, to: float) -> bool:
        return kind in ('bet', 'raise') and abs(self.stack - to) < 1e-6

    def apply(self, st: Dict, kind: str, to: float) -> Optional[Dict]:
        """The next state, or None when the river ends (fold, call, check behind)."""
        me, opp = st['to_act'], 1 - st['to_act']
        if kind in ('fold', 'call') or (kind == 'check' and st['checked']):
            return None
        if kind == 'check':
            return dict(st, to_act=opp, checked=True)
        sb = list(st['sb'])
        inc = to - max(sb[opp], sb[me])
        sb[me] = to
        return {'to_act': opp, 'sb': sb, 'inc': max(inc, st['inc']),
                'nraises': st['nraises'] + (kind == 'raise'), 'checked': st['checked']}

    def config(self) -> Dict:
        def street(p):
            return {'bet': [{'PotPct': x} for x in self.bet_pcts(p)],
                    'raise': [{'PrevMult': v} if k == 'mult' else {'PotPct': v} for k, v in self.raise_sizes(p)],
                    'donk': []}
        empty = {'bet': [], 'raise': [], 'donk': []}
        return {'starting_pot': self.pot, 'effective_stack': self.stack, 'rake_pct': 0.0, 'rake_cap': 0.0,
                'oop': [empty, empty, street(0)], 'ip': [empty, empty, street(1)],
                'allin_threshold': self.threshold, 'add_allin': True, 'max_raises': self.max_raises}


def _dedupe(v: List[float]) -> List[float]:
    out = []
    for x in sorted(v):
        if not out or abs(x - out[-1]) >= 1e-6:
            out.append(x)
    return out


def walk_river(pot: float, stack: float, river_log: Sequence[Tuple[int, float, bool]], hero: int):
    """Put the real river line into the tree. river_log: (player 0=OOP/1=IP, total this street after the action,
    all in). Off-menu bets/raises are injected at their exact pot % (and the all-in threshold is lifted above a
    real near-all-in size so it stays that size), and the walk restarts from the root after every change.
    Returns (tree, path of action indices, the state at the hero's decision). Raises Unmapped."""
    tree = RiverTree(pot, stack)
    for _ in range(4 * len(river_log) + 2):
        st, path, changed = tree.root(), [], False
        for who, y, all_in in river_log:
            if st is None or st['to_act'] != who:
                raise Unmapped('river action order does not match the tree')
            legal = tree.legal(st)
            me, opp = who, 1 - who
            if y <= st['sb'][opp] + 1e-9:
                kind = 'check' if st['sb'][opp] <= 1e-9 else 'call'
                idx = next((i for i, (k, _) in enumerate(legal) if k == kind), None)
            elif all_in or y >= tree.stack - 1e-9:
                idx = next((i for i, (k, to) in enumerate(legal) if tree.is_allin(st, k, to)), None)
            else:
                cands = [(abs(to - y), i) for i, (k, to) in enumerate(legal)
                         if k in ('bet', 'raise') and not tree.is_allin(st, k, to) and abs(to - y) <= MATCH_TOL_CHIPS]
                idx = min(cands)[1] if cands else None
                if idx is None:
                    kind = 'bet' if st['sb'][opp] <= 1e-9 else 'raise'
                    if kind == 'raise' and (st['nraises'] >= tree.max_raises):
                        raise Unmapped('raise cap')
                    sb = st['sb']
                    if kind == 'bet':
                        pct = 100.0 * y / (tree.pot + sb[0] + sb[1])
                        if any(abs(pct - x) < 1e-9 for x in tree.bet_pcts(me)):
                            raise Unmapped(f'bet {y} not reproduced')
                        tree.bets[me].append(pct)
                    else:
                        facing = sb[opp] - sb[me]
                        pct = 100.0 * (y - sb[opp]) / (tree.pot + sb[0] + sb[1] + facing)
                        if any(abs(pct - x) < 1e-9 for x in tree.raises[me]):
                            raise Unmapped(f'raise {y} not reproduced')
                        tree.raises[me].append(pct)
                    if y >= tree.threshold * tree.stack - 1e-9:    # max_to = the effective stack on the river
                        tree.threshold = min(1.0, (y + 0.5) / tree.stack)
                    changed = True
                    break
            if idx is None:
                raise Unmapped('real river action has no tree action')
            path.append(idx)
            st = tree.apply(st, *legal[idx])
        if changed:
            continue
        if st is None or st['to_act'] != hero:
            raise Unmapped('not the hero to act at the end of the line')
        return tree, path, st
    raise Unmapped('injection did not converge')


# ---------- the solver process ----------

class PfSolve:
    """One `pfsolve serve` subprocess: one JSON request per line, one JSON response per line. `command` replaces the
    whole command line (tests use a stand-in program)."""

    def __init__(self, exe: str, threads: int, command: Optional[List[str]] = None):
        self.exe, self.threads = exe, threads
        self.command = command or [exe, '--threads', str(threads), 'serve']
        self.proc = None
        self.lines = None
        self.last_key = None
        self.starts = 0

    def _start(self):
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self.proc = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8',
                                     errors='replace', bufsize=1, creationflags=flags)
        self.starts += 1
        self.lines = queue.Queue()
        threading.Thread(target=_pump, args=(self.proc.stdout, self.lines), daemon=True).start()
        self.last_key = None

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:
                pass
        self.proc, self.last_key = None, None

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                pass
            self.kill()

    def call(self, req: Dict, timeout: float) -> Dict:
        if not self.alive():
            self.kill()
            self._start()
        try:
            self.proc.stdin.write(json.dumps(req, separators=(',', ':')) + '\n')
            self.proc.stdin.flush()
        except (OSError, ValueError) as e:
            self.kill()
            raise SolverError(f'write failed: {e}')
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            self.kill()
            raise SolverError(f'timeout after {timeout} s')
        if line is None:
            self.kill()
            raise SolverError('process exited')
        try:
            resp = json.loads(line)
        except ValueError:
            self.kill()
            raise SolverError('malformed reply')
        if not resp.get('ok'):
            self.last_key = None
            raise SolverError(f"solver error: {resp.get('error')}")
        return resp

    def solve_or_query(self, spot: Dict, solve: Dict, query: Dict, timeout: float) -> Tuple[Dict, bool]:
        """Query the held solve when the spot is the one solved last, else solve it. Returns (reply, solved)."""
        key = json.dumps([spot, solve], sort_keys=True)
        if key == self.last_key and self.alive():
            return self.call({'query': query}, timeout), False
        self.last_key = None
        resp = self.call({'spot': spot, 'solve': solve, 'query': query}, timeout)
        self.last_key = key
        return resp, True


def _pump(stream, q):
    try:
        for line in stream:
            q.put(line)
    except Exception:
        pass
    q.put(None)


_procs: Dict[Tuple[str, int], PfSolve] = {}


def process(exe: str, threads: int) -> PfSolve:
    key = (exe, threads)
    if key not in _procs:
        _procs[key] = PfSolve(exe, threads)
    return _procs[key]


@atexit.register
def close_all():
    for p in _procs.values():
        p.close()
    _procs.clear()


# ---------- one decision ----------

LIVE = (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)


def river_context(bot, game_state: Dict, sixmax: bool = False):
    """(the two live players, hero position 0/1, the OOP player, pot at the start of the river, effective stack there)
    or None when this is not a NLHE blinds river decision of a hand dealt to two players, or (sixmax) of a hand dealt
    to six players with exactly two live players."""
    board = game_state.get('community_cards') or []
    if len(board) != 5 or game_state.get('game_mode', 'blinds') != 'blinds':
        return None
    dealt = list(game_state.get('hand_players') or [])
    if len(dealt) == 2:
        players = dealt
        if bot not in players or any(p.status not in LIVE for p in players):
            return None
        oop = next((p for p in players if not p.is_dealer), None)
        if oop is None or sum(p.is_dealer for p in players) != 1:
            return None
    elif len(dealt) == 6 and sixmax:
        pos = sixmax_positions(dealt)
        players = [p for p in dealt if p.status in LIVE]
        if pos is None or len(players) != 2 or bot not in players:
            return None
        oop = min(players, key=lambda p: POSTFLOP_ORDER.index(pos[p.id]))
    else:
        return None
    # this river's bets are the live players' current_bet; a folded player's current_bet is left over from the street
    # it folded on and is already in the pot (a player who folded on this river leaves a third-party river action in
    # the log, which preflop_ranges_6max rejects)
    pot = game_state.get('pot_size', 0) - sum(p.current_bet for p in players)
    stack = min(p.chips + p.current_bet for p in players)
    if pot <= 0 or stack <= 0:
        return None
    return players, (0 if bot is oop else 1), oop, pot, stack


def _tables_of(bot):
    f = getattr(bot, '_expert_tables_in_use', None)
    return f() if f is not None else (bot.expert_tables or expert_tables.default())


def decide(bot, game_state: Dict, scrambled: bool = False, client=None,
           rng=random, ranges: str = 'chart', sixmax: bool = False) -> Optional[Tuple[PlayerAction, int]]:
    """The EXPERT river decision from a live solve, or None (the caller plays ADVANCED). Counts into
    bot.expert_stats: river_solver (decisions from the solver), river_solver_fail (timeout / error / dead process /
    reply that does not match the tree), river_no_line (no chart range for the preflop line), river_unmapped (the
    river line or the hero's hand cannot be put into the tree), river_capped (solve stopped by the time or
    iteration cap above the target; its strategy is still used), river_solves (fresh solves; the rest re-read the
    held solve). Fresh solve wall times go to bot.river_solve_times.

    ranges: 'chart' (the preflop-chart ranges, EXPECTED_RIVER.md), 'narrow' (narrowed by the flop and turn actions,
    poker_engine/river_ranges.py, EXPECTED_RANGE.md) or 'scrambled' (that narrowing computed on a wrong flop and turn:
    the C-range negative control). With narrowing it also counts river_narrowed (decisions sent to the solver with
    narrowed ranges), river_narrow_empty (decisions where a player's narrowed range was empty and the chart range
    was used for that player) and river_narrow_skip (flop/turn actions the model does not cover, summed over
    decisions); narrowing wall times go to bot.river_range_times.

    sixmax: also solve rivers of hands dealt to six players with exactly two live players (6-max chart ranges,
    docs/bots_expert/EXPECTED_MULTIWAY.md); counts river_6max_hu (such decisions that reached the checks above) and
    river_multiway (6-max rivers with three or more live players: never solved, the solver is two-player only).

    ranges 'freq' / 'oracle' (6-max only; docs/bots_expert/EXPECTED_FREQ_RANGE.md, poker_engine/freq_ranges.py): when
    the opponent's preflop line is a call of the hero's open (every other player folded), the opponent's chart range
    is replaced by the range from its observed preflop frequencies if the gate lets it in (freq), or by INTERMEDIATE's
    call probabilities at the node it faced (oracle); every other line keeps the chart; no flop/turn narrowing.
    Counted at solved decisions: river_range_line (that line), river_range_gate_in (freq: the opponent passed the
    gate, any line), river_range_replaced (the chart range was replaced)."""
    stats = bot.expert_stats
    dealt = list(game_state.get('hand_players') or [])
    six = sixmax and len(dealt) == 6
    if six and len(game_state.get('community_cards') or []) == 5 and bot in dealt:
        if sum(p.status in LIVE for p in dealt) >= 3:
            stats['river_multiway'] = stats.get('river_multiway', 0) + 1
            return None
    ctx = river_context(bot, game_state, sixmax)
    if ctx is None:
        return None
    players, hero, oop, pot, stack = ctx
    if six:
        stats['river_6max_hu'] = stats.get('river_6max_hu', 0) + 1
    log = game_state.get('hand_actions')
    bb = game_state.get('big_blind', 0)
    if log is None or not bb:
        stats['river_no_line'] += 1
        return None
    try:
        if six:
            pos = sixmax_positions(dealt)
            weights = preflop_ranges_6max(log, dealt, players, bb, _tables_of(bot))
        else:
            pos = None
            weights = preflop_ranges([e for e in log if e['stage'] == 'pre_flop'], players, bb, _tables_of(bot))
    except Unmapped:
        stats['river_no_line'] += 1
        return None
    river = [(0 if e['player'] == oop.id else 1, float(e['to']), bool(e['all_in']))
             for e in log if e['stage'] == 'river']
    try:
        tree, path, st = walk_river(pot, stack, river, hero)
    except Unmapped:
        stats['river_unmapped'] += 1
        return None
    board = [card_str(c) for c in game_state['community_cards']]
    hero_cards = [card_str(c) for c in bot.hole_cards]
    if scrambled:
        board = scrambled_board(board, hero_cards)
    if six:
        oop_pos = pos[oop.id]
        ip_pos = next(pos[p.id] for p in players if p is not oop)
        # chips in the pot from the four players who folded (blinds, at most: a chart line)
        dead = pot - sum(p.total_bet - p.current_bet for p in players)
    else:
        oop_pos, ip_pos, dead = 'BB', 'SB', 0       # heads-up: the dealer (SB) is in position after the flop
    narrowed = None
    solve_weights, freq = weights, None
    if six and ranges in ('freq', 'oracle'):
        freq = _freq_or_oracle(bot, ranges, game_state, log, dealt, players, pos, bb)
        if freq['weights'] is not None:
            solve_weights = dict(weights)
            solve_weights[freq['position']] = freq['weights']
    if ranges in ('narrow', 'scrambled'):
        r_oop, r_ip, narrowed = _narrowed(bot, game_state, players, weights, board, hero_cards, bb,
                                          ranges == 'scrambled', pos=pos, oop_pos=oop_pos, ip_pos=ip_pos, dead=dead)
    else:
        r_oop, r_ip = range_string(solve_weights[oop_pos], board), range_string(solve_weights[ip_pos], board)
    spot = {'board': ''.join(board), 'range_oop': r_oop, 'range_ip': r_ip, 'tree': tree.config()}
    cfg = settings()
    solve = {'max_iterations': cfg['max_iterations'], 'target_exploit_pct': cfg['target'], 'check_every': 10,
             'max_seconds': cfg['max_seconds'], 'storage': 'i16', 'algo': 'dcfr', 'gpu': False}
    query = {'path': [{'type': 'action', 'index': i} for i in path], 'hero': ''.join(hero_cards)}
    if client is None:
        exe = binary()
        if exe is None:
            return None
        client = process(exe, cfg['threads'])
    t0 = time.perf_counter()
    try:
        resp, solved = client.solve_or_query(spot, solve, query, cfg['timeout'])
    except SolverError:
        stats['river_solver_fail'] += 1
        return None
    if solved:
        stats['river_solves'] += 1
        bot.river_solve_times.append(time.perf_counter() - t0)
        if (resp.get('solve') or {}).get('stopped_by') not in (None, 'target'):
            stats['river_capped'] += 1
    node = resp.get('node') or {}
    legal = tree.legal(st)
    acts = node.get('actions') or []
    if (node.get('node_type') != 'action' or node.get('player') != hero or len(acts) != len(legal)
            or any(a.get('kind') != k or (k not in ('fold', 'check') and abs(float(a.get('amount', 0)) - to) > 1e-4)
                   for a, (k, to) in zip(acts, legal))):
        stats['river_solver_fail'] += 1
        return None
    h = node.get('hero') or {}
    strategy = h.get('strategy')
    if not strategy:
        stats['river_unmapped'] += 1                # hero's combo has no weight in its chart range
        return None
    if (len(strategy) != len(legal) or any(not isinstance(x, (int, float)) or x != x or x < 0 for x in strategy)
            or sum(strategy) <= 0):
        stats['river_solver_fail'] += 1
        return None
    k = _sample(strategy, rng)
    stats['river_solver'] += 1
    if freq is not None:
        stats['river_range_line'] += freq['line']
        stats['river_range_gate_in'] += bool(freq['gate'] and freq['gate']['in'])
        stats['river_range_replaced'] += freq['weights'] is not None
    if observers:
        opp = next(p for p in players if p is not bot)
        opp_pos = oop_pos if opp is oop else ip_pos
        payload = {'bot': bot, 'game_state': game_state, 'opponent': opp, 'opponent_position': opp_pos,
                   'chart': list(weights[opp_pos]), 'narrowed': dict(narrowed[opp_pos]) if narrowed else None,
                   'board': list(board), 'hero_cards': list(hero_cards)}
        if freq is not None:
            payload.update({'ranges': ranges, 'line_called_open': freq['line'], 'gate': freq['gate'],
                            'opp_range': list(freq['weights']) if freq['weights'] is not None else None,
                            'freq_built': freq['built'], 'floor': freq['floor']})
        _notify(payload)
    return to_engine(bot, game_state, tree, st, *legal[k])


def _freq_or_oracle(bot, ranges: str, game_state: Dict, log, dealt, players, pos: Dict[str, str], bb: int) -> Dict:
    """The opponent's replacement range for ranges 'freq' / 'oracle' (docs/bots_expert/EXPECTED_FREQ_RANGE.md):
    {'position': the opponent's seat name, 'line': 1 if its preflop line is a call of the hero's open, 'gate': the
    freq gate of its counts (None for oracle), 'weights': 169 class weights or None (keep the chart), 'built': the
    frequency range whether or not the gate let it in (None off the line or without counts), 'floor'}."""
    from . import freq_ranges
    opp = next(p for p in players if p is not bot)
    sb = game_state.get('small_blind') or bb // 2
    ctx = freq_ranges.called_one_open(log, dealt, bot.id, opp.id, bb, sb)
    out = {'position': pos[opp.id], 'line': int(ctx is not None), 'gate': None, 'weights': None, 'built': None,
           'floor': freq_ranges.floor()}
    if ranges == 'freq':
        counts = (bot.opponent_patterns.get(opp.id) or {}).get(freq_ranges.COUNT_KEY)
        out['gate'] = freq_ranges.gate(counts)
        if ctx is not None and counts and counts['n'] > 0:
            out['built'] = freq_ranges.freq_weights(counts)
            if out['gate']['in']:
                out['weights'] = out['built']
    elif ctx is not None:
        out['weights'] = freq_ranges.oracle_weights(ctx)
    return out


# ---------- read-only observers (measurement only; docs/bots_expert/EXPECTED_RANGE_FIT.md) ----------

observers: List = []          # callables f(payload), called after each solved decision; empty = nothing happens
observer_errors = 0           # exceptions raised by observers (swallowed so that they can never change play)


def _notify(payload: Dict) -> None:
    """Pass a solved decision's input ranges to the registered observers. payload: bot, game_state, opponent (the
    Player), opponent_position, chart (the opponent's 169 chart class weights the solve used), narrowed (the
    opponent's narrowed per-combo weights, river_ranges combo keys, or None), board (as fed to the solver),
    hero_cards. An observer must not touch the global random or the game; its exceptions are counted in
    observer_errors and never reach the caller."""
    global observer_errors
    for f in list(observers):
        try:
            f(payload)
        except Exception:
            observer_errors += 1


def _narrowed(bot, game_state: Dict, players, weights, board: List[str], hero_cards: List[str], bb: int,
              scramble_streets: bool, pos: Optional[Dict[str, str]] = None, oop_pos: str = 'BB',
              ip_pos: str = 'SB', dead: int = 0) -> Tuple[str, str, Dict]:
    """(range_oop, range_ip, {position: per-combo weights}) narrowed by the flop and turn actions (river_ranges.narrow). board: the board fed to
    the solver (its cards are removed from both ranges); the equities use the real flop and turn, or a wrong one
    for the C-range control. pos / dead: 6-max seat names by player id and the folded players' chips in the pot
    (None / 0 heads-up: positions 'SB' = the dealer and 'BB')."""
    from . import river_ranges
    t0 = time.perf_counter()
    real = [river_ranges.cint(card_str(c)) for c in game_state['community_cards']]
    hero = [river_ranges.cint(c) for c in hero_cards]
    streets = river_ranges.scrambled_streets(real, hero) if scramble_streets else real[:4]
    opp = next(p for p in players if p is not bot)
    if pos is None:
        me_pos = 'SB' if bot.is_dealer else 'BB'
        opp_pos = 'BB' if me_pos == 'SB' else 'SB'
    else:
        me_pos, opp_pos = pos[bot.id], pos[opp.id]
    # each player's read of the other, as ADVANCED computes it: the hero's counts of the opponent, and the
    # hero's counts of itself (what the opponent counts about the hero)
    reads = {me_pos: bot._opponent_profile(opp.id), opp_pos: bot._opponent_profile(bot.id)}
    log = [e for e in game_state['hand_actions'] if e['stage'] in ('flop', 'turn')]
    w, info = river_ranges.narrow(weights, log, players, bb, [river_ranges.cint(c) for c in board], reads,
                                  streets_board=streets, pos=pos, dead_money=dead)
    stats = bot.expert_stats
    stats['river_narrowed'] += 1
    stats['river_narrow_skip'] += info['skipped']
    if info['empty']:
        stats['river_narrow_empty'] += 1
    bot.river_range_times.append(time.perf_counter() - t0)
    return river_ranges.range_string(w[oop_pos]), river_ranges.range_string(w[ip_pos]), w


def _sample(probs: Sequence[float], rng=random) -> int:
    nonzero = [i for i, p in enumerate(probs) if p > 0]
    if len(nonzero) == 1:
        return nonzero[0]
    x, acc = rng.random() * sum(probs), 0.0
    for i, p in enumerate(probs):
        acc += p
        if x < acc:
            return i
    return nonzero[-1]


def _legal_map(bot, game_state: Dict) -> Dict[str, Dict]:
    legal = game_state.get('legal_actions')
    if legal is not None:
        return {a['type']: a for a in legal}
    # no list from the table: the engine's bounds from the game state (betting assumed open)
    max_to = bot.current_bet + bot.chips
    out = {'fold': {'type': 'fold'}}
    owe = max(0, game_state.get('current_bet', 0) - bot.current_bet)
    out['check' if owe == 0 else 'call'] = {'type': 'check' if owe == 0 else 'call', 'amount': owe}
    if max_to > game_state.get('current_bet', 0):
        if game_state.get('current_bet', 0) == 0:
            out['bet'] = {'type': 'bet', 'min': min(game_state.get('min_bet', 0), max_to), 'max': max_to}
        else:
            out['raise'] = {'type': 'raise', 'min': min(game_state.get('min_raise_to', 0), max_to), 'max': max_to}
    out['all_in'] = {'type': 'all_in', 'amount': max_to}
    return out


def to_engine(bot, game_state: Dict, tree: RiverTree, st: Dict, kind: str, to: float) -> Tuple[PlayerAction, int]:
    """A tree action -> a legal engine action, clamped to the table's legal actions (the engine applies the
    minimum bet / raise and the incomplete-raise rule; an amount at or above the stack is all in)."""
    legal = _legal_map(bot, game_state)
    owe = max(0, game_state.get('current_bet', 0) - bot.current_bet)
    if kind == 'fold':
        return (PlayerAction.FOLD, 0) if owe > 0 else (PlayerAction.CHECK, 0)
    if kind == 'check' or (kind == 'call' and owe <= 0):
        return PlayerAction.CHECK, 0
    if kind == 'call':
        return (PlayerAction.ALL_IN, bot.chips) if owe >= bot.chips else (PlayerAction.CALL, owe)
    if tree.is_allin(st, kind, to):
        if 'all_in' in legal:
            return PlayerAction.ALL_IN, bot.chips
        kind = 'raise' if owe > 0 else 'bet'
        to = bot.current_bet + bot.chips
    entry = legal.get('raise') or legal.get('bet')
    if entry is None:
        # the raise is not open to this player (incomplete all-in raise): call instead
        return to_engine(bot, game_state, tree, st, 'call' if owe > 0 else 'check', 0.0)
    amount = min(max(int(round(to)), entry['min']), entry['max'])
    if amount >= bot.current_bet + bot.chips:
        return PlayerAction.ALL_IN, bot.chips
    return (PlayerAction.RAISE if entry['type'] == 'raise' else PlayerAction.BET), amount
