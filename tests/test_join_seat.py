"""An invalid seat in join_table is refused and leaves no database row (review finding #5)."""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('seat')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_seat.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[len('RESULT '):])


@pytest.mark.parametrize('case', ['99', 'minus1', 'string', 'bool'])
def test_invalid_seat_refused_without_ghost_row(result, case):
    r = result[case]
    assert not r['joined'] and r['errors'] and r['db_rows'] == 0 and not r['in_memory'], r


def test_valid_seat_still_works(result):
    r = result['valid_seat']
    assert r['joined'] and r['db_rows'] == 1, r
