"""Speed of the panel's exact showdown equity in headless Chromium (docs/EXPECTED_EQUITY.md).

Bars: result shown within 1.5 s on the flop, 0.2 s on the turn, 0.05 s on the river; no main-thread task over
100 ms while computing.

Setup: the repo is served by a local http server thread (127.0.0.1, free port), so hand_analysis.js starts itself
as a Web Worker exactly as table.html does (script tag + HandAnalysis.getWorker() at load); the harness page itself
is served by a Playwright route. Headless Chromium with --mute-audio.
Timing per spot: as the panel runs it, the current-board HandAnalysis.analyze() on the main thread, then
HandAnalysis.equityAsync() in the worker; from before analyze() to the result written into the DOM plus the next
animation frame. The first flop is timed cold (worker just started, its script still loading) and counts against the bar.
Spots: Hold'em, the largest enumeration (47 unseen cards), 10 flops / 10 turns / 10 rivers, plus 5 Short Deck flops.
Long tasks: PerformanceObserver('longtask') over the whole run. Positive control: the same flop computed
synchronously on the main thread must register a long task over 100 ms, or the observer is not measuring.
"""
import functools
import os
import random
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

import equity_ref
from hand_analysis_ref import to_js

playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BARS_MS = {'flop': 1500, 'turn': 200, 'river': 50}
LONG_TASK_MS = 100

HARNESS = '''<html><head><meta charset="utf-8"></head><body><div id="out"></div>
<script src="/static/js/hand_analysis.js"></script>
<script>HandAnalysis.getWorker();</script></body></html>'''


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope='module')
def base():
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_Quiet, directory=REPO))
    assert server.server_address[1] != 8888
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        yield f'http://127.0.0.1:{server.server_address[1]}'
    finally:
        server.shutdown()
        server.server_close()


def _spots():
    rng = random.Random(4242)
    out = []
    for street, n_board, n, variant in (('flop', 3, 10, 'nlhe'), ('flop', 3, 5, 'short_deck'),
                                        ('turn', 4, 10, 'nlhe'), ('river', 5, 10, 'nlhe')):
        for _ in range(n):
            cards = rng.sample(equity_ref.deck(variant), 2 + n_board)
            out.append({'street': street, 'variant': {'name': variant}, 'hole': to_js(cards[:2]),
                        'board': to_js(cards[2:])})
    return out


RUN_JS = '''async (spots) => {
    window.__long = [];
    const po = new PerformanceObserver(l => { for (const e of l.getEntries()) window.__long.push(e.duration); });
    po.observe({entryTypes: ['longtask']});
    const out = document.getElementById('out');
    const rows = [];
    for (const s of spots) {
        const t0 = performance.now();
        HandAnalysis.analyze(s.variant, s.hole, s.board);     // the panel's current-board analysis, main thread
        const r = await HandAnalysis.equityAsync(s.variant, s.hole, s.board);
        out.textContent = (r.equity * 100).toFixed(1) + '% ' + r.win + '/' + r.tie + '/' + r.lose;
        await new Promise(requestAnimationFrame);
        rows.push({street: s.street, variant: s.variant.name, ms: performance.now() - t0, total: r.total,
                   win: r.win, tie: r.tie, lose: r.lose});
    }
    await new Promise(r => setTimeout(r, 300));          // let the observer deliver
    po.disconnect();
    return {rows, longTasks: window.__long, worker: !!HandAnalysis.getWorker()};
}'''

CONTROL_JS = '''async (spots) => {
    window.__long = [];
    const po = new PerformanceObserver(l => { for (const e of l.getEntries()) window.__long.push(e.duration); });
    po.observe({entryTypes: ['longtask']});
    await new Promise(r => setTimeout(r, 50));
    const t0 = performance.now();
    for (const s of spots) HandAnalysis.equity(s.variant, s.hole, s.board);      // main thread, one task
    const ms = performance.now() - t0;
    await new Promise(r => setTimeout(r, 300));
    po.disconnect();
    return {ms, longTasks: window.__long};
}'''


def test_equity_speed_and_main_thread_free(base):
    spots = _spots()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=['--mute-audio'])
        try:
            page = browser.new_page()
            page.route('**/harness.html', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8',
                                                                      body=HARNESS))
            page.goto(base + '/harness.html')
            page.wait_for_function('typeof HandAnalysis !== "undefined"')
            res = page.evaluate(RUN_JS, spots)
            # same answers as the synchronous call (the worker really ran this code)
            sync = page.evaluate('''(s) => { const r = HandAnalysis.equity(s.variant, s.hole, s.board);
                                            return [r.win, r.tie, r.lose]; }''', spots[0])
            control = page.evaluate(CONTROL_JS, [s for s in spots if s['street'] == 'flop'][:3])
        finally:
            browser.close()
    rows = res['rows']
    worst = {}
    for r in rows:
        worst[r['street']] = max(worst.get(r['street'], 0), r['ms'])
    cold = rows[0]['ms']
    print('\nper-spot ms:', [(r['street'], r['variant'], round(r['ms'], 1)) for r in rows])
    print(f'worst ms per street: { {k: round(v, 1) for k, v in worst.items()} }; cold first flop {cold:.1f} ms')
    print(f"long tasks while computing: {[round(x, 1) for x in res['longTasks']]}")
    print(f"control (3 flops on the main thread): {control['ms']:.0f} ms, long tasks "
          f"{[round(x, 1) for x in control['longTasks']]}")
    assert res['worker'], 'the computation fell back to the main thread'
    assert sync == [rows[0]['win'], rows[0]['tie'], rows[0]['lose']]
    assert all(r['total'] > 0 for r in rows) and len(rows) == len(spots)
    # instrument check first: a known long main-thread task must be seen
    assert control['longTasks'] and max(control['longTasks']) > LONG_TASK_MS, control
    for street, bar in BARS_MS.items():
        assert worst[street] <= bar, f'{street}: {worst[street]:.1f} ms > {bar} ms'
    over = [x for x in res['longTasks'] if x > LONG_TASK_MS]
    assert not over, f'main-thread tasks over {LONG_TASK_MS} ms while computing: {over}'
