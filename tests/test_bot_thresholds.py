"""The per-variant bot threshold table (poker_engine/bot_thresholds.py + .json).

- "base" holds exactly the constants bot.py used before the table existed (NLHE play is additionally pinned by
  tests/test_golden_master.py);
- lookups by street and opponent count, the null-variant fallback and the POKER_BOT_THRESHOLDS override work;
- the generated Short Deck / PLO entries are complete (every street, every opponent bucket) and keep the NLHE
  ordering of related thresholds (a mapping through quantiles is monotone, so it must);
- the instrument's probes are read-only: a probed bot run deals and acts exactly like an unprobed one.
"""
import json
import os
import subprocess
import sys

import pytest

from poker_engine import bot_thresholds as bt

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

ORIGINAL_CONSTANTS = {
    'beginner': {'preflop_scale_lo': 0.30, 'preflop_scale_span': 0.55, 'bet_strength': 0.7, 'allin_strength': 0.8,
                 'fold_below': 0.15, 'marginal_below': 0.35, 'marginal_fold_pot_odds': 0.3,
                 'marginal_call_prob': 0.7, 'medium_below': 0.6, 'medium_call_prob': 0.85, 'strong_raise_prob': 0.4},
    'intermediate': {'mc_iterations': 1000, 'position_bonus_early': -0.03, 'position_bonus_late': 0.03,
                     'value_bet': 0.65, 'semibluff_min': 0.4, 'semibluff_prob': 0.15, 'allin_odds_factor': 1.1,
                     'call_margin': 0.05, 'big_raise': 0.75, 'min_raise': 0.62, 'min_raise_prob': 0.4,
                     'loose_call_margin': 0.03, 'loose_call_prob': 0.3, 'size_big': 0.8, 'size_mid': 0.65},
    'advanced': {'mc_iterations': 1500, 'open_check_early': 0.64, 'open_check_middle': 0.60, 'open_check_late': 0.56,
                 'loose_table_tightness': 0.4, 'value_loose': 0.55, 'value': 0.6, 'big_value': 0.8,
                 'semibluff_min': 0.3, 'semibluff_prob_late': 0.3, 'semibluff_prob': 0.15, 'river_bluff_max': 0.2,
                 'threebet': 0.72, 'open_facing_early': 0.62, 'open_facing_middle': 0.58, 'open_facing_late': 0.55,
                 'margin_base': 0.03, 'margin_depth': 0.05, 'raise_equity': 0.75, 'bluffraise_max': 0.15,
                 'bluffraise_aggression': 0.6, 'bluffraise_prob': 0.05},
}
STREETS = ('pre_flop', 'flop', 'turn', 'river')


@pytest.fixture(autouse=True)
def _fresh_table():
    bt.reset()
    yield
    bt.reset()


def test_base_is_the_original_nlhe_constants():
    base = bt.table()['base']
    assert base == ORIGINAL_CONSTANTS
    for level, names in ORIGINAL_CONSTANTS.items():
        for name, value in names.items():
            for street in STREETS:
                for n in (1, 3, 8):
                    got = bt.get('nlhe', level, name, street, n)
                    assert got == value and type(got) is type(value), (level, name, street, n, got)


@pytest.mark.parametrize('variant', ['short_deck', 'plo'])
def test_variant_entries_complete_and_ordered(variant):
    entries = bt.table()['variants'][variant]
    for level, names in entries.items():
        for name, v in names.items():
            assert set(v) == set(STREETS), (variant, level, name)
            for street in ('flop', 'turn', 'river'):
                if isinstance(v[street], dict):
                    assert set(v[street]) == {'1', '2', '3', '4', '5'}, (variant, level, name, street)
    g = lambda level, name, street, n=1: bt.get(variant, level, name, street, n)  # noqa: E731
    for street in ('flop', 'turn', 'river'):
        for n in (1, 2, 3, 4, 5):
            assert g('advanced', 'big_value', street, n) >= g('advanced', 'value', street, n) \
                >= g('advanced', 'value_loose', street, n) >= g('advanced', 'semibluff_min', street, n)
            assert g('intermediate', 'big_raise', street, n) >= g('intermediate', 'value_bet', street, n) \
                >= g('intermediate', 'semibluff_min', street, n)
        assert g('beginner', 'fold_below', street) <= g('beginner', 'marginal_below', street) \
            <= g('beginner', 'medium_below', street)
    assert g('advanced', 'threebet', 'pre_flop') >= g('advanced', 'open_check_early', 'pre_flop') \
        >= g('advanced', 'open_check_middle', 'pre_flop') >= g('advanced', 'open_check_late', 'pre_flop')


def test_lookup_shapes_fallback_and_override(tmp_path):
    bt.set_profile({'variants': {'plo': {'advanced': {'value': {'pre_flop': 0.5, 'flop': {'1': 0.11, '2': 0.12,
                    '3': 0.13, '4': 0.14, '5': 0.15}, 'turn': 0.2, 'river': 0.3}}}}}, 'test')
    assert bt.get('plo', 'advanced', 'value', 'flop', 1) == 0.11
    assert bt.get('plo', 'advanced', 'value', 'flop', 5) == 0.15
    assert bt.get('plo', 'advanced', 'value', 'flop', 9) == 0.15        # 5 covers more opponents
    assert bt.get('plo', 'advanced', 'value', 'turn', 3) == 0.2
    assert bt.get('plo', 'advanced', 'margin_base', 'turn', 3) == 0.03  # not overridden -> base
    bt.set_profile({'variants': {'plo': None}}, 'null')
    assert bt.get('plo', 'advanced', 'value', 'flop', 1) == 0.6          # null variant -> NLHE numbers
    p = tmp_path / 'override.json'
    p.write_text(json.dumps({'base': {'beginner': {'bet_strength': 0.9}}}), encoding='utf-8')
    os.environ['POKER_BOT_THRESHOLDS'] = str(p)
    try:
        bt.reset()
        assert bt.get('nlhe', 'beginner', 'bet_strength') == 0.9
        assert 'override.json' in bt.source()
    finally:
        del os.environ['POKER_BOT_THRESHOLDS']


def _record(tmp_path, tag, probed):
    out = tmp_path / f'{tag}.jsonl'
    code = (
        'import sys; sys.path.insert(0, r"%s"); sys.path.insert(0, r"%s");' % (HERE, os.path.join(HERE, 'golden')) +
        ('import instrument_bot_decisions as ib; ib._install_probes();' if probed else '') +
        'import variant_bot_recorder as rec; rec.run(r"%s", 12, 4242, "plo")' % out)
    env = dict(os.environ, PYTHONHASHSEED='0', PYTHONUTF8='1')
    r = subprocess.run([sys.executable, '-c', code], cwd=REPO, env=env, capture_output=True,
                       encoding='utf-8', errors='replace', timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    return out.read_bytes()


def test_instrument_probes_do_not_change_play(tmp_path):
    plain, probed = _record(tmp_path, 'plain', False), _record(tmp_path, 'probed', True)
    assert plain and plain == probed
