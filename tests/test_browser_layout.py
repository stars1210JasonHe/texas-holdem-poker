"""Layout acceptance for the front end, desktop 1440x900 and phone 390x844 (headless Chromium, audio muted).

Written BEFORE the redesign (owner's choice 2026-12-20: oval table + fix what is broken, dark modern style, desktop and phone,
music panel collapsed to an icon). Run on 1df4605 (main before the redesign) it must FAIL on L1, L3, L4 and L6; see
docs/frontend/EXPECTED_LAYOUT.md for the readings taken there.

  L1  no control is covered: for every visible button / input / select / link, scrolled to the centre of the view,
      document.elementFromPoint(centre) is the control itself or inside it. With the create-room dialog open only
      the controls inside #createTableForm are checked.
  L2  no sideways scrolling: documentElement.scrollWidth <= innerWidth + 1.
  L3  at my turn, with the page at the top, my two cards, the board, the pot and the visible action buttons are all
      inside the viewport (nothing to scroll for).
  L4  six seats sit around the board: the seat boxes do not overlap each other or the board, and the board's centre
      lies inside the box spanned by the seat centres, with seats both above and below the board's centre.
      Seats = [data-seat] elements, or the children of #playersArea when the page has none.
  L6  the music player, collapsed (as on load), covers at most 60 x 60 px.
  L7  no uncaught page error.

Skip with SKIP_BROWSER=1. Needs the CDN scripts in templates/base.html.
"""
import os, socket, subprocess, sys, tempfile, time, uuid

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('SKIP_BROWSER') == '1', reason='SKIP_BROWSER=1')

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = {'desktop': (1440, 900), 'phone': (390, 844)}
SHOT_DIR = os.environ.get('POKER_LAYOUT_SHOTS')   # optional: save one full-page screenshot per page and size


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT = int(os.environ['POKER_SMOKE_PORT']) if os.environ.get('POKER_SMOKE_PORT') else _free_port()
BASE = f'http://127.0.0.1:{PORT}'


def _port_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(('127.0.0.1', port)) == 0


@pytest.fixture(scope='module')
def server():
    assert not _port_open(PORT), f'port {PORT} already in use: refusing to test against a server we did not start'
    cwd = tempfile.mkdtemp(prefix='poker-layout-')
    log = open(os.path.join(cwd, 'server.log'), 'w', encoding='utf-8')
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    proc = subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=cwd, env=env,
                            stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 60
        while not _port_open(PORT):
            assert proc.poll() is None, f'server exited rc={proc.returncode}; see {log.name}'
            assert time.time() < deadline, 'server did not open its port within 60 s'
            time.sleep(0.3)
        yield proc
    finally:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], capture_output=True)
        proc.kill()
        proc.wait(timeout=20)
        log.close()
        deadline = time.time() + 15
        while _port_open(PORT) and time.time() < deadline:
            time.sleep(0.3)
        assert not _port_open(PORT), 'server still listening 15 s after kill'


@pytest.fixture(scope='module')
def browser():
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    b = pw.chromium.launch(headless=True, args=['--mute-audio'],
                           executable_path=os.environ.get('POKER_CHROMIUM') or None)
    try:
        yield b
    finally:
        b.close()
        pw.stop()


COVERED_JS = r"""(scope) => {
  const sel = 'button, input:not([type=hidden]), select, textarea, a[href]';
  const root = scope ? document.querySelector(scope) : document;
  const out = [];
  for (const el of root.querySelectorAll(sel)) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || el.disabled) continue;
    const r0 = el.getBoundingClientRect();
    if (r0.width < 2 || r0.height < 2) continue;
    if (el.closest('[aria-hidden=true]')) continue;
    el.scrollIntoView({block: 'center', inline: 'center'});
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;   // cannot be brought into view: L2/L3 territory
    const hit = document.elementFromPoint(x, y);
    if (!hit || !(hit === el || el.contains(hit))) {
      const name = el.id ? '#' + el.id : el.tagName.toLowerCase() + '.' + (el.className || '').toString().split(' ')[0];
      const by = hit ? (hit.id ? '#' + hit.id : hit.tagName.toLowerCase() + '.' + (hit.className || '').toString().split(' ')[0]) : 'nothing';
      out.push(name + ' covered by ' + by);
    }
  }
  window.scrollTo(0, 0);
  return out;
}"""

OVERFLOW_JS = '() => document.documentElement.scrollWidth - innerWidth'

MUSIC_JS = r"""() => {
  let area = 0;
  for (const el of document.querySelectorAll('#music-control-panel, #music-show-button, .music-notification, .music-notification-message, .music-settings-modal')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) continue;
    const r = el.getBoundingClientRect();
    area = Math.max(area, r.width * r.height);
  }
  return area;
}"""

IN_VIEW_JS = r"""() => {
  window.scrollTo(0, 0);
  const need = ['#myCards', '#communityCards', '#potAmount'];
  for (const id of ['#foldBtn', '#checkBtn', '#callBtn', '#raiseBtn', '#betBtn', '#allinBtn']) {
    const el = document.querySelector(id);
    if (el && getComputedStyle(el).display !== 'none' && el.getBoundingClientRect().width > 0) need.push(id);
  }
  const out = [];
  for (const id of need) {
    const el = document.querySelector(id);
    if (!el) { out.push(id + ' missing'); continue; }
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.left < 0 || r.bottom > innerHeight + 0.5 || r.right > innerWidth + 0.5)
      out.push(`${id} outside view (top ${Math.round(r.top)} bottom ${Math.round(r.bottom)} of ${innerHeight})`);
  }
  return out;
}"""

SEATS_JS = r"""() => {
  let seats = [...document.querySelectorAll('[data-seat]')];
  if (!seats.length) seats = [...document.querySelectorAll('#playersArea > *')];
  seats = seats.filter(s => s.getBoundingClientRect().width > 0);
  const board = document.querySelector('#communityCards').getBoundingClientRect();
  const R = seats.map(s => s.getBoundingClientRect());
  const out = [];
  if (R.length !== 6) out.push('seats visible: ' + R.length);
  const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  for (let i = 0; i < R.length; i++) {
    if (ov(R[i], board)) out.push('seat ' + i + ' overlaps the board');
    for (let j = i + 1; j < R.length; j++) if (ov(R[i], R[j])) out.push('seats ' + i + ' and ' + j + ' overlap');
  }
  const cx = R.map(r => (r.left + r.right) / 2), cy = R.map(r => (r.top + r.bottom) / 2);
  const bx = (board.left + board.right) / 2, by = (board.top + board.bottom) / 2;
  if (!(Math.min(...cx) < bx && bx < Math.max(...cx))) out.push('board centre not between seats left-right');
  if (!(cy.some(y => y < by) && cy.some(y => y > by))) out.push('no seats both above and below the board centre');
  return out;
}"""


def _shot(page, size, name):
    if SHOT_DIR:
        os.makedirs(SHOT_DIR, exist_ok=True)
        page.screenshot(path=os.path.join(SHOT_DIR, f'{size}_{name}.png'), full_page=True)


def _walk(browser, size):
    """Visit start, lobby, create form, 6-seat table waiting, my turn; return {page: {check: findings}}."""
    w, h = SIZES[size]
    ctx = browser.new_context(viewport={'width': w, 'height': h}, is_mobile=(size == 'phone'),
                              has_touch=(size == 'phone'))
    page = ctx.new_page()
    errors, found = [], {}
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept('3'))

    def check(name, extra=(), scope=None):
        page.wait_for_timeout(600)
        _shot(page, size, name)
        f = {'L1': page.evaluate(COVERED_JS, scope), 'L2': page.evaluate(OVERFLOW_JS), 'L6': page.evaluate(MUSIC_JS)}
        for key, js in extra:
            f[key] = page.evaluate(js)
        found[name] = f

    def click(selector):
        # dispatch, not a mouse click: a covered control must not stop the walk; L1 reports the covering
        page.locator(selector).first.dispatch_event('click')

    try:
        page.goto(BASE + '/')
        check('start')
        page.fill('#nickname', 'lay' + uuid.uuid4().hex[:6])
        click('#joinBtn')
        page.wait_for_url('**/lobby', timeout=20000)
        page.wait_for_function('() => typeof socket !== "undefined" && socket && socket.connected', timeout=20000)
        check('lobby')
        click('#createTableBtn')
        check('create', scope='#createTableForm')   # an open dialog covers the page behind it on purpose
        page.fill('#tableTitle', 'layout ' + size)
        page.select_option('#maxPlayers', '6')
        click('#createTableForm button[type=submit]')
        page.wait_for_url('**/table/**', timeout=20000)
        page.wait_for_function('() => typeof currentTableState !== "undefined" && currentTableState', timeout=20000)
        for i in range(5):
            click('#addBotBtn')
            page.wait_for_function(f'() => currentTableState.players.length === {i + 2}', timeout=20000)
        check('table')
        click('#startHandBtn')
        page.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=20000)
        page.wait_for_function('() => { const a = document.querySelector("#actionButtons");'
                               ' return a && getComputedStyle(a).display !== "none" && a.getBoundingClientRect().height > 0; }',
                               timeout=60000)
        check('my_turn', extra=[('L3', IN_VIEW_JS), ('L4', SEATS_JS)])
    finally:
        ctx.close()
    return found, errors


def _failures(found, errors):
    bad = []
    for name, f in found.items():
        if f['L1']:
            bad.append(f'{name} L1 {f["L1"][:6]}')
        if f['L2'] > 1:
            bad.append(f'{name} L2 page {f["L2"]} px wider than the view')
        if f['L6'] > 3600:
            bad.append(f'{name} L6 music player {int(f["L6"])} px^2 (> 60x60)')
        for key in ('L3', 'L4'):
            if f.get(key):
                bad.append(f'{name} {key} {f[key]}')
    if errors:
        bad.append(f'L7 page errors {errors[:3]}')
    return bad


@pytest.mark.parametrize('size', list(SIZES))
def test_layout(server, browser, size):
    found, errors = _walk(browser, size)
    assert set(found) == {'start', 'lobby', 'create', 'table', 'my_turn'}, f'walk stopped early: {list(found)}'
    bad = _failures(found, errors)
    assert not bad, '\n'.join(bad)
