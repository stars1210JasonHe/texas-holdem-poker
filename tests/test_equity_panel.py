"""Exact showdown equity and outs on the table panel (static/js/hand_analysis.js), per docs/EXPECTED_EQUITY.md.

The JS is loaded into a blank headless-Chromium page (--mute-audio), as tests/test_hand_analysis_reference.py does,
and called there synchronously. References:
  - tests/equity_ref.py: exact enumeration with the engine's evaluators (poker_engine.equity.eval7 /
    eval7_short_deck), written from the definition, opponent-first loops; run in 4 worker processes BEFORE the
    browser starts.
  - on the river (no cards to come) the counts must also equal tests/hand_analysis_ref.engine_counts, which uses
    the settlement evaluators (hand_evaluator.HandEvaluator / short_deck_evaluator): a second engine evaluator.
Bars:
  1. 300 seeded spots (flop / turn / river 100 each; Hold'em 200, Short Deck 100): win / tie / lose equal exactly,
     and on flop and turn the outs counts (behind, sum) equal exactly.
  2. Known answers: a river hand counted by hand, a 9-clean-out flush draw vs an overpair on the turn = 9/44, and
     the preflop table (169 entries, AA within 0.1 pp of 85.2%, every entry within 1 pp of preflop_equity).
  3. Controls: a hand-class order swapped in the JS (Hold'em trips/straight; Short Deck flush/full house) must turn
     the 300-spot comparison red.
"""
import json
import os
import time
from multiprocessing import Pool

import pytest

import equity_ref
from hand_analysis_ref import engine_counts, to_js

playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
JS_PATH = os.path.join(REPO, 'static', 'js', 'hand_analysis.js')
TABLE_PATH = os.path.join(REPO, 'static', 'js', 'preflop_equity_nlhe.js')
MATRIX_PATH = os.path.join(REPO, 'tools', 'data', 'hu_allin_equity_169.json')
WORKERS = 4

# one hand-class order swapped (exact text in hand_analysis.js, replacement)
BROKEN = [
    ('holdem_trips_over_straight', 'IDENTITY_ORDER = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5,',
     'IDENTITY_ORDER = { 1: 1, 2: 2, 3: 3, 4: 5, 5: 4,'),
    ('short_deck_full_house_over_flush', 'SD_TRIPS_OVER_STRAIGHT = { 1: 1, 2: 2, 3: 3, 5: 4, 4: 5, 7: 6, 6: 7,',
     'SD_TRIPS_OVER_STRAIGHT = { 1: 1, 2: 2, 3: 3, 5: 4, 4: 5, 6: 6, 7: 7,'),
]


def _src():
    with open(JS_PATH, encoding='utf-8') as f:
        return f.read()


@pytest.fixture(scope='module')
def spots():
    s = equity_ref.spots()
    assert len(s) == 300
    return s


@pytest.fixture(scope='module')
def refs(spots):
    t = time.time()
    with Pool(WORKERS) as pool:
        out = pool.map(equity_ref.reference, spots, chunksize=1)
    print(f'\nPython reference: {len(out)} spots in {time.time() - t:.0f} s ({WORKERS} processes)')
    return out


@pytest.fixture(scope='module')
def page(refs):          # depends on refs: the reference processes are done before the browser starts
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--mute-audio'])
        try:
            yield browser.new_page()
        finally:
            browser.close()


def load(page, src, table=False):
    page.set_content('<html><body></body></html>')
    if table:
        with open(TABLE_PATH, encoding='utf-8') as f:
            page.add_script_tag(content=f.read())
    page.add_script_tag(content=src)


def js_equity(page, items):
    """items: list of (variant dict, hole, board, opponents or None) with string cards."""
    return page.evaluate('''(items) => items.map(([v, h, b, o]) => {
        const r = HandAnalysis.equity(v, h, b, o);
        return r && {win: r.win, tie: r.tie, lose: r.lose, total: r.total, equity: r.equity,
                     outs: r.outs && [r.outs.behind, r.outs.sum, r.outs.cardsLeft, r.outs.prob]};
    })''', [[v, to_js(h), to_js(b), [to_js(x) for x in o] if o else None] for v, h, b, o in items])


def variant_of(spot):
    return {'name': spot['variant'], 'straight_beats_trips': spot['straight_beats_trips']}


def compare_300(page, src, spots, refs):
    """Run the JS on all 300 spots; return (failures, rows compared)."""
    load(page, src)
    failures = []
    rows = 0
    for street in ('flop', 'turn', 'river'):
        idx = [i for i, s in enumerate(spots) if s['street'] == street]
        try:
            got = js_equity(page, [(variant_of(spots[i]), spots[i]['hole'], spots[i]['board'], None) for i in idx])
        except Exception as e:                  # e.g. no HandAnalysis.equity at all
            failures.append(f'{street}: JS raised {str(e)[:200]}')
            continue
        for i, js in zip(idx, got):
            s, r = spots[i], refs[i]
            tag = f"#{i} {s['variant']}{' sbt' if s['straight_beats_trips'] else ''} {street} " \
                  f"{''.join(s['hole'])}|{''.join(s['board'])}"
            if js is None or (js['win'], js['tie'], js['lose']) != tuple(r['counts']):
                failures.append(f'{tag}: JS {js and (js["win"], js["tie"], js["lose"])} vs Python {r["counts"]}')
                continue
            rows += sum(r['counts'])
            if street != 'river' and tuple(js['outs'][:2]) != tuple(r['outs']):
                failures.append(f'{tag}: outs JS {js["outs"][:2]} vs Python {r["outs"]}')
    return failures, rows


def test_300_spots_equal_python_exact_enumeration(page, spots, refs):
    failures, rows = compare_300(page, _src(), spots, refs)
    print(f'\n300 spots: {len(failures)} mismatches; {rows} (opponent hand, board) rows compared')
    assert not failures, '\n'.join(failures[:20])
    # the plan really is what was pre-registered (an empty or lopsided sample passes every equality)
    from collections import Counter
    plan = Counter((s['street'], s['variant']) for s in spots)
    assert sum(n for (st, _), n in plan.items() if st == 'flop') == 100
    assert sum(n for (st, _), n in plan.items() if st == 'turn') == 100
    assert sum(n for (st, _), n in plan.items() if st == 'river') == 100
    assert sum(n for (_, v), n in plan.items() if v == 'nlhe') == 200
    assert sum(n for (_, v), n in plan.items() if v == 'short_deck') == 100
    assert sum(s['straight_beats_trips'] for s in spots) == 50
    assert rows > 50_000_000
    behind = [r['outs'][0] for r in refs if r['outs']]
    assert len(behind) == 200 and sum(b > 0 for b in behind) > 150     # outs were really exercised


def test_river_counts_equal_settlement_evaluator(spots, refs):
    """River: no cards to come, so the counts must also equal the settlement evaluators' current-board counts."""
    n = 0
    for s, r in zip(spots, refs):
        if s['street'] != 'river':
            continue
        w, t, total = engine_counts(s['variant'], s['hole'], s['board'], s['straight_beats_trips'])
        assert (w, t, total - w - t) == tuple(r['counts']), (s, r)
        n += 1
    assert n == 100


@pytest.mark.parametrize('name,old,new', BROKEN, ids=[b[0] for b in BROKEN])
def test_broken_evaluator_fails_the_300_spot_comparison(page, spots, refs, name, old, new):
    src = _src()
    assert src.count(old) == 1, f'{name}: text not found, the control would be a no-op'
    failures, _ = compare_300(page, src.replace(old, new), spots, refs)
    print(f'\n{name}: {len(failures)} of 300 spots differ; first: {failures[:2]}')
    assert failures, f'broken evaluator {name} was NOT detected'


def test_known_river_hand_counted_by_hand(page):
    """Td2h on 5c 6d 7h 8s 9c (Hold'em river).

    The board is a 9-high straight with no pair and two clubs, so nobody can have a flush, full house or quads:
    every hand is a straight. I hold Td: a T-high straight. 45 unseen cards: 3 tens, 4 jacks, 38 others.
      lose: opponent holds T and J (7-J straight)                  3 * 4                     = 12
      tie:  opponent holds a T but not TJ (T-high straight)        C(3,2) + 3 * 38           = 117
      win:  opponent holds no T (9-high straight at best)          C(42,2)                   = 861
      total C(45,2) = 990."""
    js = js_equity_one(page, {'name': 'nlhe'}, ['Td', '2h'], ['5c', '6d', '7h', '8s', '9c'])
    assert (js['win'], js['tie'], js['lose'], js['total']) == (861, 117, 12, 990)
    assert js['outs'] is None
    assert equity_ref.exact_counts('nlhe', ['Td', '2h'], ['5c', '6d', '7h', '8s', '9c']) == (861, 117, 12)


def js_equity_one(page, v, h, b, o=None):
    load(page, _src())
    return js_equity(page, [(v, h, b, o)])[0]


def test_known_turn_flush_draw_nine_clean_outs_vs_overpair(page):
    """5h4h vs QsQd on Th 8h 2c Jd (Hold'em turn, heads-up vs the known hand): 9/44 to win.

    QQ is an overpair (J is the top board card). I have no pair and nothing but a heart draw:
      - hearts left: 13 - Th, 8h, 5h, 4h = 9, and each one gives me a flush. A heart cannot give QQ anything above
        a flush (no hearts in his hand; a full house or quads needs a paired board AND a queen, and one river card
        cannot be both; a heart pairing the board, 2h or Jh, leaves him two pair). The Qh makes his trips, below
        my flush.
      - no other river helps me: 5-4 with 2 needs two more cards for a straight (A-5 or 2-6), a 5 or a 4 gives me
        one pair under his queens, and a board pair gives him two pair.
    So 9 wins, 0 ties, 35 losses of 44 rivers (52 - 8 known), and 9 outs, next card 9/44. The Python engine
    below confirms the 9 winning rivers are exactly the 9 hearts."""
    v, h, b, o = {'name': 'nlhe'}, ['5h', '4h'], ['Th', '8h', '2c', 'Jd'], [['Qs', 'Qd']]
    js = js_equity_one(page, v, h, b, o)
    assert (js['win'], js['tie'], js['lose'], js['total']) == (9, 0, 35, 44)
    assert abs(js['equity'] - 9 / 44) < 1e-12
    behind, total, cards_left, prob = js['outs']
    assert (behind, total, cards_left) == (1, 9, 44) and abs(prob - 9 / 44) < 1e-12
    # independent: which rivers win, by the engine
    from poker_engine.equity import eval7
    to = equity_ref.to_int
    seen = set(h) | set(b) | {'Qs', 'Qd'}
    rivers = [c for c in equity_ref.deck('nlhe') if c not in seen]
    assert len(rivers) == 44
    winners = sorted(c for c in rivers
                     if eval7([to(x) for x in h + b + [c]]) > eval7([to(x) for x in ['Qs', 'Qd'] + b + [c]]))
    ties = [c for c in rivers if eval7([to(x) for x in h + b + [c]]) == eval7([to(x) for x in ['Qs', 'Qd'] + b + [c]])]
    assert winners == sorted(c for c in rivers if c[1] == 'h') and len(winners) == 9 and not ties


# ---------- preflop table ----------

def preflop_table():
    with open(TABLE_PATH, encoding='utf-8') as f:
        text = f.read()
    start = text.index('= ') + 2
    return json.loads(text[start:text.rindex(';')])


def _eq(row):
    win, tie, total = row
    return (win + tie / 2) / total


def test_preflop_table_has_169_entries_and_aa_is_85_2():
    t = preflop_table()
    classes = t['classes']
    with open(MATRIX_PATH, encoding='utf-8') as f:
        names = json.load(f)['classes']
    assert len(classes) == 169 and sorted(classes) == sorted(names)
    aa = _eq(classes['AA']) * 100
    print(f'\nAA vs a random hand: {aa:.4f}%')
    assert abs(aa - 85.2) <= 0.1


@pytest.mark.xfail(strict=True, reason=(
    'Pre-registered bar FAILED (20 of 169 entries over 1 pp; see docs/RESULTS_EQUITY.md). The reference is a '
    '6000-sample Monte Carlo with ~0.65 pp standard error, so a 1 pp tolerance is about 1.5 sigma and ~20 misses '
    'are expected from its noise alone. Kept as a recorded failure, not loosened; strict, so a pass is noticed.'))
def test_preflop_table_within_1pp_of_preflop_equity():
    """Pre-registered: each entry within 1 percentage point of poker_engine.equity.preflop_equity (Monte Carlo)."""
    from poker_engine.card import Card, Rank, Suit
    from poker_engine.equity import preflop_equity
    rank = {r.numeric_value: r for r in Rank}
    t = preflop_table()['classes']
    off = []
    for name, row in t.items():
        a, b = equity_ref.VALUE_OF[name[0]], equity_ref.VALUE_OF[name[1]]
        second = Suit.SPADES if name.endswith('s') else Suit.HEARTS
        mc = preflop_equity([Card(Suit.SPADES, rank[a]), Card(second, rank[b])], 1)
        dev = abs(_eq(row) - mc) * 100
        if dev > 1.0:
            off.append((round(dev, 3), name, round(_eq(row) * 100, 3), round(mc * 100, 3)))
    off.sort(reverse=True)
    print(f'\nentries more than 1 pp from preflop_equity: {len(off)} of {len(t)}: {off}')
    assert not off, f'{len(off)} of {len(t)} entries are more than 1 pp from preflop_equity: {off}'


def test_preflop_table_equals_the_exact_169x169_matrix():
    """Second exact computation (tools/pushfold.py's numpy evaluator, committed earlier): for every class,
    2 * win + tie equals the matrix row's num2 sum, and total equals its pair count x boards per pair."""
    t = preflop_table()['classes']
    with open(MATRIX_PATH, encoding='utf-8') as f:
        m = json.load(f)
    for i, name in enumerate(m['classes']):
        win, tie, total = t[name]
        assert 2 * win + tie == sum(m['num2'][i]), name
        assert total == sum(m['pairs'][i]) * m['boards_per_pair'], name
    # positive control: one unit off in one class would be seen
    win, tie, total = t['AA']
    assert 2 * (win + 1) + tie != sum(m['num2'][0])


def test_preflop_lookup_in_the_panel_code(page):
    load(page, _src(), table=True)
    got = page.evaluate('''(hs) => hs.map(h => HandAnalysis.preflopEquity({name: 'nlhe'}, h))''',
                        [to_js(['Ah', 'Ad']), to_js(['Ks', 'Qs']), to_js(['7c', '2d']), to_js(['2c', '7d'])])
    t = preflop_table()['classes']
    assert [g['cls'] for g in got] == ['AA', 'KQs', '72o', '72o']
    for g in got:
        assert abs(g['equity'] - _eq(t[g['cls']])) < 1e-12
    assert page.evaluate('''() => HandAnalysis.preflopEquity({name: 'short_deck'}, [{value: 14, suit: '♠'},
                                                                                   {value: 13, suit: '♠'}])''') is None


def test_omaha_returns_no_equity(page):
    load(page, _src())
    assert page.evaluate('''() => HandAnalysis.equity({name: 'plo'},
        [{value: 14, suit: '♠'}, {value: 14, suit: '♥'}, {value: 13, suit: '♦'}, {value: 13, suit: '♣'}],
        [{value: 2, suit: '♠'}, {value: 7, suit: '♥'}, {value: 9, suit: '♦'}])''') is None
