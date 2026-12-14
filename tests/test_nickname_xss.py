"""Nickname XSS (review finding 2026-12-14).

Before the fix, the Socket.IO register_player handler stored any nickname (only /api/join validated it), and
table.html put nicknames into innerHTML unescaped, so '<img src=x onerror=...>' ran in every other player's page.
Two layers are checked: the server refuses such a nickname, and every player-controlled string that table.html
renders through innerHTML goes through esc().
"""
import json, os, re, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('nick')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_nickname.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[len('RESULT '):])


@pytest.mark.parametrize('case', ['plain', 'chinese'])
def test_normal_nicknames_accepted(result, case):
    assert result[case]['accepted'], result[case]


@pytest.mark.parametrize('case', ['img_onerror', 'quote', 'too_long'])
def test_bad_nicknames_refused_on_socket_path(result, case):
    r = result[case]
    assert not r['accepted'] and r['errors'], r


# Player-controlled values that table.html interpolates into template strings.
PLAYER_VALUE = re.compile(r'\$\{([^{}]*?(?:\.nickname|playerName|log\.text|champion)[^{}]*)\}')
SAFE_LINE = re.compile(r'console\.log|showNotification|addActionLog')  # textContent / stored as text, escaped at render


def test_table_html_escapes_player_strings():
    src = open(os.path.join(REPO, 'templates', 'table.html'), encoding='utf-8').read()
    assert 'function esc(' in src
    unescaped = []
    for no, line in enumerate(src.splitlines(), 1):
        if SAFE_LINE.search(line):
            continue
        for expr in PLAYER_VALUE.findall(line):
            if 'esc(' not in expr:
                unescaped.append((no, expr.strip()))
    # champion is passed to I18N.t(...) rather than interpolated directly
    for no, line in enumerate(src.splitlines(), 1):
        if re.search(r"I18N\.t\([^)]*data\.champion\)", line) and 'esc(data.champion)' not in line:
            unescaped.append((no, 'data.champion'))
    assert not unescaped, unescaped
