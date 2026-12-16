"""Range-fit measurement (docs/bots_expert/EXPECTED_RANGE_FIT.md): the metric, its calibration property, the
read-only observer hook in river_solver, and the bench's --range-fit records."""
import math
import random
import time

import pytest

import range_fit as rf
from poker_engine import river_ranges, river_solver
from poker_engine.player import PlayerAction
from test_river_multiway import CONTROL, FakeClient, cards, tables6, to_river6  # noqa: F401  (fixture)

C = river_ranges.ALL_COMBOS


@pytest.fixture(autouse=True)
def _restore_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk6 replaces it for the whole process


def combo(s):
    return rf.combo_of([s[:2], s[2:]])


# ---------- the metric ----------

def test_tail_mass_and_fit_by_hand():
    a, b, c, d = combo('AhKh'), combo('QsQd'), combo('7c2d'), combo('9s8s')
    w = {a: 3.0, b: 2.0, c: 1.0}
    dead = [river_ranges.cint(x) for x in ('2h', '3h')]
    live = rf.live_combos(dead)
    assert len(live) == math.comb(50, 2)
    assert rf.tail_mass(w, live, a) == pytest.approx(0.5 * 3 / 6)
    assert rf.tail_mass(w, live, b) == pytest.approx((3 + 0.5 * 2) / 6)
    assert rf.tail_mass(w, live, c) == pytest.approx((5 + 0.5 * 1) / 6)
    f = rf.fit(w, dead, a, rand_combo=d)
    assert f['miss'] == 0 and f['m'] == pytest.approx(0.25) and f['live'] == 1225
    assert f['ig'] == pytest.approx(math.log2(3 / 6 * 1225))
    assert f['m_random'] == 1.0                           # the random combo is outside the range
    g = rf.fit(w, dead, d)
    assert g['miss'] == 1 and g['m'] == 1.0 and g['ig'] is None


def test_dead_cards_leave_the_range():
    a, b = combo('AhKh'), combo('QsQd')
    w = {a: 1.0, b: 1.0}
    f = rf.fit(w, [river_ranges.cint('Ah')], b)
    assert f['m'] == pytest.approx(0.5) and f['live'] == math.comb(51, 2)    # AhKh is dead: QsQd is the whole range
    assert rf.fit({a: 1.0}, [river_ranges.cint('Kh')], b) is None             # no live weight


def test_mean_tail_mass_is_one_half_when_the_range_is_the_truth():
    rng = random.Random(5)
    for ties in (False, True):
        w = {c: (rng.choice([0.0, 0.25, 1.0]) if ties else rng.random() ** 3) for c in C}
        live = rf.live_combos([])
        pop = [c for c in live if w[c] > 0]
        draws = rng.choices(pop, weights=[w[c] for c in pop], k=3000)
        ms = [rf.tail_mass(w, live, a) for a in draws]
        assert sum(ms) / len(ms) == pytest.approx(0.5, abs=0.02)
        uni = [rf.tail_mass(w, live, live[rng.randrange(len(live))]) for _ in range(3000)]
        assert sum(uni) / len(uni) > 0.55                          # a combo not drawn from the range sits lower


def test_combo_of_cards_and_strings_and_chart_weights():
    assert rf.combo_of(cards('AhKd')) == rf.combo_of(['Kd', 'Ah'])
    cw = [0.0] * 169
    cw[river_ranges.COMBO_CLASS[combo('AhKh')]] = 0.5
    w = rf.chart_weights(cw)
    assert w[combo('AsKs')] == 0.5 and w[combo('AsKd')] == 0.0 and len(w) == 1326


def _log(*entries):
    return [{'stage': 'pre_flop', 'player': p, 'action': a, 'to': to, 'all_in': False} for p, a, to in entries]


def test_preflop_role():
    open_call = _log(('p3', 'fold', 0), ('p5', 'raise', 50), ('p1', 'fold', 10), ('p2', 'call', 50))
    assert rf.preflop_role(open_call, 'p5', 20) == 'opener' and rf.preflop_role(open_call, 'p2', 20) == 'caller'
    three = open_call[:3] + _log(('p2', 'raise', 150), ('p5', 'call', 150))
    assert rf.preflop_role(three, 'p5', 20) == '3bet+'


def test_summary_arithmetic():
    recs = []
    for i, (miss, m, gain) in enumerate([(0, 0.2, 1.0), (0, 0.4, 3.0), (1, 1.0, -2.0), (0, 0.8, -4.0)]):
        recs.append({'world': 1, 'role': 'caller' if i % 2 else 'opener', 'gain': gain,
                     'chart': {'miss': miss, 'm': m, 'ig': None if miss else 1.0, 'm_random': 0.9}})
    s = rf.summarize(recs, 'chart')
    assert s['n'] == 4 and s['miss'] == 0.25 and s['m_mean'] == pytest.approx(0.6)
    sd = math.sqrt(sum((x - 0.6) ** 2 for x in (0.2, 0.4, 1.0, 0.8)) / 3)
    assert s['m_ci95'][0] == pytest.approx(0.6 - 1.96 * sd / 2) and s['top_half_cover'] == 0.5
    g = s['gain_link']
    assert g['diff'] == pytest.approx(-3.0 - 2.0) and g['tail_n'] == 2 and g['head_n'] == 2
    assert g['se'] == pytest.approx(math.sqrt(2.0 / 2 + 2.0 / 2))
    assert s['by_role']['opener'] == {'n': 2, 'miss': 0.5, 'm_mean': pytest.approx(0.6)}
    assert rf.summarize(recs, 'narrow') == {'n': 0}


# ---------- the observer hook ----------

def _decide(t, bot, observer=None, ranges='chart'):
    if observer is not None:
        river_solver.observers.append(observer)
    try:
        random.seed(3)
        d = river_solver.decide(bot, t._bot_game_state(bot), client=FakeClient(), sixmax=True, ranges=ranges)
        return d, random.getstate()
    finally:
        if observer is not None:
            river_solver.observers.remove(observer)


@pytest.mark.parametrize('ranges', ['chart', 'narrow'])
def test_observer_records_the_actual_hand_and_changes_nothing(tables6, ranges):
    t, s = to_river6(tables6, 'co_bb')
    plain = _decide(t, s['BB'], ranges=ranges)
    t, s = to_river6(tables6, 'co_bb')
    obs = rf.Observer(s['BB'].id, 1)
    obs.begin(1, 0, 2)
    observed = _decide(t, s['BB'], obs, ranges=ranges)
    obs.end(-1.5)
    assert observed == plain                                    # same decision, same global random state after
    (r,) = obs.records
    assert r['gain'] == -1.5 and r['opp_pos'] == 'CO' and r['role'] == 'opener'
    # the CO (AhKh) opens with weight 1 in the chart (every class but 72o): no miss, top of the range
    assert r['chart']['miss'] == 0 and r['chart']['m'] < 0.55
    assert (r.get('narrow') is not None) == (ranges == 'narrow')


def test_observer_sees_a_miss_and_its_errors_never_reach_play(tables6):
    t, s = to_river6(tables6, 'co_bb', holes={'CO': '7h2s', 'BB': 'QsQd', 'BTN': 'JcJs', 'SB': '8c8d'})
    obs = rf.Observer(s['BB'].id, 1)
    obs.begin(1, 0, 2)
    _decide(t, s['BB'], obs)
    obs.end(0.0)
    assert obs.records[0]['chart']['miss'] == 1 and obs.records[0]['chart']['m'] == 1.0   # the chart never opens 72o

    def boom(payload):
        raise RuntimeError('observer bug')
    t, s = to_river6(tables6, 'co_bb')
    plain = _decide(t, s['BB'])
    t, s = to_river6(tables6, 'co_bb')
    before = river_solver.observer_errors
    assert _decide(t, s['BB'], boom) == plain
    assert river_solver.observer_errors == before + 1


def test_observer_keeps_only_the_first_solved_decision_per_hand_and_ignores_others(tables6):
    t, s = to_river6(tables6, 'co_bb')
    obs = rf.Observer(s['BB'].id, 1)
    obs({'bot': s['BB']})                                       # outside begin/end: ignored
    obs.begin(1, 0, 2)
    _decide(t, s['BB'], obs)
    first = obs.current
    river_solver.observers.append(obs)
    try:
        river_solver.decide(s['BB'], t._bot_game_state(s['BB']), client=FakeClient(), sixmax=True)
    finally:
        river_solver.observers.remove(obs)
    assert obs.current is first
    obs.end(0.0)
    assert len(obs.records) == 1


# ---------- the bench ----------

def _fake_solver(monkeypatch):
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient())


def test_bench_range_fit_is_read_only_and_records_each_world(monkeypatch):
    import bench_variant_levels as bench
    _fake_solver(monkeypatch)
    trs = ('expert/sixmax=1/river=1', 'expert/sixmax=1/river=1/ranges=narrow')
    args = ('nlhe', trs, CONTROL, CONTROL, 24, 5, 0, 50)
    plain = bench.run_chunk6(*args, warmup=10, verify_every=4)
    fit = bench.run_chunk6(*args, warmup=10, verify_every=4, range_fit=True)
    for k in ('x', 'played', 'mismatches', 'expert_stats', 'exposure'):
        assert fit[k] == plain[k], k                            # recording changes no play
    assert plain['range_fit'] is None and fit['observer_errors'] == 0
    recs = fit['range_fit']
    assert recs and {r['world'] for r in recs} == {1, 2}
    keys = [(r['world'], r['deal'], r['seat']) for r in recs]
    assert len(keys) == len(set(keys))
    for w in (1, 2):
        n_hands = sum(1 for r in recs if r['world'] == w)
        assert n_hands <= fit['expert_stats'][w]['river_solver']
    assert all(r.get('narrow') is not None for r in recs if r['world'] == 2)
    assert not any(r.get('narrow') for r in recs if r['world'] == 1)
    # K1 in miniature: EXPERT opponents play the chart preflop, so their actual hand always has chart weight
    assert all(r['chart']['miss'] == 0 for r in recs)
    rs, _ = bench.summarize6('nlhe', trs, CONTROL, CONTROL, [fit])
    assert rs[0]['range_fit']['chart']['n'] == sum(1 for r in recs if r['world'] == 1)
    assert rs[1]['range_fit']['narrow']['n'] == sum(1 for r in recs if r['world'] == 2)
    assert rs[0]['observer_errors'] == 0 and len(rs[1]['range_fit_records']) == rs[1]['range_fit']['narrow']['n']
