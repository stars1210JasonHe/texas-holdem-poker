"""
Bot decision thresholds, per variant and per level, from one table instead of constants scattered in bot.py.

The table is poker_engine/bot_thresholds.json:
  "base"      the NLHE values (exactly the constants bot.py used before this file existed; NLHE behaviour is
              pinned by tests/test_golden_master.py) and the fallback for every variant;
  "variants"  per-variant overrides, written by tests/derive_bot_thresholds.py: each NLHE strength threshold mapped
              through the variant's own distribution (same share of random hands passes it), so a threshold keeps
              its meaning ("top 20% of hands on this street vs this many opponents") when equities run closer
              together (PLO) or higher (Short Deck).

A value is a number (all streets), or {"pre_flop"|"flop"|"turn"|"river": value}, where a street's value may itself
be {"1".."5": value} by number of opponents ("5" also covers more). Pot-odds margins and probabilities stay in
"base" (they are not hand-strength percentiles), and stay overridable.

User override: set POKER_BOT_THRESHOLDS to a JSON file with the same shape; it is deep-merged over the defaults at
import. In code: set_profile(dict) / reset(). {"variants": {"plo": null}} makes PLO bots use the NLHE numbers again
(what they did before the per-variant table existed).
"""

import copy
import json
import os
from typing import Any, Dict, Optional

_DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bot_thresholds.json')
_ENV = 'POKER_BOT_THRESHOLDS'

_table: Dict[str, Any] = {}
_source = ''


def _merge(dst: Dict, src: Dict) -> Dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = copy.deepcopy(v)
    return dst


def _read(path: str) -> Dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def reset():
    """Defaults, plus the file named by POKER_BOT_THRESHOLDS if set."""
    global _table, _source
    _table = _read(_DEFAULT_PATH)
    _source = 'default'
    override = os.environ.get(_ENV)
    if override:
        _merge(_table, _read(override))
        _source = f'default+{os.path.abspath(override)}'


def set_profile(overrides: Optional[Dict], label: str = 'set_profile'):
    """Deep-merge overrides over the defaults (None = defaults only)."""
    global _source
    reset()
    if overrides:
        _merge(_table, overrides)
        _source = f'{_source}+{label}'


def source() -> str:
    return _source


def table() -> Dict:
    return copy.deepcopy(_table)


def get(variant_name: str, level: str, name: str, street: str = 'pre_flop', num_opponents: int = 1):
    """The threshold `name` for a level, in a variant, on a street, against num_opponents."""
    # a variant (or level) set to null in an override falls back to "base", i.e. plays the NLHE numbers
    v = (((_table.get('variants') or {}).get(variant_name) or {}).get(level) or {}).get(name)
    if v is None:
        v = _table['base'][level][name]
    if isinstance(v, dict):
        v = v[street]
        if isinstance(v, dict):
            v = v[str(max(1, min(num_opponents, 5)))]
    return v


class View:
    """Thresholds of one level for one decision: view['name'] -> value for this variant / street / opponents."""
    __slots__ = ('variant', 'level', 'street', 'n')

    def __init__(self, variant_name: str, level: str, street: str, num_opponents: int):
        self.variant, self.level, self.street, self.n = variant_name, level, street, num_opponents

    def __getitem__(self, name: str):
        return get(self.variant, self.level, name, self.street, self.n)


reset()
