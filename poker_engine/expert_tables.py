"""Strategy tables for the EXPERT bot level (NLHE only): push/fold and optional preflop tables.

Files (poker_engine/data/):
  pushfold_hu.json              heads-up push/fold equilibrium, written by tools/pushfold.py (schema: see
                                docs/bots_expert/PUSHFOLD.md). Always shipped.
  preflop_<game>_<depth>bb.json optional preflop strategies, game in {hu, 6max}, depth an integer number of big
                                blinds (schema: docs/bots_expert/PREFLOP_TABLE_SCHEMA.md). When no file is present the
                                EXPERT bot plays ADVANCED preflop above the push/fold depth.

Both loaders validate the whole file and raise ValueError on anything malformed; the bot treats a file that fails
to load as absent (and says so once on stdout), so a bad data file cannot stop a game.

Settings (environment):
  POKER_EXPERT_SWITCH_BB   SB first-in push/fold applies at effective stacks <= this many big blinds (default 0 = off)
  POKER_EXPERT_DATA_DIR    directory holding the files above (default poker_engine/data)
  POKER_EXPERT_6MAX        1 = EXPERT also reads the 6-max preflop charts shipped in <data dir>/6max/ (used in hands
                           dealt to exactly 6 players) and, when the river solve is on, solves 6-max rivers with two
                           live players (poker_engine/river_solver.py; docs/bots_expert/EXPECTED_MULTIWAY.md).
                           Default 1 since 2026-12-17 (docs/bots_expert/RESULTS_RIVER_DEFAULT.md); 0 = the 6max/
                           folder is not read. A 6max file placed in the data dir itself is read as before, whatever
                           this setting says.
"""
import json
import math
import os
import random
import re
from typing import Dict, List, Optional, Sequence, Tuple

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
SIXMAX_SUBDIR = '6max'      # the shipped 6-max charts, read only with POKER_EXPERT_6MAX=1
DEFAULT_SWITCH_BB = 0.0   # SB push/fold off by default: pre-registered switch rule, docs/bots_expert/RESULTS.md
RANKS = '23456789TJQKA'
GAMES = ('hu', '6max')
PREFLOP_FILE = re.compile(r'^preflop_(hu|6max)_(\d+)bb\.json$')
ACTION_LABEL = re.compile(r'^(fold|check|call|allin|raise_(\d+(\.\d+)?))$')
# a preflop table is used only when the effective stack is within this factor of the table's depth
DEPTH_TOLERANCE = 1.5
# a bet size off the table's grid snaps to the nearest size only within this factor
SIZE_TOLERANCE = 1.5


def class_names() -> List[str]:
    """The 169 starting-hand classes in the fixed order shared with tools/pushfold_check.py:
    AA, AKs, AKo, AQs, AQo, ..., A2o, KK, KQs, ..., 32s, 32o, 22."""
    out = []
    for hi in range(12, -1, -1):
        out.append(RANKS[hi] * 2)
        for lo in range(hi - 1, -1, -1):
            out.append(RANKS[hi] + RANKS[lo] + 's')
            out.append(RANKS[hi] + RANKS[lo] + 'o')
    return out


CLASSES = class_names()
CLASS_INDEX = {c: i for i, c in enumerate(CLASSES)}


def class_index(hole) -> int:
    """Index (into CLASSES) of two hole cards (poker_engine.card.Card)."""
    a, b = hole[0].rank.numeric_value - 2, hole[1].rank.numeric_value - 2
    hi, lo = max(a, b), min(a, b)
    if hi == lo:
        return CLASS_INDEX[RANKS[hi] * 2]
    return CLASS_INDEX[RANKS[hi] + RANKS[lo] + ('s' if hole[0].suit == hole[1].suit else 'o')]


def stack_key(stack_bb: float, lo: float = 1.0, hi: float = 25.0) -> str:
    """Nearest 0.5 bb grid point (halves round up), clamped to [lo, hi], formatted like the file's keys."""
    x = math.floor(stack_bb * 2 + 0.5) / 2
    return f'{min(hi, max(lo, x)):.1f}'


def _probs(v, n, what):
    if not isinstance(v, list) or len(v) != n:
        raise ValueError(f'{what}: expected a list of {n}')
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not (0.0 <= x <= 1.0) or x != x:
            raise ValueError(f'{what}: probability out of [0, 1]: {x!r}')
    return [float(x) for x in v]


def validate_pushfold(d: Dict) -> Dict:
    if not isinstance(d, dict) or d.get('schema') != 1:
        raise ValueError('pushfold: schema must be 1')
    if d.get('blinds') != {'sb': 0.5, 'bb': 1.0, 'ante': 0}:
        raise ValueError('pushfold: blinds must be sb 0.5, bb 1.0, ante 0')
    if d.get('classes') != CLASSES:
        raise ValueError('pushfold: classes must be the 169 classes in the documented order')
    stacks = d.get('stacks_bb')
    expected = [x / 2 for x in range(2, 51)]
    if stacks != expected:
        raise ValueError('pushfold: stacks_bb must be 1.0 .. 25.0 in steps of 0.5')
    keys = {f'{s:.1f}' for s in stacks}
    for table in ('sb_shove', 'bb_call'):
        t = d.get(table)
        if not isinstance(t, dict) or set(t) != keys:
            raise ValueError(f'pushfold: {table} must have one entry per stack')
        for k, v in t.items():
            _probs(v, 169, f'pushfold {table}[{k}]')
    e = d.get('exploitability_bb')
    if not isinstance(e, dict) or set(e) != keys:
        raise ValueError('pushfold: exploitability_bb must have one entry per stack')
    return d


def validate_preflop(d: Dict, game: str, depth: int) -> Dict:
    if not isinstance(d, dict) or d.get('schema') != 1:
        raise ValueError('preflop table: schema must be 1')
    if d.get('game') != game or d.get('depth_bb') != depth:
        raise ValueError(f'preflop table: game/depth_bb must match the file name ({game}, {depth})')
    if d.get('blinds') != {'sb': 0.5, 'bb': 1.0, 'ante': 0}:
        raise ValueError('preflop table: blinds must be sb 0.5, bb 1.0, ante 0')
    if d.get('classes') != CLASSES:
        raise ValueError('preflop table: classes must be the 169 classes in the documented order')
    nodes = d.get('nodes')
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError('preflop table: nodes must be a non-empty object')
    positions = ('SB', 'BB') if game == 'hu' else ('UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB')
    for key, node in nodes.items():
        parsed = parse_node_key(key)
        if parsed is None or parsed[0] not in positions or (parsed[2] is not None and parsed[2] not in positions):
            raise ValueError(f'preflop table: bad node key {key!r}')
        if not isinstance(node, dict):
            raise ValueError(f'preflop table: node {key!r} must be an object')
        actions = node.get('actions')
        if (not isinstance(actions, list) or not actions or len(set(actions)) != len(actions)
                or not all(isinstance(a, str) and ACTION_LABEL.match(a) for a in actions)):
            raise ValueError(f'preflop table: node {key!r} has bad actions {actions!r}')
        probs = node.get('probs')
        if not isinstance(probs, list) or len(probs) != 169:
            raise ValueError(f'preflop table: node {key!r} needs 169 probability rows')
        for i, row in enumerate(probs):
            row = _probs(row, len(actions), f'preflop table {key}[{CLASSES[i]}]')
            if abs(sum(row) - 1.0) > 1e-3:
                raise ValueError(f'preflop table: node {key!r} class {CLASSES[i]} sums to {sum(row)}')
    return d


NODE_KEY = re.compile(r'^([A-Z]+):(open|vs_([A-Z]+)_(open|3bet|4bet)_(allin|\d+(\.\d+)?))$')


def parse_node_key(key: str) -> Optional[Tuple[str, str, Optional[str], Optional[str]]]:
    """'BB:vs_SB_open_2.5' -> ('BB', 'open'|'3bet'|'4bet' kind facing, 'SB', '2.5'|'allin'); 'SB:open' ->
    ('SB', 'first_in', None, None)."""
    m = NODE_KEY.match(key)
    if not m:
        return None
    if m.group(2) == 'open':
        return m.group(1), 'first_in', None, None
    return m.group(1), m.group(4), m.group(3), m.group(5)


class ExpertTables:
    """Loads the EXPERT data files lazily. `permutation` (a list of 169 class indices) remaps every lookup:
    class i reads the row of class permutation[i] (the negative control of docs/bots_expert/EXPECTED.md)."""

    def __init__(self, data_dir: Optional[str] = None, permutation: Optional[Sequence[int]] = None,
                 extra_dirs: Optional[Sequence[str]] = None):
        self.data_dir = data_dir or os.environ.get('POKER_EXPERT_DATA_DIR') or DATA_DIR
        # further folders searched for preflop tables after data_dir (a depth found in data_dir wins)
        self.extra_dirs = list(extra_dirs or [])
        if permutation is not None and sorted(permutation) != list(range(169)):
            raise ValueError('permutation must be a permutation of 0..168')
        self.permutation = list(permutation) if permutation is not None else None
        self._pushfold = None
        self._pushfold_failed = False
        self._preflop: Dict[Tuple[str, int], Optional[Dict]] = {}
        self._depths: Optional[Dict[str, List[int]]] = None
        self._paths: Dict[Tuple[str, int], str] = {}

    def _row(self, idx: int) -> int:
        return self.permutation[idx] if self.permutation is not None else idx

    # ----- push/fold -----
    def pushfold(self) -> Optional[Dict]:
        if self._pushfold is None and not self._pushfold_failed:
            path = os.path.join(self.data_dir, 'pushfold_hu.json')
            try:
                with open(path, encoding='utf-8') as f:
                    self._pushfold = validate_pushfold(json.load(f))
            except (OSError, ValueError) as e:
                self._pushfold_failed = True
                print(f'EXPERT: push/fold table not used ({e})')
        return self._pushfold

    def sb_shove(self, stack_bb: float, idx: int) -> Optional[float]:
        d = self.pushfold()
        return None if d is None else d['sb_shove'][stack_key(stack_bb)][self._row(idx)]

    def bb_call(self, stack_bb: float, idx: int) -> Optional[float]:
        d = self.pushfold()
        return None if d is None else d['bb_call'][stack_key(stack_bb)][self._row(idx)]

    # ----- preflop tables -----
    def depths(self) -> Dict[str, List[int]]:
        if self._depths is None:
            self._depths = {g: [] for g in GAMES}
            for folder in [self.data_dir] + self.extra_dirs:
                try:
                    names = os.listdir(folder)
                except OSError:
                    names = []
                for name in names:
                    m = PREFLOP_FILE.match(name)
                    if m and (m.group(1), int(m.group(2))) not in self._paths:
                        self._paths[(m.group(1), int(m.group(2)))] = os.path.join(folder, name)
                        self._depths[m.group(1)].append(int(m.group(2)))
            for g in GAMES:
                self._depths[g].sort()
        return self._depths

    def preflop(self, game: str, stack_bb: float) -> Optional[Dict]:
        """The table for `game` whose depth is nearest to stack_bb (within DEPTH_TOLERANCE), or None."""
        depths = self.depths().get(game) or []
        if not depths or stack_bb <= 0:
            return None
        depth = min(depths, key=lambda d: abs(math.log(stack_bb / d)))
        if abs(math.log(stack_bb / depth)) > math.log(DEPTH_TOLERANCE):
            return None
        key = (game, depth)
        if key not in self._preflop:
            path = self._paths.get(key) or os.path.join(self.data_dir, f'preflop_{game}_{depth}bb.json')
            try:
                with open(path, encoding='utf-8') as f:
                    self._preflop[key] = validate_preflop(json.load(f), game, depth)
            except (OSError, ValueError) as e:
                self._preflop[key] = None
                print(f'EXPERT: preflop table {os.path.basename(path)} not used ({e})')
        return self._preflop[key]

    def preflop_node(self, table: Dict, hero: str, kind: str, villain: Optional[str],
                     size_bb: Optional[float], allin: bool) -> Optional[Dict]:
        """Find the node; a size off the grid snaps to the nearest size of the same kind within SIZE_TOLERANCE."""
        nodes = table['nodes']
        if kind == 'first_in':
            return nodes.get(f'{hero}:open')
        prefix = f'{hero}:vs_{villain}_{kind}_'
        if allin:
            return nodes.get(prefix + 'allin')
        best, best_err = None, math.log(SIZE_TOLERANCE)
        for key, node in nodes.items():
            if key.startswith(prefix) and not key.endswith('_allin'):
                size = float(key[len(prefix):])
                err = abs(math.log(size_bb / size))
                if err <= best_err:
                    best, best_err = node, err
        return best

    def sample(self, node: Dict, idx: int, rng=random) -> str:
        """Draw one action label for class idx (global random, like the other bots)."""
        row = node['probs'][self._row(idx)]
        actions = node['actions']
        nonzero = [i for i, p in enumerate(row) if p > 0]
        if len(nonzero) == 1:
            return actions[nonzero[0]]
        x, acc = rng.random() * sum(row), 0.0
        for a, p in zip(actions, row):
            acc += p
            if x < acc:
                return a
        return actions[nonzero[-1]]


_default: Optional[ExpertTables] = None
_default_6max: Optional[ExpertTables] = None


def default() -> ExpertTables:
    global _default
    if _default is None:
        _default = ExpertTables()
    return _default


def sixmax_dirs(data_dir: Optional[str] = None) -> List[str]:
    """The folder of the shipped 6-max charts, under the data dir in force."""
    return [os.path.join(data_dir or os.environ.get('POKER_EXPERT_DATA_DIR') or DATA_DIR, SIXMAX_SUBDIR)]


def default_6max() -> ExpertTables:
    """default() plus the shipped 6-max charts (used when POKER_EXPERT_6MAX is on)."""
    global _default_6max
    if _default_6max is None:
        _default_6max = ExpertTables(extra_dirs=sixmax_dirs())
    return _default_6max


def sixmax_on() -> bool:
    """The POKER_EXPERT_6MAX setting (default on since 2026-12-17)."""
    return os.environ.get('POKER_EXPERT_6MAX', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def switch_bb() -> float:
    try:
        return float(os.environ.get('POKER_EXPERT_SWITCH_BB', DEFAULT_SWITCH_BB))
    except ValueError:
        return DEFAULT_SWITCH_BB


def permutation(seed: int) -> List[int]:
    """A fixed permutation of the 169 classes (negative control)."""
    perm = list(range(169))
    random.Random(seed).shuffle(perm)
    return perm
