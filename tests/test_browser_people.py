"""Several people at one table, each in their own phone browser. Every other browser test plays one person against bots, so nobody noticed
that the page of those already seated never showed a second person sitting down (found 2026-12-22 on a public server, there since the
first version)."""
import os, re, subprocess, sys, tempfile, time, uuid

import pytest

from test_browser_layout import BASE, PORT, REPO, _port_open, browser, server, pytestmark   # noqa: F401 (fixtures; pytestmark = SKIP_BROWSER)

SHOWN = "s => { const e = document.querySelector(s); if (!e) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }"
SEES = "() => [...document.querySelectorAll('[data-seat] .nm > span:first-child')].map(e => e.textContent.trim()).sort()"
MONEY = "() => currentTableState.players.reduce((s, p) => s + p.chips, 0) + currentTableState.pot"
SEAT_WINDOW = """() => {
  const b = [...document.querySelectorAll('#seatPicker .seat-btn')], bad = [];
  b.forEach((e, i) => { const r = e.getBoundingClientRect(), t = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    if (r.height < 44 || r.width < 44) bad.push(i + ' small'); if (r.left < 0 || r.right > innerWidth || r.top < 0 || r.bottom > innerHeight) bad.push(i + ' off screen');
    if (!e.contains(t) && !e.disabled) bad.push(i + ' covered'); });
  return {n: b.length, taken: b.filter(e => e.disabled).map(e => e.querySelector('small').textContent), bad};
}"""
DONE = "div.fixed button:has-text('确定')"


def person(browser, name, errors):
    ctx = browser.new_context(viewport={'width': 393, 'height': 671}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append(f'{name}: {e}'))
    page.on('dialog', lambda d: d.accept())
    page.goto(BASE + '/')
    full = name + uuid.uuid4().hex[:4]
    page.fill('#nickname', full)
    page.locator('#joinBtn').tap()
    page.wait_for_url('**/lobby', timeout=20000)
    page.wait_for_function('() => typeof socket !== "undefined" && socket && socket.connected')
    return page, full


def ready(page, n):
    page.wait_for_function(f'() => typeof currentTableState !== "undefined" && currentTableState && currentTableState.players.length === {n}'
                           f' && document.querySelectorAll("[data-seat]").length === {n}', timeout=15000)


def act_once(pages):
    """The person whose buttons are up checks or calls. -> that page, or None when nobody's are."""
    for p in pages:
        if p.evaluate(SHOWN, '#foldBtn'):
            p.locator('#checkBtn' if p.evaluate(SHOWN, '#checkBtn') else '#callBtn' if p.evaluate(SHOWN, '#callBtn') else '#allinBtn').tap(timeout=5000)
            p.wait_for_timeout(300)
            return p
    pages[0].wait_for_timeout(200)
    return None


def first_act(pages):
    end = time.time() + 6                            # the buttons follow the deal after half a second
    while time.time() < end:
        if act_once(pages):
            return
    raise AssertionError('nobody got buttons within 6 s of the deal')


def finish_hand(pages):
    end = time.time() + 60
    while time.time() < end:
        if all(p.locator(DONE).count() for p in pages):
            for p in pages:
                p.locator(DONE).first.tap()
            return
        act_once(pages)
    raise AssertionError('hand not finished in 60 s: ' + repr([p.evaluate('() => [stageOf(), toActOf(), document.querySelector("#handNumber").textContent, currentPlayer.nickname, [...document.querySelectorAll("div.fixed button")].map(b => b.textContent.trim().slice(0, 12))]') for p in pages]))


def test_three_people(server, browser):
    errors = []
    (ann, a), (bob, b), (cat, c) = (person(browser, n, errors) for n in ('Ann', 'Bob', 'Cat'))
    people = [ann, bob, cat]
    try:
        ann.locator('#createTableBtn').tap()
        ann.fill('#tableTitle', 'people')
        ann.select_option('#maxPlayers', '6')
        ann.locator('#createTableForm button[type=submit]').tap()
        ann.wait_for_url('**/table/**', timeout=20000)
        ready(ann, 1)
        # Bob comes the way a guest does: the room list, then the seat window
        tid = ann.url.rsplit('/', 1)[-1]
        bob.reload()
        bob.locator(f'button[onclick*="{tid}"]').first.tap(timeout=20000)
        bob.wait_for_selector('#seatPicker .seat-btn', timeout=10000)
        seats = bob.evaluate(SEAT_WINDOW)
        assert seats == {'n': 6, 'taken': [a], 'bad': []}, seats
        if os.environ.get('POKER_LAYOUT_SHOTS'):
            bob.screenshot(path=os.path.join(os.environ['POKER_LAYOUT_SHOTS'], 'seat_window.png'))
        bob.locator('#seatPicker .seat-btn:not([disabled])').nth(1).tap()
        bob.wait_for_url('**/table/**', timeout=15000)
        ready(bob, 2)
        ready(ann, 2)                                   # those already seated see the newcomer
        cat.goto(ann.url)
        for p in people:
            ready(p, 3)
        assert ann.evaluate(SHOWN, '#startHandBtn'), 'the host has no start button'
        assert all(p.evaluate(SEES) == sorted([a, b, c]) for p in people), [p.evaluate(SEES) for p in people]

        ann.locator('#startHandBtn').tap()
        for p in people:
            p.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=15000)
        faces = [p.inner_text('#myCards') for p in people]
        assert len({f for f in faces}) == 3, faces       # each sees their own two cards
        total = ann.evaluate(MONEY)
        assert total == 3000
        first_act(people)

        before = bob.inner_text('#myCards')              # a reload in the middle of a hand: same seat, same cards
        bob.reload()
        bob.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=20000)
        ready(bob, 3)
        assert re.sub(r'\s', '', bob.inner_text('#myCards')) == re.sub(r'\s', '', before)
        finish_hand(people)

        for p in people:
            p.locator('#voteNextRoundBtn').tap(timeout=10000)
        for p in people:
            p.wait_for_function('() => document.querySelector("#handNumber").textContent === "2" && document.querySelectorAll("#myCards > *").length === 2',
                                timeout=20000)
        assert ann.evaluate(MONEY) == total

        ann.evaluate('() => { window.__kept = true; }')
        cat.locator('#leaveTableBtn').tap()              # one gets up in the middle of the hand; the others play on without a reload
        cat.wait_for_url('**/lobby', timeout=15000)
        left = [ann, bob]
        for p in left:
            ready(p, 2)
            assert p.evaluate(SEES) == sorted([a, b])
        assert 'undefined' not in ann.inner_text('body')
        finish_hand(left)
        assert ann.evaluate('() => window.__kept === true'), 'the page was reloaded'
        for p in left:
            p.locator('#voteNextRoundBtn').tap(timeout=10000)
        for p in left:
            p.wait_for_function('() => document.querySelector("#handNumber").textContent === "3"', timeout=20000)
        finish_hand(left)
        assert not errors, errors
    finally:
        for p in people:
            p.context.close()


def two_seated(browser, errors):
    (ann, a), (bob, b) = (person(browser, n, errors) for n in ('Ann', 'Bob'))
    ann.locator('#createTableBtn').tap()
    ann.fill('#tableTitle', 'two')
    ann.select_option('#maxPlayers', '2')
    ann.locator('#createTableForm button[type=submit]').tap()
    ann.wait_for_url('**/table/**', timeout=20000)
    ready(ann, 1)
    bob.goto(ann.url)
    ready(bob, 2)
    ready(ann, 2)
    ann.locator('#startHandBtn').tap()
    for p in (ann, bob):
        p.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=15000)
    return ann, bob


def test_connection_lost_in_mid_hand(server, browser):
    """A phone that loses its connection comes back to the same table by itself. The page used to register again and never rejoin: it
    looked connected and got nothing of the table any more."""
    errors = []
    ann, bob = two_seated(browser, errors)
    try:
        first_act([ann, bob])
        before = bob.inner_text('#myCards')
        old = bob.evaluate('() => socket.id')
        bob.evaluate('() => { window.__kept = true;  socket.io.engine.close(); }')
        bob.wait_for_function('old => socket.connected && socket.id !== old', arg=old, timeout=20000)
        bob.wait_for_timeout(1500)
        assert bob.inner_text('#myCards') == before
        assert ann.evaluate('() => toActOf()') and ann.evaluate('() => toActOf()') == bob.evaluate('() => toActOf()')
        finish_hand([ann, bob])
        for p in (ann, bob):
            p.locator('#voteNextRoundBtn').tap(timeout=10000)
        for p in (ann, bob):
            p.wait_for_function('() => document.querySelector("#handNumber").textContent === "2" && document.querySelectorAll("#myCards > *").length === 2',
                                timeout=20000)
        assert bob.evaluate('() => window.__kept === true'), 'the page was reloaded'

        # gone for longer: the others see it, the hand waits, nobody has won by default ...
        bob.evaluate('() => { socket.disconnect(); }')
        ann.wait_for_function("() => document.querySelector('#seats, body').innerText.includes('断线')", timeout=10000)
        ann.wait_for_timeout(3000)
        assert ann.evaluate('() => [stageOf(), currentTableState.players.length, !!toActOf()]') == ['pre_flop', 2, True]
        bob.evaluate('() => { socket.connect(); }')
        ann.wait_for_function('() => awayIds.size === 0', timeout=10000)
        first_act([ann, bob])
        # ... and gone for good: after the grace period (30 s) the hand goes to the one who stayed
        bob.evaluate('() => { socket.disconnect(); }')
        ready_after = time.time() + 45
        while time.time() < ready_after and not ann.locator(DONE).count():
            act_once([ann])
        assert ann.locator(DONE).count(), ann.evaluate('() => [stageOf(), toActOf(), currentTableState.players.length]')
        assert ann.evaluate('() => currentTableState.players.length') == 1
        assert not errors, errors
    finally:
        ann.context.close()
        bob.context.close()


def test_server_restart_in_mid_hand(browser):
    """The hand that was cut off is void (README); both people come back to the table without touching anything and can play on."""
    if _port_open(PORT):
        pytest.skip('needs the port of the shared server: run after it stopped')
    cwd, errors, procs = tempfile.mkdtemp(prefix='poker-restart-'), [], []
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    log = open(os.path.join(cwd, 'server.log'), 'w', encoding='utf-8')

    def start():
        procs.append(subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT))
        end = time.time() + 60
        while not _port_open(PORT):
            assert procs[-1].poll() is None and time.time() < end, f'server did not start, see {log.name}'
            time.sleep(0.3)

    def stop():
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(procs[-1].pid)], capture_output=True)
        procs[-1].kill()
        procs[-1].wait(timeout=20)

    start()
    people = []
    try:
        people = ann, bob = two_seated(browser, errors)
        first_act(people)
        stop()
        ann.wait_for_timeout(12000)                      # longer than the three attempts after which the page used to give up
        start()
        for p in people:
            p.wait_for_function('() => socket.connected && stageOf() === "waiting"', timeout=30000)
            ready(p, 2)                                  # whoever came back first sees the other return
            assert p.evaluate('() => document.querySelectorAll("#myCards > *").length') == 0, 'cards of a void hand'
            assert not p.evaluate(SHOWN, '#foldBtn')
            assert p.evaluate(MONEY) == 2000
        ann.locator('#startHandBtn').tap()
        for p in people:
            p.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=15000)
        finish_hand(people)
        assert not errors, errors
    finally:
        for p in people:
            p.context.close()
        stop()
        log.close()
