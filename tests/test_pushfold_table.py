"""The heads-up push/fold table (poker_engine/data/pushfold_hu.json) and the equity data it was solved on.

Checks that do not trust the generator (tools/pushfold.py, numpy):
- the exploitability of the SHIPPED strategies, recomputed with the pure-Python best response
  (tools/pushfold_check.py), is <= 0.001 bb at every stack and matches the number written in the file;
- a perturbed strategy (5 classes flipped) is measurably exploitable (the check can fail);
- the equity matrix: exact combo counts by hand, E(A,B) + E(B,A) = 1, and a Monte Carlo estimate with the engine's own
  evaluator (poker_engine.equity.eval7, a different evaluator) for a few class pairs;
- the toy [0,1] jam-or-fold game: the closed form is an equilibrium of the discretised game by the same best
  response, a wrong closed form is not; and (numpy only) the solver reproduces the closed form.
"""
import json
import math
import os
import random

import pytest

from tools import pushfold_check as chk
from poker_engine import expert_tables

TARGET = 0.001


@pytest.fixture(scope='module')
def table():
    return chk.load_pushfold()


@pytest.fixture(scope='module')
def game():
    return chk.load_equity()


def test_schema_and_conventions(table):
    expert_tables.validate_pushfold(table)
    assert table['classes'][:3] == ['AA', 'AKs', 'AKo'] and table['classes'][-1] == '22'
    assert len(table['classes']) == 169 and len(set(table['classes'])) == 169
    assert list(table['sb_shove']) == [f'{x / 2:.1f}' for x in range(2, 51)]
    meta = table['meta']
    assert 'INCLUDING the posted blind' in meta['game']
    assert 'NashConv' in meta['exploitability'] and 'SB best-response gain plus BB' in meta['exploitability']
    assert meta['toy_control']['pass'] is True


def test_exploitability_independent_best_response(table, game):
    p, E = game
    worst = 0.0
    for key in table['sb_shove']:
        S = float(key)
        e = chk.exploitability(p, E, S, table['sb_shove'][key], table['bb_call'][key])
        assert e >= -1e-12
        assert e <= TARGET, (key, e)
        assert math.isclose(e, table['exploitability_bb'][key], rel_tol=0.01, abs_tol=1e-9), key
        worst = max(worst, e)
    assert worst <= TARGET


def test_perturbed_strategy_is_exploitable(table, game):
    """Negative control: flip 5 pure SB classes and 5 pure BB classes at 10 bb."""
    p, E = game
    key = '10.0'
    s = list(table['sb_shove'][key])
    c = list(table['bb_call'][key])
    for v in (s, c):
        pure = [i for i, x in enumerate(v) if x in (0.0, 1.0)]
        for i in random.Random(5).sample(pure, 5):
            v[i] = 1.0 - v[i]
    assert chk.exploitability(p, E, 10.0, s, c) > 10 * TARGET


def test_best_response_gains_are_each_nonnegative(table, game):
    p, E = game
    s, c = table['sb_shove']['10.0'], table['bb_call']['10.0']
    v = chk.game_value(p, E, 10.0, s, c)
    assert chk.best_response_sb(p, E, 10.0, c)[0] >= v - 1e-12
    assert chk.best_response_bb(p, E, 10.0, s)[0] <= v + 1e-12


def test_combo_counts_with_card_removal():
    with open(chk.EQUITY_PATH, encoding='utf-8') as f:
        d = json.load(f)
    n, idx = d['pairs'], {c: i for i, c in enumerate(d['classes'])}
    assert n[idx['AA']][idx['AA']] == 6          # each AA combo misses exactly one other AA combo
    assert n[idx['AA']][idx['AKs']] == 12        # 4 AKs x the 3 AA combos without its ace
    assert n[idx['AKo']][idx['AA']] == 36        # 12 AKo x 3
    assert n[idx['AKs']][idx['QJo']] == 4 * 12   # no shared rank: no removal
    assert sum(map(sum, n)) == 1326 * 1225
    # symmetry of the exact sums: wins of A over B plus wins of B over A cover every board
    for a in range(169):
        for b in range(169):
            assert d['num2'][a][b] + d['num2'][b][a] == 2 * n[a][b] * d['boards_per_pair']


def _combos(name):
    r = {ch: i + 2 for i, ch in enumerate(chk.RANKS)}
    hi, lo = r[name[0]], r[name[1]]
    out = []
    for s1 in range(4):
        for s2 in range(4):
            if hi == lo and s2 <= s1:
                continue
            if len(name) == 3 and (name[2] == 's') != (s1 == s2):
                continue
            out.append((hi * 4 + s1, lo * 4 + s2))
    return out


@pytest.mark.parametrize('a,b', [('AA', 'KK'), ('AKs', 'QQ'), ('AKo', '22'), ('72o', 'AA'), ('T9s', 'AKo'),
                                 ('55', 'AKs')])
def test_equity_against_engine_evaluator(game, a, b):
    """Second instrument: sample compatible combo pairs uniformly and boards, rank with poker_engine.equity.eval7."""
    from poker_engine.equity import eval7, FULL_DECK
    p, E = game
    names = chk.class_names()
    ia, ib = names.index(a), names.index(b)
    pairs = [(x, y) for x in _combos(a) for y in _combos(b) if not set(x) & set(y)]
    rng = random.Random(1234)
    n, score = 6000, 0.0
    for _ in range(n):
        x, y = rng.choice(pairs)
        deck = [c for c in FULL_DECK if c not in x and c not in y]
        board = rng.sample(deck, 5)
        vx, vy = eval7(list(x) + board), eval7(list(y) + board)
        score += 1.0 if vx > vy else (0.5 if vx == vy else 0.0)
    est = score / n
    se = math.sqrt(max(est * (1 - est), 0.01) / n)
    assert abs(est - E[ia][ib]) < 4 * se, (a, b, est, E[ia][ib])


def _toy_strategy(n, S, b, m, k):
    """Discretised closed-form strategy: the BB calls the part of the hand range above b (the bucket holding b
    with the fraction of it above b); the SB jams the same hands plus bluffs of measure k*m from the bottom."""
    call = [min(1.0, max(0.0, (i + 1) - b * n)) for i in range(n)]
    shove = list(call)
    bluff = k * m * n
    for i in range(n):
        room = 1.0 - shove[i]
        if room > 0 and bluff > 0:
            x = min(room, bluff)
            shove[i] += x
            bluff -= x
    return shove, call


@pytest.mark.parametrize('S', [2.0, 5.0, 10.0, 20.0])
def test_toy_closed_form_is_an_equilibrium(S):
    n = 200
    p, E = chk.toy_game(n)
    cf = chk.toy_closed_form(S)
    k = (S - 1) / (2 * S)
    shove, call = _toy_strategy(n, S, cf['call_threshold'], cf['jam_frequency'], k)
    e = chk.exploitability(p, E, S, shove, call)
    assert e < S / n ** 2, e
    assert abs(chk.game_value(p, E, S, shove, call) - cf['value']) < S / n ** 2
    # a wrong closed form (no bluffs: the SB jams only above the BB's threshold) is clearly exploitable
    wrong_shove = list(call)
    assert chk.exploitability(p, E, S, wrong_shove, call) > 0.01


def test_toy_solver_matches_closed_form():
    np = pytest.importorskip('numpy')   # the generator needs numpy; the app does not
    from tools import pushfold
    out = pushfold.toy_control(100)
    assert out['pass'], out
