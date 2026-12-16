"""The loss-source decomposition of the 6-seat bench (docs/bots_expert/EXPECTED_LOSS_SOURCE.md, tests/loss_source.py).

- labels on hand-made action logs: action kinds, preflop line, how the hand ended, position, the last decision;
- the river divergence label and its groups;
- the summary: per deal, every dimension's parts sum to the total exactly; the records' differences equal the
  bench's x; a broken split is caught (mutation check);
- the bench: --loss-source changes no play (same x, same counters, same pairing), every hand has a record whose
  decisions align with the log, the sums check is 0; --reference adds a world played on every hand, leaves the
  treatments unchanged, and a reference equal to the control gives 0.
"""
import os
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import loss_source as ls  # noqa: E402
from poker_engine import river_solver  # noqa: E402
from test_river_solver import FakeClient  # noqa: E402

BB = 20
CONTROL = 'expert/sixmax=1/river=0'


@pytest.fixture(autouse=True)
def _restore_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', time.sleep)       # run_chunk6 replaces it for the whole process
    monkeypatch.delenv('POKER_EXPERT_6MAX', raising=False)


def e(stage, player, action, to, all_in=False):
    return {'stage': stage, 'player': player, 'action': action, 'to': to, 'all_in': all_in}


def folds(players, stage='pre_flop'):
    return [e(stage, p, 'fold', 0) for p in players]


# Player order of the hand: p0 = button, p1 = SB, p2 = BB, p3 = UTG, p4 = HJ, p5 = CO. The hero is 'h'.

def test_kinds_track_the_streets_current_bet():
    log = [e('pre_flop', 'a', 'call', 20), e('pre_flop', 'b', 'raise', 60), e('pre_flop', 'c', 'all_in', 60),
           e('pre_flop', 'd', 'all_in', 300, True), e('flop', 'b', 'check', 0), e('flop', 'c', 'all_in', 40, True),
           e('flop', 'b', 'call', 40)]
    assert [k for _, _, k, _ in ls.kinds(log, BB)] == ['call', 'bet', 'call', 'bet', 'check', 'bet', 'call']


def test_preflop_lines():
    n = 6
    opened_called = [e('pre_flop', 'u', 'fold', 0), e('pre_flop', 'h', 'raise', 50)] + folds('xyz') + \
        [e('pre_flop', 'b', 'call', 50)]
    assert ls.preflop_line(ls.kinds(opened_called, BB), 'h', n) == 'open_called_hu'
    opened_won = [e('pre_flop', 'h', 'raise', 50)] + folds('abcde')
    assert ls.preflop_line(ls.kinds(opened_won, BB), 'h', n) == 'open_won'
    multi = [e('pre_flop', 'h', 'raise', 50), e('pre_flop', 'a', 'call', 50), e('pre_flop', 'b', 'call', 50)] + \
        folds('cde')
    assert ls.preflop_line(ls.kinds(multi, BB), 'h', n) == 'open_called_mw'
    called = [e('pre_flop', 'a', 'raise', 50)] + folds('bc') + [e('pre_flop', 'h', 'call', 50)] + folds('de')
    assert ls.preflop_line(ls.kinds(called, BB), 'h', n) == 'called_open_hu'
    called_mw = [e('pre_flop', 'a', 'raise', 50), e('pre_flop', 'b', 'call', 50), e('pre_flop', 'h', 'call', 50)] + \
        folds('cde')
    assert ls.preflop_line(ls.kinds(called_mw, BB), 'h', n) == 'called_open_mw'
    threebet = [e('pre_flop', 'h', 'raise', 50), e('pre_flop', 'a', 'raise', 150)] + folds('bcde') + \
        [e('pre_flop', 'h', 'fold', 0)]
    assert ls.preflop_line(ls.kinds(threebet, BB), 'h', n) == '3bet_pot'
    pf_fold = [e('pre_flop', 'a', 'raise', 50), e('pre_flop', 'h', 'fold', 0)]
    assert ls.preflop_line(ls.kinds(pf_fold, BB), 'h', n) == 'pf_fold'
    walk = folds('abcde')
    assert ls.preflop_line(ls.kinds(walk, BB), 'h', n) == 'walk'
    limp = [e('pre_flop', 'a', 'call', 20)] + folds('bcd') + [e('pre_flop', 'h', 'check', 20)]
    assert ls.preflop_line(ls.kinds(limp, BB), 'h', n) == 'limp_pot'


def test_hand_end_labels():
    n = 6
    pre = [e('pre_flop', 'h', 'raise', 50)] + folds('abcd') + [e('pre_flop', 'x', 'call', 50)]
    assert ls.hand_end(ls.kinds(pre + [e('flop', 'x', 'check', 0), e('flop', 'h', 'bet', 40),
                                       e('flop', 'x', 'fold', 0)], BB), 'h', n) == 'won_flop'
    assert ls.hand_end(ls.kinds(pre + [e('flop', 'x', 'bet', 40), e('flop', 'h', 'fold', 0)], BB), 'h', n) == \
        'fold_flop'
    river = pre + [e(s, p, 'check', 0) for s in ('flop', 'turn', 'river') for p in ('x', 'h')]
    assert ls.hand_end(ls.kinds(river, BB), 'h', n) == 'showdown'
    allin = pre[:-1] + [e('pre_flop', 'x', 'all_in', 1000, True), e('pre_flop', 'h', 'all_in', 1000, True)]
    assert ls.hand_end(ls.kinds(allin, BB), 'h', n) == 'allin_pre_flop'
    assert ls.hand_end(ls.kinds(folds('abcde'), BB), 'h', n) == 'won_pre_flop'


def test_classify_position_last_and_alignment():
    log = [e('pre_flop', 'h', 'raise', 50)] + folds('abcde')
    rec = ls.classify(log, 'h', 6, 0, 3, BB, [('pre_flop', 'preflop_table')], 30)
    assert rec['position'] == 'UTG' and rec['line'] == 'open_won' and rec['end'] == 'won_pre_flop'
    assert rec['last'] == 'pre_flop:preflop_table' and rec['aligned'] and rec['net'] == 30
    assert ls.classify(log, 'h', 6, 4, 3, BB, [], 30)['position'] == 'CO'
    assert ls.classify(log, 'h', 6, 2, 3, BB, [], 30)['position'] == 'SB'
    assert not ls.classify(log, 'h', 6, 0, 3, BB, [], 30)['aligned']          # a decision missing from the record
    assert ls.classify(folds('abcde'), 'h', 6, 0, 2, BB, [], 10)['last'] == 'none'
    back = ls.loads(ls.dumps(7, 3, 1, ls.classify(log, 'h', 6, 0, 3, BB, [('pre_flop', 'preflop_table')], 30)))
    assert back['deal'] == 7 and back['seat'] == 3 and back['world'] == 1 and back['dec'] == [('pre_flop',
                                                                                                'preflop_table')]


def test_source_of_reads_the_counter_that_moved():
    before = {'advanced': 3, 'river_solver': 1, 'preflop_table': 0, 'pushfold_sb': 0, 'pushfold_bb': 0}
    assert ls.source_of(before, dict(before, river_solver=2), 'expert') == 'river_solver'
    assert ls.source_of(before, dict(before, advanced=4), 'expert') == 'advanced'
    assert ls.source_of(before, dict(before, pushfold_bb=1), 'expert') == 'pushfold'
    assert ls.source_of(before, before, 'expert') == 'unattributed'
    assert ls.source_of(before, before, 'intermediate') == 'intermediate'


def test_divergence_labels_and_groups():
    assert ls.divergence([('check', 0)], [('bet', 200)]) == 'check>bet'
    assert ls.divergence([('bet', 200)], [('check', 0)]) == 'bet>check'
    assert ls.divergence([('bet', 200)], [('bet', 300)]) == 'sizing'
    assert ls.divergence([('check', 0), ('call', 200)], [('check', 0), ('fold', 0)]) == 'call>fold'
    assert ls.divergence([('check', 0)], [('check', 0)]) == 'same'
    assert ls.divergence([('check', 0)], [('check', 0), ('call', 100)]) == 'same'
    assert ls.group_of('check>bet') == 'more_aggressive' and ls.group_of('bet>call') == 'less_aggressive'
    assert ls.group_of('fold>call') == 'bluff_catch' and ls.group_of('call>bet') == 'other'


# ---------- the summary ----------

def rec(deal, seat, world, net, position='BTN', line='open_called_hu', end='showdown', last='river:advanced',
        river=(), dec=(('river', 'advanced'),)):
    return {'deal': deal, 'seat': seat, 'world': world, 'net': net, 'position': position, 'line': line, 'end': end,
            'last': last, 'river': list(river), 'dec': list(dec), 'aligned': True}


def synthetic():
    """3 deals, 2 hands each; world 1 (river-only treatment) replays only deal 0 seat 0 and deal 2 seat 4."""
    records = [rec(0, 0, 0, 100, river=[('check', 0)]), rec(0, 3, 0, -40, 'UTG', 'pf_fold', 'fold_pre_flop'),
               rec(1, 1, 0, 60, 'SB'), rec(1, 4, 0, -20, 'HJ', '3bet_pot', 'won_flop'),
               rec(2, 2, 0, -30, 'BB'), rec(2, 5, 0, 70, 'CO', river=[('bet', 100)]),
               rec(0, 0, 1, -60, river=[('bet', 120)], last='river:river_solver', dec=[('river', 'river_solver')]),
               rec(2, 5, 1, 30, 'CO', river=[('bet', 200)], last='river:river_solver',
                   dec=[('river', 'river_solver')])]
    worlds = [(0, 'C', 'control'), (1, 'T', 'treatment')]
    x = [[(-60 - 100) / BB, 0.0, (30 - 70) / BB]]
    return records, worlds, x


def test_summary_parts_sum_to_the_total_and_match_x():
    records, worlds, x = synthetic()
    s = ls.summarize(records, worlds, x, BB)
    assert s['checks']['sum_errors'] == 0 and s['checks']['x_errors'] == 0 and s['deals'] == 3
    a = s['absolute']['C']
    for dim in ls.DIMS:
        assert sum(v['bb_per_100'] for v in a[dim].values()) == pytest.approx(a['total']['bb_per_100'])
    assert a['total']['bb_per_100'] == pytest.approx(50 * (60 + 40 + 40) / 3 / BB)
    r = s['versus_control']['T']
    assert r['total']['bb_per_100'] == pytest.approx(50 * sum(x[0]) / 3)
    for dim in ls.DIMS + ('divergence', 'divergence_group'):
        assert sum(v['bb_per_100'] for v in r[dim].values()) == pytest.approx(r['total']['bb_per_100']), dim
    assert r['divergence']['check>bet']['bb_per_100'] == pytest.approx(50 * (-160 / BB) / 3)
    assert r['divergence']['sizing']['bb_per_100'] == pytest.approx(50 * (-40 / BB) / 3)
    assert r['k3']['non_river_chips'] == 0 and r['k3']['solver_share'] == pytest.approx(1.0)
    # an unplayed treatment hand is the control's record: same line, so the line split puts it nowhere
    assert r['line']['pf_fold']['bb_per_100'] == 0.0


def test_summary_catches_a_wrong_x_and_a_broken_split(monkeypatch):
    """Mutation check: both checks can fail."""
    records, worlds, x = synthetic()
    bad_x = [[x[0][0] + 1.0] + x[0][1:]]
    assert ls.summarize(records, worlds, bad_x, BB)['checks']['x_errors'] == 1
    real = ls._per_deal

    def drops_a_label(by_w, deals, label_of):              # a split that loses one label's money
        totals, parts = real(by_w, deals, label_of)
        parts.pop(sorted(parts)[0], None)
        return totals, parts
    monkeypatch.setattr(ls, '_per_deal', drops_a_label)
    assert ls.summarize(records, worlds, x, BB)['checks']['sum_errors'] > 0


def test_reference_world_is_control_minus_reference():
    records, _, _ = synthetic()
    records = [r for r in records if r['world'] == 0]
    records += [dict(r, world=1, net=r['net'] - 10, last='river:intermediate') for r in records]
    worlds = [(0, 'C', 'control'), (1, 'reference:R', 'reference')]
    s = ls.summarize(records, worlds, [], BB, x_reference=[20 / BB] * 3)
    r = s['versus_control']['reference:R']
    assert s['checks']['x_errors'] == 0 and r['kind'] == 'control_minus_reference'
    assert r['total']['bb_per_100'] == pytest.approx(50 * 20 / BB)
    assert 'divergence' not in r


# ---------- the bench ----------

def _fake_solver(monkeypatch):
    monkeypatch.setattr(river_solver, 'available', lambda: True)
    monkeypatch.setattr(river_solver, 'binary', lambda: 'fake')
    monkeypatch.setattr(river_solver, 'process', lambda exe, threads: FakeClient())


def test_bench_loss_source_changes_no_play_and_sums(monkeypatch):
    import bench_variant_levels as bench
    _fake_solver(monkeypatch)
    trs = ('expert/sixmax=1/river=1', 'expert/sixmax=1/river=scrambled')
    args = ('nlhe', trs, CONTROL, 'intermediate', 12, 9, 1, 50)
    plain = bench.run_chunk6(*args, warmup=8, verify_every=3)
    on = bench.run_chunk6(*args, warmup=8, verify_every=3, loss_source=True)
    for key in ('x', 'played', 'checked', 'mismatches', 'expert_stats', 'chip_errors', 'unfinished'):
        assert plain[key] == on[key], key
    assert plain['loss_records'] is None
    assert len(on['loss_records']) == sum(on['played'])
    recs = [ls.loads(r) for r in on['loss_records']]
    assert {r['deal'] for r in recs} == set(range(12, 24))                 # chunk 1: deal ids 12 .. 23
    worlds = [(0, CONTROL, 'control')] + [(k + 1, t, 'treatment') for k, t in enumerate(trs)]
    s = ls.summarize(recs, worlds, on['x'], bench.BB)
    assert s['checks']['sum_errors'] == 0 and s['checks']['x_errors'] == 0
    assert all(v == 0 for v in s['checks']['alignment_errors'].values())
    assert all(v == 0 for v in s['checks']['unattributed_decisions'].values())
    assert {r['position'] for r in recs if r['world'] == 0} == set(ls.POSITIONS)
    for spec in trs:
        assert s['versus_control'][spec]['k3']['non_river_chips'] == 0
    solver_decs = [src for r in recs if r['world'] > 0 for _, src in r['dec'] if src == 'river_solver']
    assert len(solver_decs) == on['expert_stats'][1]['river_solver'] + on['expert_stats'][2]['river_solver']


def test_bench_reference_world(monkeypatch):
    import bench_variant_levels as bench
    _fake_solver(monkeypatch)
    tr = ('expert/sixmax=1/river=1',)
    args = ('nlhe', tr, CONTROL, 'intermediate', 8, 4, 0, 50)
    plain = bench.run_chunk6(*args, warmup=6, verify_every=4)
    ref = bench.run_chunk6(*args, warmup=6, verify_every=4, loss_source=True, reference='intermediate')
    assert ref['x'] == plain['x'] and ref['mismatches'][:2] == plain['mismatches']
    assert ref['played'][2] == 16 and len(ref['x_reference']) == 8 and ref['mismatches'][2] == 0
    recs = [ls.loads(r) for r in ref['loss_records']]
    assert all(src == 'intermediate' for r in recs if r['world'] == 2 for _, src in r['dec'])
    worlds = [(0, CONTROL, 'control'), (1, tr[0], 'treatment'), (2, 'reference:intermediate', 'reference')]
    s = ls.summarize(recs, worlds, ref['x'], bench.BB, ref['x_reference'])
    assert s['checks']['sum_errors'] == 0 and s['checks']['x_errors'] == 0
    same = bench.run_chunk6(*args, warmup=6, verify_every=4, reference=CONTROL)
    assert same['x_reference'] == [0.0] * 8
    rs = bench.reference_summary('nlhe', CONTROL, 'intermediate', 'intermediate', [ref])
    assert rs['deals'] == 8 and rs['hands_played'] == 16
