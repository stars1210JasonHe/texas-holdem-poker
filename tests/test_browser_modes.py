"""Browser smoke for mode A (tournament) and mode B (heads-up).

Starts app.py on POKER_SMOKE_PORT (default: a free port) with POKER_ASYNC_MODE=threading in a temp cwd, then, in
headless Chromium with --mute-audio: open the start page, enter the lobby, create the room through the
create-room form, add a bot with the table's "add bot" button, start a hand, play it with the action
buttons (check / call), and assert the human sees exactly 2 card elements and the hand ends.
The browser and the server are always closed / killed, also on failure.

Skip with SKIP_BROWSER=1. Needs network access for the CDN scripts in templates/base.html.
"""
import os, socket, subprocess, sys, tempfile, time, uuid

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('SKIP_BROWSER') == '1', reason='SKIP_BROWSER=1')

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def _free_port():
    """A port nobody listens on now: a fixed 8891 collided with another checkout's suite on this machine (2026-12-14)."""
    import socket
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
    cwd = tempfile.mkdtemp(prefix='poker-smoke-')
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
        if os.name == 'nt':   # the venv's python.exe may be a launcher with the real interpreter as a child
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
    b = pw.chromium.launch(headless=True, args=['--mute-audio'])
    try:
        yield b
    finally:
        b.close()
        pw.stop()


def _play_one_hand(browser, configure_form):
    ctx = browser.new_context()
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept('1'))     # add-bot prompt: 1 = beginner
    try:
        page.goto(BASE + '/')
        page.fill('#nickname', 'smoke' + uuid.uuid4().hex[:6])
        page.click('#joinBtn')
        page.wait_for_url('**/lobby', timeout=20000)
        page.wait_for_function('() => typeof socket !== "undefined" && socket && socket.connected', timeout=20000)
        page.click('#createTableBtn')
        page.fill('#tableTitle', 'smoke room')
        configure_form(page)
        page.click('#createTableForm button[type=submit]')
        page.wait_for_url('**/table/**', timeout=20000)
        page.wait_for_function('() => typeof currentTableState !== "undefined" && currentTableState', timeout=20000)
        page.evaluate('() => { window.__handsEnded = 0; socket.on("hand_ended", () => { window.__handsEnded++; }); }')
        page.click('#addBotBtn')
        page.wait_for_function('() => currentTableState.players.length === 2', timeout=20000)
        state = page.evaluate('() => currentTableState')
        page.click('#startHandBtn', timeout=20000)
        page.wait_for_function('() => document.querySelectorAll("#myCards > *").length === 2', timeout=20000)
        n_cards = page.evaluate('() => document.querySelectorAll("#myCards > *").length')
        deadline = time.time() + 90
        actions = 0
        while time.time() < deadline and page.evaluate('() => window.__handsEnded') == 0:
            if page.is_visible('#actionButtons'):
                for btn in ('#checkBtn', '#callBtn'):
                    if page.is_visible(btn):
                        page.click(btn, timeout=5000)
                        actions += 1
                        break
            page.wait_for_timeout(300)
        ended = page.evaluate('() => window.__handsEnded')
        header = page.inner_text('#gameModeInfo')
        final = page.evaluate('() => currentTableState')
        return {'cards': n_cards, 'ended': ended, 'actions': actions, 'errors': errors, 'state': state,
                'final': final, 'header': header}
    finally:
        ctx.close()


def test_browser_heads_up(server, browser):
    def form(page):
        page.select_option('#maxPlayers', '2')
    r = _play_one_hand(browser, form)
    assert r['state']['max_players'] == 2 and r['state']['tournament'] is None
    assert r['cards'] == 2
    assert r['ended'] >= 1, f"hand did not end (actions clicked: {r['actions']})"
    assert sum(p['chips'] for p in r['final']['players']) == 2 * 1000
    assert '单挑' in r['header'] or 'Heads-up' in r['header']
    assert r['errors'] == [], r['errors']


def test_browser_tournament(server, browser):
    def form(page):
        page.check('#tournamentMode')
        page.fill('#handsPerLevel', '3')
        page.select_option('#maxPlayers', '6')
    r = _play_one_hand(browser, form)
    tour = r['state']['tournament']
    assert tour is not None and tour['hands_per_level'] == 3
    assert tour['schedule'][0] == [10, 20]
    assert r['cards'] == 2
    assert r['ended'] >= 1, f"hand did not end (actions clicked: {r['actions']})"
    assert r['final']['tournament']['started'] and r['final']['tournament']['hands_played'] == 1
    assert '锦标赛' in r['header'] or 'Tournament' in r['header']
    assert r['errors'] == [], r['errors']
