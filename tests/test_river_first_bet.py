"""River solve only when facing a bet, ADVANCED's rule when the hero can bet (docs/bots_expert/EXPECTED_RIVER_FIRST_BET.md).

- with riverbet=advanced, a river decision with nothing to call is ADVANCED's (no solver call, counted as
  river_bet_advanced) and a decision facing a bet is the solve's;
- the default (attribute None, no environment setting) and riverbet=solver solve both, as before; the environment
  setting POKER_EXPERT_RIVER_BET=advanced is read when the attribute is None;
- the bench accepts riverbet as a river-only option; in a bench chunk the A world has no solver check on the river
  (K7) while the T1 world has some, and the pairing holds.
"""
import os
import random
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import loss_source as ls  # noqa: E402
from poker_engine import river_solver  # noqa: E402
from poker_engine.player import PlayerAction  # noqa: E402
from test_expert_bot import act  # noqa: E402
from test_river_multiway import tables6, to_river6  # noqa: E402,F401
from test_river_solver import FakeClient  # noqa: E402

CONTROL = 'expert/sixmax=1/river=0'
A = 'expert/sixmax=1/river=1/riverbet=advanced'
T1 = 'expert/sixmax=1/river=1'


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk6 replaces it for the whole process
    for k in ('POKER_EXPERT_6MAX', 'POKER_EXPERT_RIVER', 'POKER_EXPERT_RIVER_BET'):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def solver(monkeypatch):
    calls = []
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: calls.append(1) or FakeClient(pick=0))
    return calls


def river_bb(tables6, setting):
    """The BB on a 6-max river (CO opened, BB called, checked down), first to act; the live solve on."""
    t, s = to_river6(tables6, 'co_bb')
    bb = s['BB']
    bb.expert_river, bb.expert_sixmax, bb.expert_river_bet = 'on', True, setting
    return t, s, bb


def test_can_bet_goes_to_advanced_and_facing_a_bet_to_the_solve(tables6, solver):
    t, s, bb = river_bb(tables6, 'advanced')
    random.seed(2)
    bb.decide_action(t._bot_game_state(bb))
    st = bb.expert_stats
    assert solver == [] and st['river_bet_advanced'] == 1 and st['advanced'] == 1 and st['river_solver'] == 0
    act(t, bb, PlayerAction.CHECK)
    act(t, s['CO'], PlayerAction.BET, 60)
    d = bb.decide_action(t._bot_game_state(bb))
    assert len(solver) == 1 and st['river_solver'] == 1 and st['river_bet_advanced'] == 1
    assert d[0] in (PlayerAction.FOLD, PlayerAction.CALL, PlayerAction.RAISE, PlayerAction.ALL_IN)


@pytest.mark.parametrize('setting', [None, 'solver'])
def test_default_and_solver_setting_solve_when_the_hero_can_bet(tables6, solver, setting):
    t, s, bb = river_bb(tables6, setting)
    random.seed(2)
    bb.decide_action(t._bot_game_state(bb))
    st = bb.expert_stats
    assert len(solver) == 1 and st['river_solver'] == 1 and st['river_bet_advanced'] == 0 and st['advanced'] == 0


def test_environment_setting_is_read_when_the_attribute_is_unset(tables6, solver, monkeypatch):
    monkeypatch.setenv('POKER_EXPERT_RIVER_BET', 'advanced')
    t, s, bb = river_bb(tables6, None)
    random.seed(2)
    bb.decide_action(t._bot_game_state(bb))
    assert solver == [] and bb.expert_stats['river_bet_advanced'] == 1
    bb2 = river_bb(tables6, 'solver')[2]
    assert bb2._expert_river_bet() == 'solver'                          # the bench option wins over the env


def test_with_the_solve_off_the_switch_does_nothing(tables6, solver):
    t, s, bb = river_bb(tables6, 'advanced')
    bb.expert_river = 'off'
    random.seed(2)
    bb.decide_action(t._bot_game_state(bb))
    assert solver == [] and bb.expert_stats['river_bet_advanced'] == 0 and bb.expert_stats['advanced'] == 1


def test_bench_option_is_river_only():
    import bench_variant_levels as bench
    assert bench.make_bot('a', 'A', A, 1000).expert_river_bet == 'advanced'
    assert bench.make_bot('a', 'A', T1, 1000).expert_river_bet is None
    with pytest.raises(ValueError):
        bench.make_bot('a', 'A', 'expert/riverbet=maybe', 1000)
    bench.check_river_only(A, CONTROL)


def test_solver_river_checks_counts_only_solver_checks():
    rec = {'river': [('check', 0), ('call', 60)], 'dec': [('turn', 'advanced'), ('river', 'river_solver'),
                                                         ('river', 'river_solver')]}
    assert ls.solver_river_checks(rec) == 1
    rec['dec'][1] = ('river', 'advanced')
    assert ls.solver_river_checks(rec) == 0


def test_bench_chunk_a_world_has_no_solver_check(monkeypatch):
    import bench_variant_levels as bench
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient())
    out = bench.run_chunk6('nlhe', (A, T1), CONTROL, CONTROL, 30, 5, 0, 50, warmup=10, verify_every=3,
                           loss_source=True)
    assert out['mismatches'] == [0, 0, 0] and sum(out['checked']) > 0
    sa, st = out['expert_stats'][1], out['expert_stats'][2]
    assert sa['river_bet_advanced'] > 0 and st['river_bet_advanced'] == 0 and sa['river_solver'] > 0
    recs = [ls.loads(r) for r in out['loss_records']]
    worlds = [(0, CONTROL, 'control'), (1, A, 'treatment'), (2, T1, 'treatment')]
    s = ls.summarize(recs, worlds, out['x'], bench.BB)
    assert s['checks']['sum_errors'] == 0 and s['checks']['x_errors'] == 0
    assert s['checks']['river_solver_checks'][A] == 0 and s['checks']['river_solver_checks'][T1] > 0
