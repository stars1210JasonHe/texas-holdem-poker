"""Browser smoke, Short Deck: create a Short Deck room through the lobby UI, add a bot, play one hand.

Asserts: 2 hole cards render; no card below 6 appears in the hand or on the board; the table header says Short
Deck; the hand finishes. Headless Chromium with --mute-audio; the server (POKER_ASYNC_MODE=threading, port
BROWSER_PORT, default 8892) runs from a temp dir so its SQLite files stay out of the repo, and both the browser
and the server are closed/killed at the end, pass or fail. SKIP_BROWSER=1 skips it.
Needs network for the CDN scripts (socket.io, tailwind) the templates load.
"""
import os
import re
import subprocess
import sys
import time
import urllib.request

import pytest

if os.environ.get('SKIP_BROWSER') == '1':
    pytest.skip('SKIP_BROWSER=1', allow_module_level=True)
playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
def _free_port():
    """A port nobody listens on now (a fixed port collided with another checkout's test run on this machine)."""
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT = int(os.environ['BROWSER_PORT']) if os.environ.get('BROWSER_PORT') else _free_port()
BASE = f'http://127.0.0.1:{PORT}'
LOW = {'2', '3', '4', '5'}


def _wait_http(url, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _kill_tree(proc):
    if proc.poll() is None:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
        else:
            proc.kill()
    proc.wait(timeout=10)


def _assert_port_free(port):
    """A server already listening here (e.g. left over from an earlier run) would answer instead of ours and the
    test would check the wrong code: refuse to start."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        assert s.connect_ex(('127.0.0.1', port)) != 0, f'port {port} already in use: a stale server would answer'



def _ranks(page, selector):
    """Rank symbols of the face-up cards rendered inside selector."""
    texts = page.eval_on_selector_all(f'{selector} > div', 'els => els.map(e => e.innerText)')
    out = []
    for t in texts:
        m = re.match(r'\s*(10|[2-9JQKA])', t)
        if m:
            out.append(m.group(1))
    return out


def test_short_deck_room_plays_a_hand_in_the_browser(tmp_path):
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1',
               POKER_ALLOW_WERKZEUG='1',   # the server's stdin is not a terminal here
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    _assert_port_free(PORT)
    log = open(tmp_path / 'server.log', 'w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=str(tmp_path), env=env,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    browser = None
    seen_hole, seen_board = [], []
    try:
        assert _wait_http(BASE + '/'), 'server did not come up'
        assert server.poll() is None, 'our server exited: the answer came from another process'
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--mute-audio'])
            page = browser.new_page()
            page.on('dialog', lambda d: d.dismiss())
            page.goto(BASE + '/')
            page.fill('#nickname', 'sd_smoke')
            page.click('#joinBtn')
            page.wait_for_url('**/lobby', timeout=15000)

            page.click('#createTableBtn')
            page.fill('#tableTitle', 'sd_smoke_room')
            assert page.is_hidden('#shortDeckOrderSection')            # hand order: only for Short Deck
            page.click('label:has(#variantShortDeck)')
            assert page.is_hidden('#gameModeSection')
            assert page.is_visible('#shortDeckOrderSection')
            assert page.is_checked('input[name="sdOrder"][value="straight"]')   # default: straight > trips
            page.click('label:has(input[name="sdOrder"][value="trips"])')       # the creator picks the other order
            page.click('.bot-increase[data-level="intermediate"]')      # add one bot
            page.click('#createTableForm button[type="submit"]')
            page.wait_for_url('**/table/**', timeout=15000)

            page.wait_for_function('typeof currentTableState !== "undefined" && currentTableState !== null', timeout=15000)
            assert page.evaluate('currentTableState.variant.name') == 'short_deck'
            assert page.evaluate('currentTableState.variant.straight_beats_trips') is False   # the choice arrived
            info = page.inner_text('#gameModeInfo')
            assert '三条 > 顺子' in info or 'Trips > straight' in info, info
            assert 'Short Deck' in page.inner_text('#gameModeInfo') or '短牌' in page.inner_text('#gameModeInfo')
            assert page.evaluate('currentTableState.players.filter(p => p.is_bot).length') == 1

            page.wait_for_selector('#startHandBtn:not(.hidden)', timeout=15000)
            page.click('#startHandBtn')
            page.wait_for_function('document.querySelectorAll("#myCards > div").length > 0', timeout=15000)
            seen_hole = _ranks(page, '#myCards')
            assert len(seen_hole) == 2, seen_hole
            hand_no = page.evaluate('currentTableState.hand_number')

            deadline = time.time() + 120
            finished = False
            while time.time() < deadline:
                seen_board = _ranks(page, '#communityCards') or seen_board
                state = page.evaluate('[currentTableState.game_stage, currentTableState.hand_number]')
                if state[1] == hand_no and state[0] in ('finished', 'showdown', 'waiting'):
                    finished = True
                    break
                if page.is_visible('#actionButtons'):
                    for btn in ('#checkBtn', '#callBtn', '#foldBtn'):
                        if page.is_visible(btn):
                            page.click(btn)
                            break
                time.sleep(0.4)
            seen_board = _ranks(page, '#communityCards') or seen_board
            assert finished, f'hand did not finish; last state {state}'
            browser.close()
            browser = None
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception as e:   # e.g. 'Event loop is closed' after a failed assertion: still kill the server
            print(f'browser.close failed: {e}')
        finally:
            _kill_tree(server)
        log.close()
    print(f'\nhole ranks {seen_hole}, board ranks {seen_board}')
    assert not [r for r in seen_hole + seen_board if r in LOW], (seen_hole, seen_board)
