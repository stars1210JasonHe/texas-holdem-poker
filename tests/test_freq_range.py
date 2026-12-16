"""Opponent ranges from observed preflop frequencies, and the INTERMEDIATE oracle range
(docs/bots_expert/EXPECTED_FREQ_RANGE.md, poker_engine/freq_ranges.py).

- counting: only actions at 6-max chart nodes vs one open, as fold / call / raise with the chart's call and raise
  shares at that node; nothing counted with the setting off; the global random is never touched;
- the gate by hand, and on simulated opponents (n = 30): it fires on < 15% of 1,000 chart-playing opponents and on
  > 80% of INTERMEDIATE opponents (the real bot's decisions at real 6-max table states);
- the frequency band by hand;
- the oracle: per class, 2,000 sampled INTERMEDIATE decisions at a fixed node lie in the binomial 99% interval of
  the oracle's call probability; the public state at the call is rebuilt from the hand log exactly as the table gave
  it to the opponent;
- the river solve: only the opponent's range on the "called one open" line changes, the global random is consumed
  as with the chart;
- the bench: options, the oracle refusal, the counts follow the warm-up and the pairing check holds.
"""
import math
import random
import re
import time

import pytest

from poker_engine import expert_tables, freq_ranges as fr, river_solver
from poker_engine.bot import BotLevel
from poker_engine.player import PlayerAction
from test_expert_bot import act, new_table
from test_river_multiway import CONTROL, NAMES, seat, tables6, to_river6  # noqa: F401  (fixture)
from test_river_solver import FakeClient, cards, parse_range

CI = expert_tables.CLASS_INDEX
F, C, R = PlayerAction.FOLD, PlayerAction.CALL, PlayerAction.RAISE
PREFLOP_ORDER = ('UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB')


@pytest.fixture(autouse=True)
def _restore_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk6 replaces it for the whole process
    monkeypatch.delenv('POKER_EXPERT_6MAX', raising=False)
    monkeypatch.delenv('POKER_EXPERT_RIVER_RANGES', raising=False)


@pytest.fixture(scope='module')
def chart50():
    return expert_tables.default_6max().preflop('6max', 50)


def counts_of(bot, pid):
    return (bot.opponent_patterns.get(pid) or {}).get(fr.COUNT_KEY)


# ---------- the chart node and its shares ----------

def test_node_shares_by_hand(tables6):
    node = tables6.preflop('6max', 50)['nodes']['BB:vs_CO_open_2.5']   # default [.25 .5 .25 0], AA raise, 32o fold
    pc, pr = fr.node_shares(node)
    assert pc == pytest.approx((1326 * 0.5 - 6 * 0.5 - 12 * 0.5) / 1326)
    assert pr == pytest.approx((1326 * 0.25 - 6 * 0.25 + 6 * 1.0 - 12 * 0.25) / 1326)


def test_facing_open_and_classify():
    log = [{'stage': 'pre_flop', 'player': p, 'action': a, 'to': to, 'all_in': False}
           for p, a, to in (('u', 'fold', 0), ('h', 'raise', 50), ('c', 'fold', 0))]
    assert fr.facing_open(log, 'b', 20)['player'] == 'h'
    assert fr.facing_open(log, 'h', 20) is None                           # the opener itself
    limp = [dict(log[0], action='call', to=20)] + log[1:]
    assert fr.facing_open(limp, 'b', 20) is None                          # a limp before the raise
    called = log + [{'stage': 'pre_flop', 'player': 'b', 'action': 'call', 'to': 50, 'all_in': False}]
    assert fr.facing_open(called, 's', 20) is None                        # somebody already called it
    assert fr.classify({'action': 'all_in', 'to': 50}, 50) == 'call'       # all in for no more than the bet
    assert fr.classify({'action': 'all_in', 'to': 51}, 50) == 'raise'
    assert fr.classify({'action': 'check', 'to': 0}, 50) is None


def _counting_table(tables, hero_name='UTG', on=True):
    t, ps = new_table(6, [50] * 6, [BotLevel.EXPERT] * 6)
    s = {n: seat(ps, n) for n in NAMES}
    for p in ps:
        p.expert_tables = tables
    s[hero_name].expert_preflop_counts = on
    return t, s


def test_the_table_reports_and_the_hero_counts_only_vs_open_nodes(tables6):
    t, s = _counting_table(tables6)
    hero = s['UTG']
    state = random.getstate()
    for w, a, *amt in [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', F), ('SB', F), ('BB', C)]:
        act(t, s[w], a, *amt)
    assert random.getstate() == state                                     # counting draws no random number
    node = tables6.preflop('6max', 50)['nodes']
    pc_b, pr_b = fr.node_shares(node['BTN:vs_CO_open_2.5'])
    pc_bb, pr_bb = fr.node_shares(node['BB:vs_CO_open_2.5'])
    assert counts_of(hero, s['BTN'].id) == {'n': 1, 'calls': 0, 'raises': 0, 'sum_pc': pc_b, 'sum_pr': pr_b,
                                            'var_c': pc_b * (1 - pc_b), 'var_r': pr_b * (1 - pr_b)}
    assert counts_of(hero, s['BB'].id)['calls'] == 1 and counts_of(hero, s['BB'].id)['sum_pc'] == pc_bb
    assert counts_of(hero, s['SB'].id) is None                            # SB:vs_CO_open is not in this chart
    assert counts_of(hero, s['HJ'].id) is None                            # folded before any raise
    assert counts_of(hero, s['CO'].id) is None                            # the opener's action is not vs an open
    assert counts_of(hero, hero.id) is None
    for other in ('HJ', 'CO', 'BTN', 'SB', 'BB'):                         # the setting is off for the others
        assert not any(fr.COUNT_KEY in p for p in s[other].opponent_patterns.values())


def test_three_bet_is_counted_as_a_raise_and_later_actions_are_not(tables6):
    t, s = _counting_table(tables6)
    for w, a, *amt in [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', F), ('SB', F), ('BB', R, 150), ('CO', C)]:
        act(t, s[w], a, *amt)
    hero = s['UTG']
    assert counts_of(hero, s['BB'].id)['raises'] == 1 and counts_of(hero, s['BB'].id)['n'] == 1
    assert counts_of(hero, s['CO'].id) is None                            # CO faced a 3-bet, not an open


def test_nothing_is_counted_with_the_setting_off(tables6):
    t, s = _counting_table(tables6, on=None)
    for w, a, *amt in [('UTG', F), ('HJ', F), ('CO', R, 50), ('BTN', F), ('SB', F), ('BB', C)]:
        act(t, s[w], a, *amt)
    for p in s.values():
        assert not any(fr.COUNT_KEY in x for x in p.opponent_patterns.values())


def test_counting_follows_the_ranges_setting(tables6, monkeypatch):
    monkeypatch.setenv('POKER_EXPERT_RIVER_RANGES', 'freq')
    t, s = _counting_table(tables6, on=None)
    assert s['UTG']._expert_counts_on() and s['UTG']._expert_river_ranges() == 'freq'
    monkeypatch.setenv('POKER_EXPERT_RIVER_RANGES', 'oracle')            # the oracle is never a setting
    assert s['UTG']._expert_river_ranges() == 'chart' and not s['UTG']._expert_counts_on()


# ---------- the gate ----------

def test_gate_by_hand():
    c = fr.new_counts()
    for label in ['call'] * 6 + ['fold'] * 4:
        fr.record(c, label, 0.2, 0.1)
    g = fr.gate(c)
    assert g['n'] == 10
    assert g['z_call'] == pytest.approx((6 - 2.0) / math.sqrt(10 * 0.16))
    assert g['z_raise'] == pytest.approx((0 - 1.0) / math.sqrt(10 * 0.09))
    assert g['in']                                                        # |z_call| = 3.16 > 2, n >= 8
    small = fr.new_counts()
    for label in ['call'] * 7:
        fr.record(small, label, 0.2, 0.1)
    assert not fr.gate(small)['in'] and abs(fr.gate(small)['z_call']) > 2   # n = 7 < 8
    assert fr.gate(None) == {'n': 0, 'z_call': None, 'z_raise': None, 'in': False}
    near = fr.new_counts()
    for label in ['call'] * 3 + ['fold'] * 7:
        fr.record(near, label, 0.2, 0.1)
    assert not fr.gate(near)['in']                                        # z_call 0.79, z_raise -1.05
    c_, r_ = fr.pooled_shares(c)
    assert c_ == pytest.approx((6 + 4 * 0.2) / 14) and r_ == pytest.approx((0 + 4 * 0.1) / 14)


def _vs_open_nodes(chart):
    """{(Q, P): node} for the 2.5 bb vs-open nodes of the chart."""
    out = {}
    for key, node in chart['nodes'].items():
        m = re.match(r'^([A-Z]+):vs_([A-Z]+)_open_2\.5$', key)
        if m:
            out[(m.group(1), m.group(2))] = node
    return out


def _draw_class(rng):
    return rng.choices(range(169), weights=fr.CLASS_COMBOS)[0]


def test_gate_rarely_fires_on_chart_playing_opponents(chart50):
    nodes = list(_vs_open_nodes(chart50).values())
    assert len(nodes) == 15
    shares = [fr.node_shares(n) for n in nodes]
    rng = random.Random(20261216)
    fired = 0
    for _ in range(1000):
        c = fr.new_counts()
        for _ in range(30):
            k = rng.randrange(len(nodes))
            node = nodes[k]
            row = node['probs'][_draw_class(rng)]
            a = node['actions'][rng.choices(range(len(row)), weights=row)[0]]
            label = 'fold' if a == 'fold' else ('call' if a == 'call' else 'raise')
            fr.record(c, label, *shares[k])
        fired += fr.gate(c)['in']
    assert fired < 150, fired                                             # < 15% (pre-registered unit bar)


def _intermediate_at(q, p):
    """A 50 bb 6-max table of INTERMEDIATE bots where P opened to 2.5 bb, everyone between folded, Q to act."""
    t, ps = new_table(6, [50] * 6, [BotLevel.INTERMEDIATE] * 6)
    s = {n: seat(ps, n) for n in NAMES}
    i = PREFLOP_ORDER.index(p)
    for n in PREFLOP_ORDER[:i]:
        act(t, s[n], F)
    act(t, s[p], R, 50)
    for n in PREFLOP_ORDER[i + 1:PREFLOP_ORDER.index(q)]:
        act(t, s[n], F)
    return t, s[q], s


def _all_cards():
    return [r + su for r in '23456789TJQKA' for su in 'cdhs']


def test_gate_fires_on_intermediate_opponents(chart50):
    nodes = _vs_open_nodes(chart50)
    states = []
    for (q, p), node in nodes.items():
        t, bot, _ = _intermediate_at(q, p)
        states.append((bot, t._bot_game_state(bot), fr.node_shares(node)))
    rng = random.Random(1216)
    deck = _all_cards()
    saved = random.getstate()
    fired = 0
    try:
        for _ in range(1000):
            c = fr.new_counts()
            for _ in range(30):
                bot, gs, sh = states[rng.randrange(len(states))]
                bot.hole_cards = cards(''.join(rng.sample(deck, 2)))
                random.seed(rng.randrange(1 << 30))
                a, _amt = bot.decide_action(gs)
                label = {F: 'fold', C: 'call'}.get(a, 'raise')
                assert a in (F, C, R, PlayerAction.ALL_IN)
                fr.record(c, label, *sh)
            fired += fr.gate(c)['in']
    finally:
        random.setstate(saved)
    assert fired > 800, fired                                             # > 80% (pre-registered unit bar)


# ---------- the frequency band ----------

def test_band_weights_by_hand():
    order = fr.equity_order()
    top, second = order[0], order[1]
    assert expert_tables.CLASSES[top] == 'AA'
    w = fr.band_weights(0.0, 1.0, fl=0.02)
    assert all(x == pytest.approx(1.0) for x in w)
    w = fr.band_weights(0.0, 6 / 1326, fl=0.02)                           # the top 6 combos: AA alone
    assert w[top] == pytest.approx(1.0) and all(x == 0.02 for i, x in enumerate(w) if i != top)
    w = fr.band_weights(3 / 1326, 6 / 1326, fl=0.0)                       # the raising part takes half of AA
    assert w[top] == pytest.approx(0.5) and w[second] == pytest.approx(3 / fr.CLASS_COMBOS[second])
    w = fr.band_weights(0.5, 0.0, fl=0.02)
    assert all(x == 0.02 for x in w)
    total = sum(fr.CLASS_COMBOS[i] * x for i, x in enumerate(fr.band_weights(0.1, 0.3, fl=0.0)))
    assert total == pytest.approx(0.3 * 1326)                             # the band holds exactly c of the combos


def test_freq_weights_use_the_pooled_shares():
    c = fr.new_counts()
    for label in ['call'] * 12 + ['raise'] * 2 + ['fold'] * 6:
        fr.record(c, label, 0.25, 0.1)
    cc, rr = fr.pooled_shares(c)
    assert fr.freq_weights(c, fl=0.02) == fr.band_weights(rr, cc, fl=0.02)


# ---------- the oracle ----------

def _binom_accept(x, n, p, alpha=0.01):
    """x lies in the two-sided binomial (1 - alpha) acceptance region of Bin(n, p)."""
    if p <= 0:
        return x == 0
    if p >= 1:
        return x == n

    def pmf(k):
        return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                        + k * math.log(p) + (n - k) * math.log(1 - p))
    lower = sum(pmf(k) for k in range(0, x + 1))
    upper = sum(pmf(k) for k in range(x, n + 1))
    return lower >= alpha / 2 and upper >= alpha / 2


def test_oracle_matches_sampled_intermediate_decisions():
    t, bot, _ = _intermediate_at('SB', 'BTN')                                # a node with every branch of the rule
    gs = t._bot_game_state(bot)
    ctx = {'pot': gs['pot_size'], 'to_call': gs['to_call'], 'num_opponents': gs['num_opponents'],
           'position': gs['position'], 'chips': bot.chips}
    assert (ctx['num_opponents'], ctx['position']) == (2, 'early')
    probs = [fr.intermediate_call_prob(fr.class_cards(c), **ctx) for c in expert_tables.CLASSES]
    kinds = {round(p, 6) for p in probs}
    assert kinds == {0.0, 0.3, 0.6, 1.0}, kinds                          # fold, loose call, min-raise mix, call
    saved = random.getstate()
    bad = []
    try:
        random.seed(99)
        for i, name in enumerate(expert_tables.CLASSES):
            bot.hole_cards = fr.class_cards(name)
            calls = sum(bot.decide_action(gs)[0] == C for _ in range(2000))
            if not _binom_accept(calls, 2000, probs[i]):
                bad.append((name, calls, probs[i]))
    finally:
        random.setstate(saved)
    assert not bad, bad
    w = fr.oracle_weights(ctx, fl=0.02)
    assert w == [max(0.02, p) for p in probs]


def test_oracle_call_prob_branches():
    hole = fr.class_cards('AA')
    assert fr.intermediate_call_prob(hole, 70, 40, 1, 'early', 40) == 0.0      # calling would be all in
    assert fr.intermediate_call_prob(hole, 70, 40, 1, 'early', 960) == 0.0     # AA raises
    assert fr.intermediate_call_prob(fr.class_cards('72o'), 70, 40, 1, 'early', 960) == 0.3     # loose call
    assert fr.intermediate_call_prob(fr.class_cards('72o'), 230, 200, 1, 'early', 960) == 0.0   # fold


@pytest.mark.parametrize('opener,caller', [('CO', 'BTN'), ('CO', 'BB'), ('UTG', 'SB'), ('SB', 'BB'),
                                           ('HJ', 'CO')])
def test_public_state_at_the_call_is_rebuilt_from_the_log(opener, caller):
    t, bot, s = _intermediate_at(caller, opener)
    gs = t._bot_game_state(bot)
    seen = {'pot': gs['pot_size'], 'to_call': gs['to_call'], 'num_opponents': gs['num_opponents'],
            'position': gs['position'], 'chips': bot.chips}
    act(t, bot, C)
    for n in PREFLOP_ORDER[PREFLOP_ORDER.index(caller) + 1:]:
        act(t, s[n], F)
    hero = s[opener]
    ctx = fr.called_one_open(t.hand_actions, t.hand_players, hero.id, bot.id, t.big_blind, t.small_blind)
    assert ctx is not None
    assert {k: ctx[k] for k in seen} == seen
    assert ctx['open_to'] == 50
    # a line that is not "called one open": the opener is the opponent
    assert fr.called_one_open(t.hand_actions, t.hand_players, bot.id, hero.id, t.big_blind, t.small_blind) is None


# ---------- the river solve ----------

def _solve(t, bot, ranges, client=None):
    client = client or FakeClient()
    random.seed(3)
    d = river_solver.decide(bot, t._bot_game_state(bot), client=client, sixmax=True, ranges=ranges)
    return d, random.getstate(), client.calls[-1]['spot'] if client.calls else None


def _river_ip_hero(tables, line):
    """to_river6, then the BB (out of position) checks the river, so the CO (the opener, in position) decides."""
    t, s = to_river6(tables, line)
    act(t, s['BB'], PlayerAction.CHECK)
    return t, s


def _range_of(spot, oop):
    return parse_range(spot['range_oop' if oop else 'range_ip'])


def _gate_in_counts():
    c = fr.new_counts()
    for label in ['call'] * 20 + ['fold'] * 10:
        fr.record(c, label, 0.2, 0.1)
    assert fr.gate(c)['in']
    return c


def test_freq_replaces_only_the_callers_range_and_only_through_the_gate(tables6):
    # co_bb: CO (the hero) opens, the BB calls; OOP = the BB
    t, s = _river_ip_hero(tables6, 'co_bb')
    plain = _solve(t, s['CO'], 'chart')
    assert plain[0] is not None and plain[2] is not None
    t, s = _river_ip_hero(tables6, 'co_bb')
    gated_out = _solve(t, s['CO'], 'freq')                                # no counts: the chart is kept
    assert gated_out == plain
    assert s['CO'].expert_stats['river_range_line'] == 1 and s['CO'].expert_stats['river_range_replaced'] == 0

    t, s = _river_ip_hero(tables6, 'co_bb')
    counts = _gate_in_counts()
    s['CO']._pattern(s['BB'].id)[fr.COUNT_KEY] = counts
    d, state, spot = _solve(t, s['CO'], 'freq')
    assert (d, state) == plain[:2]                                        # same draws from the global random
    w = fr.freq_weights(counts)
    opp = _range_of(spot, oop=True)
    class_of = {combo: i for i, n in enumerate(expert_tables.CLASSES) for combo in river_solver.class_combos(n)}
    assert len(opp) > 1000
    for combo, x in opp.items():
        assert x == pytest.approx(round(w[class_of[combo]], 8))
    assert _range_of(spot, oop=False) == _range_of(plain[2], oop=False)  # the hero's own range: the chart
    st = s['CO'].expert_stats
    assert (st['river_range_line'], st['river_range_gate_in'], st['river_range_replaced']) == (1, 1, 1)


def test_freq_keeps_the_chart_off_the_line(tables6):
    # the BB is the hero; its opponent (the CO) opened: not the "called one open" line
    t, s = to_river6(tables6, 'co_bb')
    plain = _solve(t, s['BB'], 'chart')
    assert plain[0] is not None
    t, s = to_river6(tables6, 'co_bb')
    s['BB']._pattern(s['CO'].id)[fr.COUNT_KEY] = _gate_in_counts()
    assert _solve(t, s['BB'], 'freq') == plain
    st = s['BB'].expert_stats
    assert (st['river_range_line'], st['river_range_gate_in'], st['river_range_replaced']) == (0, 1, 0)
    t, s = _river_ip_hero(tables6, 'co_3bet')                             # a 3-bet pot: chart kept
    plain = _solve(t, s['CO'], 'chart')
    assert plain[0] is not None
    t, s = _river_ip_hero(tables6, 'co_3bet')
    s['CO']._pattern(s['BB'].id)[fr.COUNT_KEY] = _gate_in_counts()
    assert _solve(t, s['CO'], 'freq') == plain


def test_oracle_replaces_the_callers_range_with_the_call_probabilities(tables6):
    t, s = to_river6(tables6, 'co_btn')                                   # CO opens, BTN calls, blinds fold
    plain = _solve(t, s['CO'], 'chart')
    assert plain[0] is not None
    t, s = to_river6(tables6, 'co_btn')
    d, state, spot = _solve(t, s['CO'], 'oracle')
    assert (d, state) == plain[:2]
    ctx = fr.called_one_open(t.hand_actions, t.hand_players, s['CO'].id, s['BTN'].id, t.big_blind, t.small_blind)
    assert ctx['position'] == 'late' and ctx['num_opponents'] == 3 and ctx['to_call'] == 50
    w = fr.oracle_weights(ctx)
    ip = _range_of(spot, oop=False)                                       # the BTN is in position against the CO
    for name in ('AA', 'KQs', '72o', 'T9s'):
        combo = river_solver.class_combos(name)[0]
        if combo in ip:
            assert ip[combo] == pytest.approx(round(w[CI[name]], 8))
    assert s['CO'].expert_stats['river_range_replaced'] == 1


def test_observer_records_the_freq_and_oracle_fit(tables6):
    import range_fit as rf
    for ranges in ('freq', 'oracle'):
        t, s = to_river6(tables6, 'co_btn')
        if ranges == 'freq':
            s['CO']._pattern(s['BTN'].id)[fr.COUNT_KEY] = _gate_in_counts()
        obs = rf.Observer(s['CO'].id, 1)
        obs.begin(1, 0, 2)
        river_solver.observers.append(obs)
        try:
            _solve(t, s['CO'], ranges)
        finally:
            river_solver.observers.remove(obs)
        obs.end(0.0)
        (r,) = obs.records
        assert r['line'] == 1 and r[ranges]['miss'] == 0 and r[ranges]['floor_hit'] in (0, 1)
        assert r['chart'] is not None                                     # the chart fit of the same decision
        if ranges == 'freq':
            assert r['gate_in'] == 1 and r['gate_n'] == 30 and r['freq_built'] == r['freq']
        else:
            assert 'gate_in' not in r and 'freq_built' not in r


# ---------- the bench ----------

def test_bench_options_and_the_oracle_refusal():
    import bench_variant_levels as bench
    assert bench.make_bot('a', 'A', 'expert/sixmax=1/river=1/ranges=freq', 200).expert_river_ranges == 'freq'
    assert bench.make_bot('a', 'A', 'expert/sixmax=1/river=1/ranges=oracle', 200).expert_river_ranges == 'oracle'
    with pytest.raises(ValueError):
        bench.make_bot('a', 'A', 'expert/ranges=bogus', 200)
    bench.check_river_only('expert/sixmax=1/river=1/ranges=freq', CONTROL)
    bench.check_oracle_field(['expert/sixmax=1/river=1/ranges=oracle'], 'intermediate')
    with pytest.raises(ValueError):
        bench.check_oracle_field(['expert/sixmax=1/river=1/ranges=oracle'], CONTROL)
    with pytest.raises(ValueError):
        bench.run_chunk6('nlhe', ('expert/sixmax=1/river=1/ranges=oracle',), CONTROL, CONTROL, 2, 1, 0, 50)
    assert bench.counts_needed(['expert/sixmax=1/river=1', 'expert/sixmax=1/river=1/ranges=freq'])
    assert not bench.counts_needed(['expert/sixmax=1/river=1/ranges=oracle'])


def _fake_solver(monkeypatch):
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient())


def test_bench_counts_follow_the_warmup_and_pairing_holds(monkeypatch):
    import bench_variant_levels as bench
    _fake_solver(monkeypatch)
    trs = ('expert/sixmax=1/river=1', 'expert/sixmax=1/river=1/ranges=freq')
    out = bench.run_chunk6('nlhe', trs, CONTROL, CONTROL, 20, 5, 0, 50, warmup=60, verify_every=2, range_fit=True)
    assert sum(out['mismatches']) == 0 and sum(out['checked']) > 0       # counting changes no play
    assert out['observer_errors'] == 0
    freq_recs = [r for r in out['range_fit'] if r['world'] == 2]
    assert freq_recs and all('gate_in' in r and 'freq' in r for r in freq_recs)
    assert all(r['gate_n'] > 0 for r in freq_recs)                       # the counts came through the snapshot
    a = bench.warmup_counts('nlhe', CONTROL, CONTROL, 5, 0, 50, 60)
    b = bench.warmup_counts('nlhe', CONTROL, CONTROL, 5, 0, 50, 60)
    assert a == b and len(a['counts']) == 5 and all(c['n'] > 0 for c in a['counts'].values())
    assert out['warmup_counts'] == a['counts']                         # the sample check reads the same warm-up
    rs, _ = bench.summarize6('nlhe', trs, CONTROL, CONTROL, [out])
    assert rs[1]['range_fit_gate']['records'] == len(freq_recs)
    assert rs[1]['range_fit']['freq']['n'] == len(freq_recs)
    assert len(rs[1]['warmup_counts']) == 5 and rs[0]['warmup_counts'] == rs[1]['warmup_counts']
