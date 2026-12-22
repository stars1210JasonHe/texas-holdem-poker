"""Layout acceptance for the front end (headless Chromium, audio muted).

Written BEFORE the redesign (owner's choice 2026-12-20: fix what is broken + oval table, dark modern style, desktop and
phone, music panel collapsed to an icon); widened after two plan reviews the same night (seat counts 2/4/9, 1366x768,
landscape phone, bet panel, long name, a whole hand, notices, HTML in a table title). Run on 1df4605 (main before the
redesign) it must FAIL; see docs/frontend/EXPECTED_LAYOUT.md for the readings taken there.

Sizes: desktop 1440x900, laptop 1366x768, phone 390x844 (all checks); landscape phone 844x390 (all checks since
2026-12-22; before that L1, L2, L6, L7 only, and a player holding the phone sideways could not see their own cards).

  L1  no control is covered: for every visible button / input / select / link, scrolled to the centre of the view,
      document.elementFromPoint at its centre AND at its four inner corners (15 % / 85 %) lands on the control or
      inside it. With the create-room dialog open only the controls inside #createTableForm are checked.
      L1n: the same with a notice on screen, made hit-testable for the check (notices let clicks through, but must
      not sit on a control's label either).
  L2  no sideways scrolling: documentElement.scrollWidth <= innerWidth + 1.
  L3  at my turn, with the page at the top, my two cards, the board, the pot and the visible action buttons are all
      inside the viewport (nothing to scroll for), and nothing (a fixed action bar, say) sits on top of my cards or
      the pot (centre and inner corners). Controls for that half: test_l3_cover_check_can_fail.
      L3b: with the bet panel open, its own controls are inside the view and not covered (it may cover my cards).
  L4  the seats sit around the board: seat boxes overlap neither each other nor the board, the board's centre lies
      between the seat centres left-right, and seats sit both above and below it. Checked at 2, 4, 6 and 9 seats
      (for 2 seats: no overlaps and the two seats on opposite sides of the board). Seats = [data-seat] elements, or
      the children of #playersArea when the page has none.
      L4f: L3 and L4 again after the flop, with three board cards dealt (dealt cards may be larger than the empty
      slots, so a board that fits empty can grow onto a seat). Added 12-21 after a phone screenshot showed exactly
      that. Runs in every walk, seat counts included; a walk that never reaches a flop of its own in 150 s fails.
      L4s: after the flop, the five board places (dealt cards and empty slots) have one size, within 2 px.
      L4n: a notice on screen at my turn overlaps no seat, no bet chip, the board, the pot or my cards (added 12-21: the turn
      notice sat on the top seat's name on both sizes). Measured with every seat redrawn holding a $9999 bet, so the
      result does not depend on which seats bet in that hand (12-21: a laptop failure came and went with the deal).
  L5  (not a machine check) the look of undealt board slots: judged by eye in the screenshots. The number is kept
      so the other names match the plan.
  L6  the music player, collapsed (as on load), covers at most 60 x 60 px.
  L7  no uncaught page error, from the start page to the end of one whole hand.
  L8  text a user typed is shown as text: a table title holding HTML (<img onerror=...>) neither runs nor becomes an
      element, in the lobby list or on the table page.
  L9  the top bar stays tidy with the widest name: its visible items (title, player name, music icon, exit button)
      keep at least 4 px apart and inside the bar, and no button label breaks onto a second line (a long name may be
      cut with an ellipsis). Added 12-21 after a phone screenshot showed the name touching the title and the exit
      label wrapping. Controls: test_l9_nav_check_can_fail.

Skip with SKIP_BROWSER=1. Needs the CDN scripts in templates/base.html.
"""
import os, socket, subprocess, sys, tempfile, time, uuid

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('SKIP_BROWSER') == '1', reason='SKIP_BROWSER=1')

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = {'desktop': (1440, 900), 'laptop': (1366, 768), 'phone': (390, 844), 'landscape': (844, 390),
         'phone_browser': (393, 671), 'phone_small': (360, 640), 'phone_se': (375, 553)}
FULL = ('desktop', 'laptop', 'phone', 'landscape', 'phone_browser', 'phone_small', 'phone_se')   # sizes that get L3 / L4 as well
MOBILE = ('phone', 'landscape', 'phone_browser', 'phone_small', 'phone_se')
SHOT_DIR = os.environ.get('POKER_LAYOUT_SHOTS')   # optional: save one full-page screenshot per page and size
XSS_TITLE = '<img src=x onerror=__x=1>'          # 25 characters, inside the title field's maxlength of 30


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


NAME_JS = r"""function name(e) {
  return e ? (e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + (e.className || '').toString().split(' ')[0]) : 'nothing';
}"""

PROBE_PTS = '[[0.5, 0.5], [0.15, 0.15], [0.85, 0.15], [0.15, 0.85], [0.85, 0.85]]'

COVERED_JS = r"""(scope) => {
  %s
  const sel = 'button, input:not([type=hidden]), select, textarea, a[href]';
  const root = scope ? document.querySelector(scope) : document;
  const out = [];
  if (!root) return ['scope ' + scope + ' missing'];
  for (const el of root.querySelectorAll(sel)) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || el.disabled) continue;
    const r0 = el.getBoundingClientRect();
    if (r0.width < 2 || r0.height < 2) continue;
    if (el.closest('[aria-hidden=true]')) continue;
    el.scrollIntoView({block: 'center', inline: 'center'});
    const r = el.getBoundingClientRect();
    for (const [fx, fy] of %s) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy;
      if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;   // cannot be brought into view: L2/L3 territory
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(hit === el || el.contains(hit) || hit.contains(el))) {   // an ancestor = outside its rounded shape
        out.push(name(el) + ' covered at (' + fx + ',' + fy + ') by ' + name(hit));
        break;
      }
    }
  }
  window.scrollTo(0, 0);
  return out;
}""" % (NAME_JS, PROBE_PTS)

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
  %s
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
  // Inside the view is not enough: a fixed action bar can sit on top of the cards (found by eye, 2026-12-20).
  const tops = [...document.querySelectorAll('#myCards > *')].map((c, i) => ['my card ' + i, c, document.querySelector('#myCards')]);
  const pot = document.querySelector('#potAmount');
  if (pot) tops.push(['#potAmount', pot, pot]);
  for (const [label, el, owner] of tops) {
    const r = el.getBoundingClientRect();
    for (const [fx, fy] of %s) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy;
      if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;   // reported above as outside view
      const hit = document.elementFromPoint(x, y);
      if (!hit || !(owner.contains(hit) || hit.contains(owner))) {   // an ancestor = outside its rounded shape
        out.push(`${label} covered at (${fx},${fy}) by ${name(hit)}`);
        break;
      }
    }
  }
  return out;
}""" % (NAME_JS, PROBE_PTS)

BET_PANEL_JS = r"""() => {
  const out = [];
  const area = document.querySelector('#betInputArea');
  if (!area || getComputedStyle(area).display === 'none' || area.getBoundingClientRect().height === 0)
    return ['bet panel did not open'];
  for (const id of ['#betSlider', '#betAmount', '#confirmBetBtn', '#cancelBetBtn']) {
    const el = document.querySelector(id);
    if (!el || getComputedStyle(el).display === 'none') continue;
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.left < 0 || r.bottom > innerHeight + 0.5 || r.right > innerWidth + 0.5)
      out.push(`${id} outside view (top ${Math.round(r.top)} bottom ${Math.round(r.bottom)} of ${innerHeight})`);
  }
  // a player choosing an amount must still see their own cards
  if (area.getBoundingClientRect().top < document.querySelector('#myCards').getBoundingClientRect().bottom - 1) out.push('bet panel covers my cards');
  return out;
}"""

SEATS_JS = r"""(n) => {
  let seats = [...document.querySelectorAll('[data-seat]')];
  if (!seats.length) seats = [...document.querySelectorAll('#playersArea > *')];
  seats = seats.filter(s => s.getBoundingClientRect().width > 0);
  const board = document.querySelector('#communityCards').getBoundingClientRect();
  const R = seats.map(s => s.getBoundingClientRect());
  const out = [];
  if (R.length !== n) out.push('seats visible: ' + R.length + ' of ' + n);
  const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  for (let i = 0; i < R.length; i++) {
    if (ov(R[i], board)) out.push('seat ' + i + ' overlaps the board');
    for (let j = i + 1; j < R.length; j++) if (ov(R[i], R[j])) out.push('seats ' + i + ' and ' + j + ' overlap');
  }
  const cx = R.map(r => (r.left + r.right) / 2), cy = R.map(r => (r.top + r.bottom) / 2);
  const bx = (board.left + board.right) / 2, by = (board.top + board.bottom) / 2;
  if (R.length === 2) {
    const oppositeY = (cy[0] - by) * (cy[1] - by) < 0, oppositeX = (cx[0] - bx) * (cx[1] - bx) < 0;
    if (!oppositeY && !oppositeX) out.push('the two seats are not on opposite sides of the board');
  } else if (R.length > 2) {
    if (!(Math.min(...cx) < bx && bx < Math.max(...cx))) out.push('board centre not between seats left-right');
    if (!(cy.some(y => y < by) && cy.some(y => y > by))) out.push('no seats both above and below the board centre');
  }
  return out;
}"""

NAV_ITEMS = 'nav a[href="/"], #playerInfo, #navMusicSlot > *, #exitBtn'
NAV_JS = r"""(sel) => {
  const out = [], nav = document.querySelector('nav');
  if (!nav) return out;
  const bar = nav.getBoundingClientRect();
  const items = [...document.querySelectorAll(sel)].filter(e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && (e.textContent.trim() || e.children.length);
  });
  const tag = e => e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.getAttribute('href') ? '[href=' + e.getAttribute('href') + ']' : '');
  items.forEach((e, i) => {
    const r = e.getBoundingClientRect();
    if (r.left < bar.left - 1 || r.right > bar.right + 1 || r.top < bar.top - 1 || r.bottom > bar.bottom + 1)
      out.push(tag(e) + ' outside the top bar');
    for (const f of items.slice(i + 1)) {
      if (e.contains(f) || f.contains(e)) continue;
      const q = f.getBoundingClientRect();
      const gap = Math.max(q.left - r.right, r.left - q.right, q.top - r.bottom, r.top - q.bottom);
      if (gap < 4) out.push(tag(e) + ' and ' + tag(f) + ' ' + Math.round(gap) + ' px apart');
    }
    if (e.tagName === 'BUTTON' && e.textContent.trim()) {
      const range = document.createRange(); range.selectNodeContents(e);
      const tops = new Set([...range.getClientRects()].filter(x => x.width > 0).map(x => Math.round(x.top)));
      if (tops.size > 1) out.push(tag(e) + ' label on ' + tops.size + ' lines');
    }
  });
  return out;
}"""

NOTICE_JS = r"""() => {
  if (typeof showNotification !== 'function') return 'no showNotification';
  showNotification('轮到您行动 — a fairly long notice to test the cover');
  const c = document.querySelector('#notifications');
  if (c) c.style.pointerEvents = 'auto';
  for (const k of (c ? c.children : [])) k.style.pointerEvents = 'auto';
  return 'shown';
}"""
NOTICE_OVER_JS = r"""() => {
  const box = document.querySelector('#notifications');
  if (!box) return ['no #notifications'];
  const notes = [...box.querySelectorAll('*')].filter(e => e.getBoundingClientRect().width > 0 && e.textContent.trim());
  if (!notes.length) return ['no notice visible'];
  const n = notes[0].getBoundingClientRect();
  const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const out = [];
  const things = [...document.querySelectorAll('[data-seat]')].map((e, i) => ['seat ' + (e.dataset.seat ?? i), e])
    .concat([...document.querySelectorAll('[data-seat] .bet')].map(e => ['bet chip of seat ' + e.closest('[data-seat]').dataset.seat, e]))
    .concat([['#communityCards', document.querySelector('#communityCards')], ['#potAmount', document.querySelector('#potAmount')],
             ['#myCards', document.querySelector('#myCards')]]);
  for (const [label, e] of things) {
    if (!e) continue;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && ov(n, r)) out.push('notice overlaps ' + label);
  }
  return out;
}"""

ALL_CHIPS_JS = r"""() => {
  // redraw the seats with a $9999 bet on every seat (the widest chip a 10/20 table shows), so L4n does not depend on
  // which seats happened to bet; returns how many chips are on screen. The test redraws the real players afterwards.
  if (typeof displayPlayers !== 'function' || !currentTableState || !currentTableState.players) return -1;
  // Seat rendering is frozen until CHIPS_OFF_JS: a state push from the server would otherwise redraw the real seats
  // before the measurement (seen 12-21: the check read clean on seats without the test chips).
  window.__realDisplayPlayers = displayPlayers;
  displayPlayers(currentTableState.players.map(p => Object.assign({}, p, {current_bet: 9999})));
  displayPlayers = function () {};
  return document.querySelectorAll('[data-seat] .bet').length;
}"""

CHIP_OVER_JS = r"""() => {
  // L4c: no bet chip covers any seat (its own included: it must not hide the BOT tag or the name), the board or the pot
  const chips = [...document.querySelectorAll('[data-seat] .bet')].filter(e => e.getBoundingClientRect().width > 0);
  if (!chips.length) return ['no bet chip on screen'];
  const seats = [...document.querySelectorAll('[data-seat]')].filter(e => e.getBoundingClientRect().width > 0);
  const others = [['the board', document.querySelector('#communityCards')], ['the pot', document.querySelector('.tp-pot')],
                  ['the numbers line', document.querySelector('.tp-info')], ['my cards', document.querySelector('#myCards')]];
  const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const out = [];
  for (const c of chips) {
    const cr = c.getBoundingClientRect(), mine = c.closest('[data-seat]');
    const label = 'bet chip of seat ' + (mine ? mine.dataset.seat : '?');
    for (const s of seats) if (ov(cr, s.getBoundingClientRect())) out.push(label + ' overlaps seat ' + s.dataset.seat + (s === mine ? ' (its own)' : ''));
    for (const [name, e] of others) if (e && ov(cr, e.getBoundingClientRect())) out.push(label + ' overlaps ' + name);
    for (const d of chips.slice(chips.indexOf(c) + 1)) if (ov(cr, d.getBoundingClientRect())) out.push(label + ' overlaps another bet chip');
  }
  return out;
}"""

CHIPS_OFF_JS = r"""() => {
  if (window.__realDisplayPlayers) { displayPlayers = window.__realDisplayPlayers; window.__realDisplayPlayers = null; }
  if (currentTableState && currentTableState.players) displayPlayers(currentTableState.players);
}"""

NOTICE_OFF_JS = r"""() => { const c = document.querySelector('#notifications'); if (c) { c.style.pointerEvents = ''; c.innerHTML = ''; } }"""


def _shot(page, size, name):
    if SHOT_DIR:
        os.makedirs(SHOT_DIR, exist_ok=True)
        page.screenshot(path=os.path.join(SHOT_DIR, f'{size}_{name}.png'), full_page=True)


def _context(browser, size):
    w, h = SIZES[size]
    return browser.new_context(viewport={'width': w, 'height': h}, is_mobile=(size in MOBILE),
                               has_touch=(size in MOBILE))


def _enter_table(page, check, size, seats, title):
    """Start page -> lobby -> create dialog -> table with `seats` seats, all filled with bots, my turn."""
    def click(selector):
        # dispatch, not a mouse click: a covered control must not stop the walk; L1 reports the covering
        page.locator(selector).first.dispatch_event('click')

    page.goto(BASE + '/')
    check('start')
    page.fill('#nickname', ('W' * 14 + uuid.uuid4().hex)[:20])     # the widest 20-character name
    click('#joinBtn')
    page.wait_for_url('**/lobby', timeout=20000)
    page.wait_for_function('() => typeof socket !== "undefined" && socket && socket.connected', timeout=20000)
    check('lobby')
    click('#createTableBtn')
    check('create', scope='#createTableForm')   # an open dialog covers the page behind it on purpose
    page.fill('#tableTitle', title)
    page.select_option('#maxPlayers', str(seats))
    click('#createTableForm button[type=submit]')
    page.wait_for_url('**/table/**', timeout=20000)
    page.wait_for_function('() => typeof currentTableState !== "undefined" && currentTableState', timeout=20000)
    page.evaluate('() => { window.__handsEnded = 0; socket.on("hand_ended", () => { window.__handsEnded++; }); }')
    for i in range(seats - 1):
        click('#addBotBtn')
        page.wait_for_function(f'() => currentTableState.players.length === {i + 2}', timeout=20000)
    check('table')
    click('#startHandBtn')
    page.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=20000)
    page.wait_for_function('() => { const a = document.querySelector("#actionButtons");'
                           ' return a && getComputedStyle(a).display !== "none" && a.getBoundingClientRect().height > 0; }',
                           timeout=60000)
    return click


BOARD_SIZES_JS = r"""() => {
  // the five board places (#communityCards > div > div: dealt card or empty slot) all have one size, within 2 px
  const R = [...document.querySelectorAll('#communityCards > div > div')].map(e => e.getBoundingClientRect())
    .filter(r => r.width > 0).map(r => [Math.round(r.width), Math.round(r.height)]);
  if (R.length < 5) return ['board places visible: ' + R.length + ' of 5'];
  const w = R.map(r => r[0]), h = R.map(r => r[1]);
  if (Math.max(...w) - Math.min(...w) > 2 || Math.max(...h) - Math.min(...h) > 2)
    return ['board places differ in size: ' + R.map(r => r.join('x')).join(' ')];
  return [];
}"""

FLOP_STATE_JS = r"""() => {
  const st = (currentTableState.stage || currentTableState.game_stage || '').toLowerCase();
  const board = (currentTableState.community_cards || []).length;
  const a = document.querySelector('#actionButtons');
  const mine = a && getComputedStyle(a).display !== 'none' && a.getBoundingClientRect().height > 0;
  return {st, board, mine};
}"""


def _flop_check(page, click, check, seats, limit=150):
    """Call/check until it is my turn with the board dealt, then run L3 + L4 there as page 'flop'. If a hand ends
    before a flop (everyone else folded), start the next one. Never reaching it is itself a finding."""
    deadline = time.time() + limit
    while time.time() < deadline:
        s = page.evaluate(FLOP_STATE_JS)
        if s['board'] >= 3 and s['mine']:
            page.wait_for_timeout(800)   # let the dealt cards render at their final size
            check('flop', extra=[('L3', IN_VIEW_JS, None), ('L4', SEATS_JS, seats), ('L4s', BOARD_SIZES_JS, None)])
            return True
        if page.is_visible('#startHandBtn') and page.evaluate('() => window.__handsEnded') > 0 and s['board'] < 3:
            click('#startHandBtn')
            page.wait_for_timeout(1500)
            continue
        for btn in ('#checkBtn', '#callBtn'):
            if page.is_visible(btn):
                click(btn)
                break
        page.wait_for_timeout(300)
    return False


def _walk(browser, size, seats=6, whole=True, resize=None):
    """Return ({page: {check: findings}}, page errors)."""
    ctx = _context(browser, size)
    page = ctx.new_page()
    errors, found = [], {}
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept('3'))
    full = size in FULL

    def check(name, extra=(), scope=None):
        page.wait_for_timeout(600)
        _shot(page, f'{size}_{seats}', name)
        f = {'L1': page.evaluate(COVERED_JS, scope), 'L2': page.evaluate(OVERFLOW_JS), 'L6': page.evaluate(MUSIC_JS),
             'L9': page.evaluate(NAV_JS, NAV_ITEMS)}
        for key, js, arg in extra:
            f[key] = page.evaluate(js, arg) if arg is not None else page.evaluate(js)
        found[name] = f

    title = XSS_TITLE if whole else f'layout {size} {seats}'
    try:
        click = _enter_table(page, check, size, seats, title)
        extra = [('L3', IN_VIEW_JS, None), ('L4', SEATS_JS, seats)] if full else []
        check('my_turn', extra=extra)
        if not whole:
            if full:
                # L4c at every seat count: all seats drawn with a $9999 chip, the chips cover no seat, board or pot
                chips_on = page.evaluate(ALL_CHIPS_JS)
                page.wait_for_timeout(600)
                _shot(page, f'{size}_{seats}', 'chips')
                found['my_turn']['L4c'] = page.evaluate(CHIP_OVER_JS)
                if chips_on != seats:
                    found['my_turn']['L4c'].append(f'worst-case chips drawn on {chips_on} of {seats} seats')
                if resize:
                    # L4r: the window is resized mid-hand (seat rendering still frozen, so only a resize handler can move the
                    # chips): they must still cover no seat, board or pot
                    page.set_viewport_size({'width': resize[0], 'height': resize[1]})
                    page.wait_for_timeout(700)
                    _shot(page, f'{size}_{seats}', 'chips_resized')
                    found['my_turn']['L4r'] = page.evaluate(CHIP_OVER_JS)
                page.evaluate(CHIPS_OFF_JS)
                if not _flop_check(page, click, check, seats):
                    found['flop'] = {'L2': 0, 'L6': 0, 'L4': ['no flop of my own reached in 150 s']}
            return found, errors
        # L1n: a notice on screen at my turn; L4n: it sits on no seat, board, pot or my cards
        page.evaluate(NOTICE_JS)
        found['my_turn']['L1n'] = page.evaluate(COVERED_JS, None)
        if full:
            page.wait_for_timeout(300)
            # worst case, independent of the deal: every seat drawn with a wide bet chip, then drawn back
            chips_on = page.evaluate(ALL_CHIPS_JS)
            page.wait_for_timeout(1500)   # give a server push the chance to arrive: the freeze must hold through it
            _shot(page, f'{size}_{seats}', 'notice')
            found['my_turn']['L4n'] = page.evaluate(NOTICE_OVER_JS)
            found['my_turn']['L4c'] = page.evaluate(CHIP_OVER_JS)
            still = page.evaluate("() => [...document.querySelectorAll('[data-seat] .bet')].filter(e => e.textContent.includes('9999')).length")
            if still != seats:
                found['my_turn']['L4n'].append(f'worst-case chips still on screen at the measurement: {still} of {seats}')
            if chips_on != seats:
                found['my_turn']['L4n'].append(f'worst-case chips drawn on {chips_on} of {seats} seats')
            page.evaluate(CHIPS_OFF_JS)
        page.evaluate(NOTICE_OFF_JS)
        # L3b: bet panel open
        for opener in ('#raiseBtn', '#betBtn'):
            if page.is_visible(opener):
                click(opener)
                page.wait_for_timeout(400)
                _shot(page, f'{size}_{seats}', 'bet_panel')
                found['my_turn']['L3b'] = (page.evaluate(BET_PANEL_JS) if full else []) + page.evaluate(COVERED_JS, '#betInputArea')
                if page.is_visible('#cancelBetBtn'):
                    click('#cancelBetBtn')
                break
        # L8: the HTML title, on the table page and in the lobby list
        found['my_turn']['L8'] = page.evaluate("""() => {
            const out = [];
            if (window.__x) out.push('table page ran the title');
            if ([...document.querySelectorAll('img[src="x"]')].length) out.push('table page made an <img> from the title');
            return out; }""")
        # a different visitor in its own context: a second tab of the seated player would move that player's
        # session to the lobby and stall the hand (seen on the first run of this test)
        other = browser.new_context(viewport={'width': 1280, 'height': 800})
        lobby = other.new_page()
        lobby.on('pageerror', lambda e: errors.append('lobby: ' + str(e)))
        lobby.goto(BASE + '/')
        lobby.fill('#nickname', 'look' + uuid.uuid4().hex[:8])
        lobby.locator('#joinBtn').dispatch_event('click')
        lobby.wait_for_url('**/lobby', timeout=20000)
        lobby.wait_for_timeout(2500)
        found['my_turn']['L8'] += lobby.evaluate("""(t) => {
            const out = [];
            if (window.__x) out.push('lobby ran the title');
            if ([...document.querySelectorAll('img[src="x"]')].length) out.push('lobby made an <img> from the title');
            if (!document.body.innerText.includes(t)) out.push('lobby does not show the title as text');
            return out; }""", XSS_TITLE)
        other.close()
        # L4f on the way (full sizes), then L7: play the hand to its end
        if full:
            if not _flop_check(page, click, check, seats):
                found['flop'] = {'L2': 0, 'L6': 0, 'L4': ['no flop of my own reached in 150 s']}
        deadline = time.time() + 90
        while time.time() < deadline and page.evaluate('() => window.__handsEnded') == 0:
            for btn in ('#checkBtn', '#callBtn'):
                if page.is_visible(btn):
                    click(btn)
                    break
            page.wait_for_timeout(300)
        found['my_turn']['hand_ended'] = page.evaluate('() => window.__handsEnded')
    finally:
        ctx.close()
    return found, errors


def _failures(found, errors):
    bad = []
    for name, f in found.items():
        for key in ('L1', 'L1n', 'L3', 'L3b', 'L4', 'L4c', 'L4n', 'L4r', 'L4s', 'L8', 'L9'):
            if f.get(key):
                bad.append(f'{name} {key} {f[key][:6]}')
        if f['L2'] > 1:
            bad.append(f'{name} L2 page {f["L2"]} px wider than the view')
        if f['L6'] > 3600:
            bad.append(f'{name} L6 music player {int(f["L6"])} px^2 (> 60x60)')
        if 'hand_ended' in f and not f['hand_ended']:
            bad.append(f'{name} L7 the hand did not end within 90 s')
    if errors:
        bad.append(f'L7 page errors {errors[:3]}')
    return bad


@pytest.mark.parametrize('size', list(SIZES))
def test_layout(server, browser, size):
    found, errors = _walk(browser, size)
    pages = {'start', 'lobby', 'create', 'table', 'my_turn'} | ({'flop'} if size in FULL else set())
    assert set(found) == pages, f'walk stopped early: {list(found)}'
    bad = _failures(found, errors)
    assert not bad, '\n'.join(bad)


@pytest.mark.parametrize('seats', [2, 4, 9])
@pytest.mark.parametrize('size', list(FULL))
def test_seat_counts(server, browser, size, seats):
    found, errors = _walk(browser, size, seats=seats, whole=False)
    assert {'my_turn', 'flop'} <= set(found), f'walk stopped early: {list(found)}'
    bad = _failures({k: found[k] for k in ('my_turn', 'flop')}, errors)
    assert not bad, '\n'.join(bad)


SWEEP_JS = r"""([n, vote]) => {
  // n seats drawn at their widest and tallest: $9999 bet, a position mark, folded, $10000 stack; me first, as the page draws it
  const ps = currentTableState.players, me = ps.find(p => p.id === myPlayerId);
  const list = [me].concat(ps.filter(p => p !== me)).slice(0, n);
  if (list.length !== n) return -1;
  window.__realDisplayPlayers = window.__realDisplayPlayers || displayPlayers;
  document.querySelector('#nextRoundVote').classList.toggle('hidden', !vote);
  document.querySelector('#actionButtons').classList.toggle('hidden', vote);
  window.__realDisplayPlayers(list.map((p, i) => Object.assign({}, p, {current_bet: 9999, chips: 10000,
    is_dealer: i % 3 === 0, is_small_blind: i % 3 === 1, is_big_blind: i % 3 === 2, status: i ? 'folded' : 'playing'})));
  displayPlayers = function () {};
  return document.querySelectorAll('[data-seat] .bet').length;
}"""
BAR_OVER_CARDS_JS = r"""() => {
  const c = document.querySelector('#myCards').getBoundingClientRect();
  return ['#nextRoundVote', '#actionButtons'].map(q => document.querySelector(q)).filter(e => !e.classList.contains('hidden'))
    .filter(b => b.getBoundingClientRect().top < c.bottom - 1).map(b => '#' + b.id + ' covers my cards');
}"""
SWEEP_VIEW_JS = r"""() => {
  // seats, board, pot, numbers and my cards all on the first screen, above the bottom bar; nothing on my cards or the pot
  const out = [], bar = ['#nextRoundVote', '#actionButtons'].map(q => document.querySelector(q)).find(e => !e.classList.contains('hidden'));
  const floor = bar ? bar.getBoundingClientRect().top : innerHeight;
  const seats = [...document.querySelectorAll('[data-seat]')].map(e => ['seat ' + e.dataset.seat, e]);
  const things = [['board', '#communityCards'], ['pot', '.tp-pot'], ['my cards', '#myCards'], ['numbers', '.tp-info']]
    .map(([n, q]) => [n, document.querySelector(q)]).concat(seats)
    .concat([...document.querySelectorAll('[data-seat] .bet')].map(e => ['bet chip of seat ' + e.closest('[data-seat]').dataset.seat, e]));
  const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
  const mine = document.querySelector('#myCards').getBoundingClientRect(), pot = document.querySelector('.tp-pot').getBoundingClientRect();
  if (!mine.width) out.push('my cards not drawn');
  for (const [n, e] of things) {
    const r = e.getBoundingClientRect();
    if (r.top < 0 || r.left < 0 || r.right > innerWidth + 0.5 || r.bottom > floor + 1)
      out.push(`${n} not fully on the first screen (bottom ${Math.round(r.bottom)}, bar at ${Math.round(floor)})`);
    if (n !== 'my cards' && ov(r, mine)) out.push(n + ' overlaps my cards');
  }
  for (const [n, e] of seats) if (ov(e.getBoundingClientRect(), pot)) out.push(n + ' overlaps the pot');
  return out;
}"""
# page sizes seen by a phone browser: full screen, with its bars collapsed, with its bars showing, and small phones
PHONE_PAGES = [(390, 844), (393, 750), (393, 671), (375, 667), (360, 640), (375, 553)]
# phones on their side, without and with the browser's bars, and a small one
SIDEWAYS_PAGES = [(844, 390), (750, 340), (667, 331)]


def test_phone_sweep(server, browser):
    """L4p: every seat count 2-9 on every phone page size, in play and with the next-round vote showing: no seat, chip or
    notice covers the board, the pot or a seat, and my cards end above the bottom bar."""
    ctx = _context(browser, 'phone_browser')
    page = ctx.new_page()
    page.on('dialog', lambda d: d.accept('3'))
    bad, cells = [], 0
    try:
        _enter_table(page, lambda *a, **k: page.wait_for_timeout(600), 'phone_browser', 9, 'sweep')
        for w, h in PHONE_PAGES + SIDEWAYS_PAGES:
            page.set_viewport_size({'width': w, 'height': h})
            for n in range(2, 10):
                for vote in (False, True):
                    drawn = page.evaluate(SWEEP_JS, [n, vote])
                    page.evaluate(NOTICE_JS)
                    page.wait_for_timeout(350)
                    res = (page.evaluate(SEATS_JS, n) + page.evaluate(CHIP_OVER_JS) + page.evaluate(NOTICE_OVER_JS)
                           + page.evaluate(BAR_OVER_CARDS_JS) + page.evaluate(SWEEP_VIEW_JS))
                    if drawn != n:
                        res.append(f'{drawn} seats drawn')
                    if n in (6, 9):
                        _shot(page, f'sweep_{w}x{h}_{n}', 'vote' if vote else 'play')
                    page.evaluate(NOTICE_OFF_JS)
                    cells += 1
                    bad += [f'{w}x{h} {n} seats{" vote" if vote else ""}: {x}' for x in res]
    finally:
        ctx.close()
    assert cells == len(PHONE_PAGES + SIDEWAYS_PAGES) * 8 * 2
    assert not bad, '\n'.join(bad)


@pytest.mark.parametrize('seats', [6, 9])
@pytest.mark.parametrize('size,resize', [('desktop', (780, 640)), ('laptop', (1000, 600))])
def test_chips_after_resize(server, browser, size, resize, seats):
    """L4r: shrink the window (staying above the phone breakpoint) with every seat holding a $9999 chip: the chips follow."""
    found, errors = _walk(browser, size, seats=seats, whole=False, resize=resize)
    assert 'L4r' in found.get('my_turn', {}), f'walk stopped early: {list(found)}'
    bad = [f'L4r {x}' for x in found['my_turn']['L4r']]
    assert not bad, '\n'.join(bad)


CONTROL_HTML = """<html><body style="margin:0">
<div id="communityCards" style="position:absolute;top:100px;left:100px;width:300px;height:80px"></div>
<div id="potAmount" style="position:absolute;top:200px;left:200px;width:80px;height:20px">100</div>
<div id="myCards" style="position:absolute;top:600px;left:100px;display:flex;gap:8px">
  <div style="width:60px;height:84px;background:#fff">A</div><div style="width:60px;height:84px;background:#fff">K</div></div>
<button id="b1" style="position:absolute;top:300px;left:100px;width:120px;height:40px">go</button>
<div id="wrap" style="position:absolute;top:400px;left:100px;padding:10px"><button id="round" style="width:32px;height:32px;border-radius:9999px;border:0;clip-path:circle(40%%)">+</button></div>
%s
</body></html>"""
BAR = '<div id="bar" style="position:fixed;left:0;right:0;top:650px;height:120px;background:#000"></div>'
# covers the button's left part but not its centre: a centre-only probe would pass this
SLIVER = '<div id="sliver" style="position:absolute;top:300px;left:100px;width:40px;height:40px;background:#000"></div>'


def test_l3_cover_check_can_fail(browser):
    """Controls for the cover half of L3: a fixed bar over the cards must be reported, no bar must read clean."""
    ctx = browser.new_context(viewport={'width': 800, 'height': 800})
    page = ctx.new_page()
    try:
        page.set_content(CONTROL_HTML % BAR)
        covered = page.evaluate(IN_VIEW_JS)
        page.set_content(CONTROL_HTML % '')
        clean = page.evaluate(IN_VIEW_JS)
    finally:
        ctx.close()
    assert any('my card 0 covered' in f and '#bar' in f for f in covered), covered
    assert any('my card 1 covered' in f for f in covered), covered
    assert clean == [], clean


def test_l1_corner_probe_can_fail(browser):
    """Controls for L1: a block over a button's edge (centre still free) must be reported; nothing over it reads clean;
    a round button inside a padded parent reads clean (its box corners fall outside the circle, onto the parent;
    clip-path makes that certain, as sub-pixel placement did on the real 1366x768 dialog)."""
    ctx = browser.new_context(viewport={'width': 800, 'height': 800})
    page = ctx.new_page()
    try:
        page.set_content(CONTROL_HTML % SLIVER)
        covered = page.evaluate(COVERED_JS, None)
        page.set_content(CONTROL_HTML % '')
        clean = page.evaluate(COVERED_JS, None)
    finally:
        ctx.close()
    assert any(f.startswith('#b1 covered') and '#sliver' in f for f in covered), covered
    assert not any(f.startswith('#round') for f in covered), covered   # a round button is not 'covered' by its parent
    assert clean == [], clean


NAV_CONTROL_HTML = """<!doctype html><html><body style="margin:0;font:14px sans-serif">
<nav style="display:flex;align-items:center;height:56px;width:390px;padding:0 8px;box-sizing:border-box">
  <a href="/" style="white-space:nowrap;font-size:18px">Title here</a>
  <span id="playerInfo" style="white-space:nowrap;%s">player: WWWWWWWWWWWWWWWWWWWW</span>
  <span id="navMusicSlot"><button style="width:36px;height:36px">m</button></span>
  <button id="exitBtn" style="%s">exit the game</button>
</nav></body></html>"""


def test_l9_nav_check_can_fail(browser):
    """Controls for L9: a name running into the title and a wrapping exit label must be reported; the same bar with
    the name truncated and the label kept on one line must read clean."""
    page = browser.new_page(viewport={'width': 390, 'height': 844})
    try:
        page.set_content(NAV_CONTROL_HTML % ('', 'width:60px'))
        bad = page.evaluate(NAV_JS, NAV_ITEMS)
        assert any('a[href=/] and #playerInfo' in b for b in bad), bad
        assert any(b.startswith('#exitBtn label on') for b in bad), bad
        page.set_content(NAV_CONTROL_HTML % ('flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;margin:0 8px',
                                             'white-space:nowrap;flex-shrink:0;margin-left:8px'))
        clean = page.evaluate(NAV_JS, NAV_ITEMS)
        assert clean == [], clean
    finally:
        page.close()
