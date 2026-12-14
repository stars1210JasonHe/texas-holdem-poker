"""Browser: the table page works from the client state contract alone.

The server is tests/serve_contract_only.py: app.py with the older keys (game_stage, community_cards,
current_player_id, min/max raise, hole_cards, your_turn's bet fields) removed from everything it sends. A PLO room
with one bot plays a hand in headless Chromium. Asserts: the older keys really are absent in the page's state
(the strip works); my 4 hole cards render; the board renders the contract's board cards face up; at the first
decision the action buttons appear and the bet input's and slider's max equal the pot-limit max recomputed here
from the contract state, min(current bet + pot + amount to call, my stack + my bet), and the contract's raise/bet
max; the hand finishes and the showdown shows 2 players with 4 cards each.
On the commit before the contract the page cannot see street, board, cards or turn, and this test fails.
Headless Chromium with --mute-audio; server and browser are closed/killed at the end. SKIP_BROWSER=1 skips it.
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


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT = int(os.environ['BROWSER_PORT_CONTRACT']) if os.environ.get('BROWSER_PORT_CONTRACT') else _free_port()
BASE = f'http://127.0.0.1:{PORT}'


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
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        assert s.connect_ex(('127.0.0.1', port)) != 0, f'port {port} already in use: a stale server would answer'


def _ranks(page, selector):
    texts = page.eval_on_selector_all(f'{selector} > div', 'els => els.map(e => e.innerText)')
    return [m.group(1) for m in (re.match(r'\s*(10|[2-9JQKA])', t) for t in texts) if m]


SHOWDOWN_JS = '''() => {
  const tiles = el => el.querySelectorAll('[class*="min-w-[35px]"]').length;
  const blocks = [...document.querySelectorAll('.fixed .space-y-4 > div.bg-gray-700')];
  return blocks.map(tiles);
}'''

DECISION_JS = '''() => {
  const s = currentTableState, st = s.state;
  const me = st.seats.find(x => x.player_id === myPlayerId);
  const sizing = st.legal_actions.find(a => a.type === 'raise' || a.type === 'bet');
  return {input_max: document.getElementById('betAmount').max,
          slider_max: document.getElementById('betSlider').max,
          contract_max: sizing ? sizing.max : null, pot: st.pot, current_bet: st.current_bet,
          my_bet: me.current_bet, my_chips: me.chips,
          legacy_keys: ['game_stage', 'community_cards', 'current_player_id', 'max_raise_to', 'min_raise_to']
                       .filter(k => k in s)};
}'''

BOARD_JS = '''() => {
  const st = currentTableState.state;
  const faces = [...document.querySelectorAll('#communityCards > div > div')]
                .filter(d => !d.textContent.includes('🂠')).map(d => d.innerText.replace(/\\s+/g, ''));
  return {board: st.board.map(c => c.rank + c.suit), faces: faces};
}'''


def test_table_page_runs_on_the_contract_alone(tmp_path):
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    _assert_port_free(PORT)
    log = open(tmp_path / 'server.log', 'w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, os.path.join(HERE, 'serve_contract_only.py')], cwd=str(tmp_path),
                              env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    browser = None
    seen_hole, decision, boards, showdown = [], None, [], []
    try:
        assert _wait_http(BASE + '/'), 'server did not come up'
        assert server.poll() is None, 'our server exited: the answer came from another process'
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--mute-audio'])
            page = browser.new_page()
            page.on('dialog', lambda d: d.dismiss())
            page.goto(BASE + '/')
            page.fill('#nickname', 'contract_smoke')
            page.click('#joinBtn')
            page.wait_for_url('**/lobby', timeout=15000)

            page.click('#createTableBtn')
            page.fill('#tableTitle', 'contract_smoke_room')
            page.click('label:has(#variantPlo)')
            page.click('.bot-increase[data-level="intermediate"]')
            page.click('#createTableForm button[type="submit"]')
            page.wait_for_url('**/table/**', timeout=15000)

            page.wait_for_function('typeof currentTableState !== "undefined" && currentTableState !== null',
                                   timeout=15000)
            assert page.evaluate('currentTableState.variant.name') == 'plo'
            page.wait_for_selector('#startHandBtn:not(.hidden)', timeout=15000)
            page.click('#startHandBtn')
            page.wait_for_function('document.querySelectorAll("#myCards > div").length > 0', timeout=15000)
            seen_hole = _ranks(page, '#myCards')
            hand_no = page.evaluate('currentTableState.state.hand_number')

            deadline = time.time() + 150
            finished = False
            street = None
            while time.time() < deadline:
                street, hn = page.evaluate('[currentTableState.state.street.name, currentTableState.state.hand_number]')
                if hn == hand_no and street in ('finished', 'showdown', 'waiting'):
                    finished = True
                    break
                b = page.evaluate(BOARD_JS)
                if b['board']:
                    boards.append(b)
                if page.is_visible('#actionButtons'):
                    if decision is None:
                        for btn in ('#raiseBtn', '#betBtn'):
                            if page.is_visible(btn):
                                page.click(btn)
                                decision = page.evaluate(DECISION_JS)
                                page.click('#cancelBetBtn')
                                break
                    for btn in ('#checkBtn', '#callBtn'):
                        if page.is_visible(btn):
                            page.click(btn)
                            break
                time.sleep(0.4)
            assert finished, f'hand did not finish; last street {street}'
            page.wait_for_function(f'({SHOWDOWN_JS})().length > 0', timeout=15000)
            showdown = page.evaluate(SHOWDOWN_JS)
            browser.close()
            browser = None
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception as e:
            print(f'browser.close failed: {e}')
        finally:
            _kill_tree(server)
        log.close()

    print(f'\nhole {seen_hole}; decision {decision}; last board {boards[-1] if boards else None}; showdown {showdown}')
    assert len(seen_hole) == 4, seen_hole
    assert decision is not None, 'never reached a bet/raise decision'
    assert decision['legacy_keys'] == [], decision        # the strip works: the page had only the contract
    cb, my_bet = decision['current_bet'], decision['my_bet']
    expected = min(cb + decision['pot'] + (cb - my_bet), decision['my_chips'] + my_bet)
    assert decision['contract_max'] == expected, decision
    assert int(decision['input_max']) == expected, decision
    assert int(decision['slider_max']) == expected, decision
    assert boards and all(b['faces'] == b['board'] for b in boards), boards[-3:]
    assert max(len(b['board']) for b in boards) >= 3, boards[-1]
    assert len(showdown) == 2 and all(n == 4 for n in showdown), showdown
