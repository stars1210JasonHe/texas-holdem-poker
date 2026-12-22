"""A server restart in the middle of a hand, seen by two people. In a file of its own because it starts and stops its own server on the
port that the shared `server` fixture uses in the other files."""
import os, subprocess, sys, tempfile, time

from test_browser_layout import PORT, REPO, _port_open, browser, pytestmark   # noqa: F401
from test_browser_people import MONEY, SHOWN, finish_hand, first_act, ready, two_seated


def test_server_restart_in_mid_hand(browser):
    """The hand that was cut off is void (README); both people come back to the table without touching anything and can play on."""
    assert not _port_open(PORT), f'port {PORT} in use'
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
