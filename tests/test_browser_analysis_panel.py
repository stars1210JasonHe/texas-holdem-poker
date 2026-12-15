"""Browser smoke: the hand-analysis panel shows correct numbers in a Short Deck, a PLO and a Hold'em room.

One server (POKER_ASYNC_MODE=threading) on a free port that is not 8888, run from a temp dir; headless Chromium with
--mute-audio. Per variant: create the room through the lobby with one bot, play check/call until it is my turn on
the flop or later, then read the panel together with the hole cards and board it was computed from, and require:
  - the win rate shown is in [0, 100] and equals, to the 0.1 shown, the exact share from this repo's Python
    settlement evaluator over every opponent hand (tests/hand_analysis_ref.engine_counts);
  - the opponent-combination count shown is C(unseen, 2) for Short Deck (36-card deck) and C(unseen, 4) for PLO;
  - Short Deck shows a best-board-hand line; PLO shows the 2+3 rule line instead.
  - exact showdown equity (docs/EXPECTED_EQUITY.md): Short Deck and Hold'em show it, equal to the 0.1 shown to the
    Python exact enumeration (tests/equity_ref.py), with outs on the flop/turn when a hand beats me now; PLO shows
    the note that it is not computed.
Browser and server are closed/killed at the end, pass or fail. Needs network for the CDN scripts the templates load.
"""
import math
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

import equity_ref
from hand_analysis_ref import engine_counts, from_js

if os.environ.get('SKIP_BROWSER') == '1':
    pytest.skip('SKIP_BROWSER=1', allow_module_level=True)
playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

SNAPSHOT_JS = '''() => ({
    strength: document.getElementById('analysisMyStrength').innerText,
    boardLine: document.getElementById('analysisBoardBest').innerText,
    dist: document.getElementById('analysisOppDist').innerText,
    equity: document.getElementById('analysisEquity').innerText,
    equityMs: document.getElementById('analysisEquity').dataset.ms,
    hole: myHoleCards, board: currentTableState.community_cards, stage: currentTableState.game_stage,
    hand: currentTableState.hand_number})'''


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    assert port != 8888
    return port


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



def _panel_reading(page, variant, base):
    """Create a room, play until the panel has numbers on my turn after the flop; return the snapshot."""
    page.goto(base + '/')
    page.fill('#nickname', f'{variant}_panel')
    page.click('#joinBtn')
    page.wait_for_url('**/lobby', timeout=15000)
    page.click('#createTableBtn')
    page.fill('#tableTitle', f'{variant}_panel_room')
    page.click({'short_deck': 'label:has(#variantShortDeck)', 'plo': 'label:has(#variantPlo)',
                'nlhe': 'label:has(#variantNlhe)'}[variant])
    page.click('.bot-increase[data-level="intermediate"]')
    page.click('#createTableForm button[type="submit"]')
    page.wait_for_url('**/table/**', timeout=15000)
    page.wait_for_function('typeof currentTableState !== "undefined" && currentTableState !== null', timeout=15000)
    assert page.evaluate('currentTableState.variant.name') == variant

    deadline = time.time() + 240
    last = {}
    while time.time() < deadline:
        last = page.evaluate('''() => ({stage: currentTableState.game_stage, hand: currentTableState.hand_number,
            game_over: currentTableState.game_over, cur: currentTableState.current_player_id,
            chips: currentTableState.players.map(p => [p.nickname, p.chips, p.status])})''')
        last['start_visible'] = page.is_visible('#startHandBtn')
        last['vote_visible'] = page.is_visible('#voteNextRoundBtn')
        last['my_turn'] = page.is_visible('#actionButtons')
        modal_ok = 'div.fixed.inset-0.z-50 button'   # the end-of-hand result popup covers the table until closed
        if page.locator(modal_ok).count() and page.locator(modal_ok).first.is_visible():
            page.locator(modal_ok).first.click()
            time.sleep(0.3)
            continue
        if page.is_visible('#startHandBtn'):
            page.click('#startHandBtn')
            time.sleep(1.0)
            continue
        # after a hand that ended before the flop (the bot folded), the next hand starts by vote
        if page.is_visible('#voteNextRoundBtn') and page.is_enabled('#voteNextRoundBtn'):
            page.click('#voteNextRoundBtn')
            time.sleep(1.0)
            continue
        snap = page.evaluate(SNAPSHOT_JS)
        my_turn = page.is_visible('#actionButtons')
        equity_ready = variant == 'plo' or ('%' in snap['equity'] and snap['equityMs'])
        if my_turn and len(snap['board'] or []) >= 3 and snap['hole'] and '%' in snap['strength'] and equity_ready:
            time.sleep(0.8)                      # panel debounce (150 ms) + compute; then read again, must be stable
            again = page.evaluate(SNAPSHOT_JS)
            if again == snap:
                # the room's Short Deck hand order (a room option): the reference must rank hands the same way
                snap['straight_beats_trips'] = page.evaluate('!!currentTableState.variant.straight_beats_trips')
                return snap
            continue
        if my_turn and last.get('hand') == 1 and page.is_visible('#foldBtn'):
            page.click('#foldBtn')            # end hand 1 at once: every run then starts hand 2 by vote
            time.sleep(0.4)
            continue
        if my_turn:
            for btn in ('#checkBtn', '#callBtn'):
                if page.is_visible(btn):
                    page.click(btn)
                    break
        time.sleep(0.4)
    snap = page.evaluate(SNAPSHOT_JS)
    raise AssertionError(f'{variant}: never saw the panel on my turn after the flop; last state {last}; '
                         f'panel {snap}')


def _check(variant, snap):
    hole, board = from_js(snap['hole']), from_js(snap['board'])
    m = re.search(r'([\d.]+)%', snap['strength'])
    assert m, snap['strength']
    shown = float(m.group(1))
    assert 0.0 <= shown <= 100.0
    wins, ties, total = engine_counts(variant, hole, board,
                                      straight_beats_trips=bool(snap.get('straight_beats_trips')))
    exact = 100.0 * wins / total
    assert abs(shown - exact) <= 0.05 + 1e-9, (variant, hole, board, shown, exact)
    unseen = (36 if variant == 'short_deck' else 52) - len(hole) - len(board)
    combos = math.comb(unseen, 4 if variant == 'plo' else 2)
    assert total == combos
    assert re.search(rf'\b{combos}\b', snap['dist']), (combos, snap['dist'])
    out = {'hole': hole, 'board': board, 'shown': shown, 'exact': round(exact, 3), 'combos': combos}
    if variant != 'plo':
        assert snap['boardLine'].strip() and ('after the flop' not in snap['boardLine']
                                              and '翻牌后' not in snap['boardLine']), snap['boardLine']
        if variant == 'short_deck':
            assert not [c for c in hole + board if c[0] in '2345'], (hole, board)
        sbt = bool(snap.get('straight_beats_trips'))
        win, tie, lose = equity_ref.exact_counts(variant, hole, board, sbt)
        eq = 100.0 * (win + tie / 2) / (win + tie + lose)
        m = re.search(r'([\d.]+)%', snap['equity'])
        assert m, snap['equity']
        assert abs(float(m.group(1)) - eq) <= 0.05 + 1e-9, (variant, hole, board, snap['equity'], eq)
        out.update(equity_shown=snap['equity'], equity_exact=round(eq, 3), equity_ms=snap['equityMs'])
        if len(board) < 5:
            behind, total = equity_ref.outs_counts(variant, hole, board, sbt)
            if behind:
                m = re.search(r'([\d.]+) 张 outs，下一张 ([\d.]+)%', snap['equity'])
                assert m, snap['equity']
                assert abs(float(m.group(1)) - total / behind) <= 0.05 + 1e-9, (snap['equity'], behind, total)
                cards_left = unseen - 2
                assert abs(float(m.group(2)) - 100.0 * total / (behind * cards_left)) <= 0.05 + 1e-9
            else:
                assert '没有对手手牌领先' in snap['equity'], snap['equity']
            out['outs_exact'] = (behind, total)
    else:
        assert '2' in snap['boardLine'] and '3' in snap['boardLine'], snap['boardLine']
        assert len(hole) == 4
        assert '奥马哈不计算精确摊牌胜率' in snap['equity'], snap['equity']
    return out


def test_analysis_panel_in_short_deck_plo_and_holdem_rooms(tmp_path):
    port = _free_port()
    base = f'http://127.0.0.1:{port}'
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(port), POKER_HOST='127.0.0.1',
               POKER_ALLOW_WERKZEUG='1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    _assert_port_free(port)
    log = open(tmp_path / 'server.log', 'w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=str(tmp_path), env=env,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    browser = None
    seen = {}
    try:
        assert _wait_http(base + '/'), 'server did not come up'
        assert server.poll() is None, 'our server exited: the answer came from another process'
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--mute-audio'])
            for variant in ('short_deck', 'plo', 'nlhe'):
                ctx = browser.new_context()
                page = ctx.new_page()
                page.on('dialog', lambda d: d.dismiss())
                seen[variant] = _check(variant, _panel_reading(page, variant, base))
                ctx.close()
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
    print('\npanel readings:', seen)
    assert set(seen) == {'short_deck', 'plo', 'nlhe'}
