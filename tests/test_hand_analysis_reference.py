"""The hand-analysis panel's numbers (static/js/hand_analysis.js) against independent references, on fixed spots.

The JS is loaded into a blank headless-Chromium page (--mute-audio, no server) and run there, exactly as the
browser runs it. What the panel computes: on the current board, over EVERY opponent hole hand from the unseen cards,
how many my hand beats / ties ("win rate vs 1 opponent"), and the opponents' hand-class distribution.

Arms and tolerances:
  Short Deck, straight > trips mode (PokerKit's ShortDeckHoldemHand ranking): every opponent enumerated; per-hand
    verdicts, win/tie counts and class distribution must equal PokerKit EXACTLY (both sides enumerate the same
    finite set, so any difference is a bug, not noise).
  Short Deck, SixPlus (trips > straight, the default): per-hand verdicts must equal PokerKit on every opponent hand
    where neither side's PokerKit class is a straight or trips. That is exactly where the two orders can disagree:
    only those two classes swap, and a 7-card holding whose best PokerKit class is anything else has the same best
    class under SixPlus. The full counts must equal this repo's Python settlement evaluator (ShortDeckEvaluator)
    exactly.
  PLO: per-hand verdicts on 1000 seeded sampled opponents must equal PokerKit's OmahaHoldemHand exactly; the full
    enumeration (all C(n,4) opponents) must equal this repo's omaha.omaha_value_ints exactly; and the panel's win
    share must lie within 4 standard errors of PokerKit's sampled share, SE = sqrt(p(1-p)/n) (a binomial sample of
    n opponent hands; 4 SE = ~6e-5 false-alarm chance per spot). Full PokerKit enumeration would take ~4 min per
    spot (1.8 ms per Omaha hand, measured), hence the sample.
  NLHE: equal to PokerKit's StandardHighHand exactly, and equal to the panel's original inline evaluator (frozen in
    tests/reference/panel_eval_3b3cc50.js) on 30 seeded random spots.
Controls: five planted bugs, each a one-line edit of the JS source, must each turn the check red.
"""
import math
import os
import random
from collections import Counter

import pytest

from hand_analysis_ref import (PK_LABEL_TO_RANK, deck, engine_counts, from_js, opponents, pokerkit_hand,
                               pokerkit_verdict, sample_opponents, split, to_js)

playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
JS_PATH = os.path.join(REPO, 'static', 'js', 'hand_analysis.js')
OLD_PANEL = os.path.join(HERE, 'reference', 'panel_eval_3b3cc50.js')
PLO_SAMPLE = 1000

SPOTS = [
    # (variant, hole, board)
    ('short_deck', 'AsKs', 'QsJs6d'),          # draws, nothing made
    ('short_deck', '9h9d', '9s7c8d'),          # set on a straight board: trips vs straight decides
    ('short_deck', 'AhKh', 'QhTh7h6c'),        # made flush, straights out there
    ('short_deck', 'QcQd', 'Qs7s7d8s'),        # full house vs flushes: flush > full house decides
    ('short_deck', 'Ac9c', '6c7c8dTsJh'),      # A-6-7-8-9 wheel and higher straights
    ('short_deck', 'KsKh', 'Kd6h6s9c9d'),      # full house, quads possible
    ('short_deck', 'JhTh', 'AdKc8s'),          # high card
    ('plo', 'AsAhKdKc', 'AdQs2c'),
    ('plo', 'AsAhKdKc', 'AdQs2c3h4h'),
    ('plo', 'JhTh9s8s', '7h6h2s'),             # wrap + flush draw, nothing made
    ('plo', 'KhKd5c5s', 'Kc5h5dQs'),           # quads
    ('plo', 'AhQh4c4d', 'Kh9h2h7s3d'),         # nut flush with 2 hearts in hand
    ('plo', 'AhKsQsJc', 'Th9h8h2h5c'),         # one heart only: no flush in Omaha (a flush under hold'em rules)
    ('plo', 'AhKs7c7d', 'AsAd7h'),             # full house
    ('nlhe', 'AsKs', 'QsJs6d'),
    ('nlhe', 'QcQd', 'Qs7s7d8s'),
    ('nlhe', 'Ac9c', '6c7c8dTsJh'),
]

# Planted bugs: (name, exact text in hand_analysis.js, replacement)
MUTATIONS = [
    ('sd_flush_below_full_house', '7: 6, 6: 7', '6: 6, 7: 7'),
    ('sd_sixplus_ranks_straight_over_trips', 'SD_TRIPS_OVER_STRAIGHT = { 1: 1, 2: 2, 3: 3, 5: 4, 4: 5,',
     'SD_TRIPS_OVER_STRAIGHT = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5,'),
    ('sd_52_card_deck', 'minRank: 6', 'minRank: 2'),
    ('plo_holdem_rule_any_5_of_9', 'omaha: true', 'omaha: false'),
    ('ties_counted_as_wins', 'else if (myBest.key === opp.key) ties++;', 'else if (myBest.key === opp.key) wins++;'),
]


def _src():
    with open(JS_PATH, encoding='utf-8') as f:
        return f.read()


@pytest.fixture(scope='module')
def page():
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--mute-audio'])
        try:
            yield browser.new_page()
        finally:
            browser.close()


def load(page, src):
    page.set_content('<html><body></body></html>')
    page.add_script_tag(content=src)


@pytest.fixture(scope='module')
def refs():
    """Python reference numbers per spot, computed once (the JS side is rerun per control)."""
    out = {}
    for i, (variant, hole, board) in enumerate(SPOTS):
        h, b = split(hole), split(board)
        r = {}
        if variant == 'plo':
            opps = sample_opponents(variant, h, b, PLO_SAMPLE, seed=1000 + i)
            r['engine'] = engine_counts(variant, h, b)
        else:
            opps = opponents(variant, h, b)
            if variant == 'short_deck':
                r['engine_sixplus'] = engine_counts(variant, h, b, straight_beats_trips=False)
                r['engine_classic'] = engine_counts(variant, h, b, straight_beats_trips=True)
            else:
                r['engine'] = engine_counts(variant, h, b)
        mine = pokerkit_hand(variant, h, b)
        rows = [pokerkit_verdict(variant, h, o, b, mine) for o in opps]
        r['opps'] = [list(o) for o in opps]
        r['pk_verdicts'] = [v for v, _, _ in rows]
        r['pk_labels'] = [(la, lb) for _, la, lb in rows]
        r['pk_wins'] = sum(v == 1 for v in r['pk_verdicts'])
        r['pk_ties'] = sum(v == 0 for v in r['pk_verdicts'])
        r['pk_dist'] = Counter(PK_LABEL_TO_RANK[lb] for _, lb in r['pk_labels'])
        out[i] = r
    return out


def js_run(page, variant_dict, hole, board, opps):
    return page.evaluate(
        '''([v, h, b, opps]) => {
            const a = HandAnalysis.analyze(v, h, b);
            return {wins: a.wins, ties: a.ties, total: a.total, dist: a.dist,
                    verdicts: opps.map(o => HandAnalysis.compareHoles(v, h, o, b))};
        }''', [variant_dict, to_js(hole), to_js(board), [to_js(o) for o in opps]])


def check(page, src, refs):
    """Run every arm; return a list of failure strings (empty = green) and the number of rows compared."""
    load(page, src)
    failures = []
    compared = Counter()
    for i, (variant, hole, board) in enumerate(SPOTS):
        h, b = split(hole), split(board)
        r = refs[i]
        tag = f'{variant} {hole}|{board}'
        if variant == 'short_deck':
            # straight > trips: PokerKit's own order, compare everything exactly
            js = js_run(page, {'name': 'short_deck', 'straight_beats_trips': True}, h, b, r['opps'])
            if js['verdicts'] != r['pk_verdicts']:
                bad = sum(x != y for x, y in zip(js['verdicts'], r['pk_verdicts']))
                failures.append(f'{tag} classic: {bad}/{len(r["opps"])} verdicts differ from PokerKit')
            if (js['wins'], js['ties'], js['total']) != (r['pk_wins'], r['pk_ties'], len(r['opps'])):
                failures.append(f'{tag} classic: counts {js["wins"], js["ties"], js["total"]} vs PokerKit '
                                f'{r["pk_wins"], r["pk_ties"], len(r["opps"])}')
            if (js['wins'], js['ties'], js['total']) != r['engine_classic']:
                failures.append(f'{tag} classic: counts vs engine {r["engine_classic"]}')
            jd = Counter()
            for k, n in js['dist'].items():
                jd[min(int(k), 9)] += n
            if jd != r['pk_dist']:
                failures.append(f'{tag} classic: class distribution {dict(jd)} vs PokerKit {dict(r["pk_dist"])}')
            compared['sd_classic_rows'] += len(r['opps'])
            # SixPlus: PokerKit only where the order cannot matter; engine for the full counts
            js = js_run(page, {'name': 'short_deck'}, h, b, r['opps'])
            keep = [k for k, (la, lb) in enumerate(r['pk_labels'])
                    if la not in ('Straight', 'Three of a kind') and lb not in ('Straight', 'Three of a kind')]
            bad = sum(js['verdicts'][k] != r['pk_verdicts'][k] for k in keep)
            if bad:
                failures.append(f'{tag} sixplus: {bad}/{len(keep)} comparable verdicts differ from PokerKit')
            if (js['wins'], js['ties'], js['total']) != r['engine_sixplus']:
                failures.append(f'{tag} sixplus: counts {js["wins"], js["ties"], js["total"]} vs engine '
                                f'{r["engine_sixplus"]}')
            compared['sd_sixplus_pk_rows'] += len(keep)
            compared['sd_sixplus_pk_rows_excluded'] += len(r['opps']) - len(keep)
        elif variant == 'plo':
            js = js_run(page, {'name': 'plo'}, h, b, r['opps'])
            if js['verdicts'] != r['pk_verdicts']:
                bad = sum(x != y for x, y in zip(js['verdicts'], r['pk_verdicts']))
                failures.append(f'{tag}: {bad}/{len(r["opps"])} sampled verdicts differ from PokerKit')
            if (js['wins'], js['ties'], js['total']) != r['engine']:
                failures.append(f'{tag}: counts {js["wins"], js["ties"], js["total"]} vs engine {r["engine"]}')
            n = len(r['opps'])
            p_pk = r['pk_wins'] / n
            p_js = js['wins'] / max(1, js['total'])
            se = max(math.sqrt(p_pk * (1 - p_pk) / n), 0.5 / n)
            if abs(p_js - p_pk) > 4 * se:
                failures.append(f'{tag}: win share {p_js:.4f} vs PokerKit sample {p_pk:.4f} (4 SE = {4 * se:.4f})')
            compared['plo_pk_rows'] += n
        else:
            js = js_run(page, {'name': 'nlhe'}, h, b, r['opps'])
            if js['verdicts'] != r['pk_verdicts']:
                failures.append(f'{tag}: verdicts differ from PokerKit')
            if (js['wins'], js['ties'], js['total']) != (r['pk_wins'], r['pk_ties'], len(r['opps'])) \
                    or (js['wins'], js['ties'], js['total']) != r['engine']:
                failures.append(f'{tag}: counts {js["wins"], js["ties"], js["total"]} vs PokerKit/engine')
            compared['nlhe_rows'] += len(r['opps'])
    return failures, compared


def test_panel_matches_references(page, refs):
    failures, compared = check(page, _src(), refs)
    print('\nrows compared:', dict(compared))
    assert not failures, '\n'.join(failures)
    # the arms really compared something (an empty comparison passes every assertion)
    assert compared['sd_classic_rows'] > 2000 and compared['sd_sixplus_pk_rows'] > 1000
    assert compared['sd_sixplus_pk_rows_excluded'] > 0      # the SixPlus exclusion did fire on these spots
    assert compared['plo_pk_rows'] == PLO_SAMPLE * 7 and compared['nlhe_rows'] > 3000


@pytest.mark.parametrize('name,old,new', MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_planted_bug_turns_the_check_red(page, refs, name, old, new):
    src = _src()
    assert src.count(old) >= 1, f'mutation {name}: text not found, the control would be a no-op'
    failures, _ = check(page, src.replace(old, new), refs)
    print(f'\n{name}: {len(failures)} failures, first: {failures[:2]}')
    assert failures, f'planted bug {name} was NOT detected'


def test_nlhe_numbers_equal_the_original_inline_panel(page):
    """30 seeded random NLHE spots: the module's counts and distribution equal the frozen original panel code."""
    with open(OLD_PANEL, encoding='utf-8') as f:
        old = f.read()
    load(page, _src())
    page.add_script_tag(content='const I18N = {t: s => s};\n' + old + '''
        window.oldAnalyze = function (myCards, board) {
            const seen = new Set();
            board.forEach(c => seen.add(c.suit + '|' + c.value));
            myCards.forEach(c => seen.add(c.suit + '|' + c.value));
            const deck = [];
            ['♠', '♥', '♦', '♣'].forEach(s => { for (let v = 2; v <= 14; v++) if (!seen.has(s + '|' + v)) deck.push({suit: s, value: v}); });
            const dist = {}; let total = 0, wins = 0, ties = 0;
            const myBest = evaluateHand([...myCards, ...board]);
            for (let i = 0; i < deck.length; i++) for (let j = i + 1; j < deck.length; j++) {
                const opp = evaluateHand([deck[i], deck[j], ...board]);
                dist[opp.rank] = (dist[opp.rank] || 0) + 1; total++;
                const cmp = compareHands(myBest, opp); if (cmp > 0) wins++; else if (cmp === 0) ties++;
            }
            return {wins, ties, total, dist, boardBest: evaluateHand(board), myBest};
        };''')
    rng = random.Random(77)
    full = deck('nlhe')
    for k in range(30):
        cards = rng.sample(full, 2 + (3, 4, 5)[k % 3])
        h, b = cards[:2], cards[2:]
        new, old_r = page.evaluate('''([h, b]) => {
            const n = HandAnalysis.analyze({name: 'nlhe'}, h, b), o = oldAnalyze(h, b);
            return [{wins: n.wins, ties: n.ties, total: n.total, dist: n.dist, board: [n.boardBest.rank, n.boardBest.kickers],
                     mine: [n.myBest.rank, n.myBest.kickers]},
                    {wins: o.wins, ties: o.ties, total: o.total, dist: o.dist, board: [o.boardBest.rank, o.boardBest.kickers],
                     mine: [o.myBest.rank, o.myBest.kickers]}];
        }''', [to_js(h), to_js(b)])
        assert new == old_r, (h, b, new, old_r)
    assert from_js(to_js(['As'])) == ['As']
