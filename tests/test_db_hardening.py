"""WS12: SQLite hardening.

- Concurrent writes while another process holds a read open (tests/stress_db.py): measured at c10646b's DB code
  (20 s, 7 s holder): 9 "database is locked", 6 write cycles, journal mode 'delete'. Required now: 0 locked, WAL.
- Data directory resolved to an absolute path once (a later chdir does not move the files).
- Schema version + migrations: fresh file, pre-versioning file, failing migration rolled back, newer file refused.
- Backups through the SQLite backup API, with retention and the due check.
- app.py writes nothing to SQLite itself: every write goes through the DB layer (database.py), under its lock.
"""
import json, os, re, sqlite3, subprocess, sys, tempfile, textwrap, threading, time
from datetime import datetime, timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PY_ENV = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')


def run_py(code, cwd, env=None, timeout=300):
    r = subprocess.run([sys.executable, '-c', textwrap.dedent(code)], cwd=cwd, env=dict(PY_ENV, **(env or {})),
                       capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stdout or "")[-1500:]}\n{(r.stderr or "")[-2500:]}'
    return json.loads(lines[-1][len('RESULT '):])


def test_no_locked_errors_while_another_process_reads():
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'stress_db.py'), '12', '6'], cwd=cwd, env=PY_ENV,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=600)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stdout or "")[-1500:]}\n{(r.stderr or "")[-2500:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert out['holder_first_line'] == 'HOLDING', out          # control: the other process really held a read
    assert out['journal_mode'] == 'wal', out
    assert out['locked'] == 0 and out['other_errors'] == 0, out
    assert out['writes_ok'] >= 50 and out['reads_ok'] >= 50, out  # writes were not just stalled for the run


def test_data_dir_is_absolute_and_fixed_at_start(tmp_path):
    start, other = tmp_path / 'start', tmp_path / 'elsewhere'
    start.mkdir(), other.mkdir()
    out = run_py(f'''
        import json, os, sys
        sys.path.insert(0, {REPO!r})
        import database, game_logger, player_persistence, table_state_manager
        first = database.db.db_path
        os.chdir({str(other)!r})
        database.db.create_user('Moved')            # a write after the chdir
        print('RESULT ' + json.dumps({{'path': first, 'abs': os.path.isabs(first)}}))
    ''', cwd=str(start), env={'POKER_DATA_DIR': 'data'})
    assert out['abs'], out
    assert os.path.normcase(out['path']) == os.path.normcase(str(start / 'data' / 'poker_game.db')), out
    for name in ('poker_game.db', 'game_logs.db', 'players.db', 'table_states.db'):
        assert (start / 'data' / name).exists(), name
    assert not list(other.glob('*.db')), 'a write after chdir created a file in the new cwd'
    rows = sqlite3.connect(start / 'data' / 'poker_game.db').execute(
        "SELECT COUNT(*) FROM users WHERE nickname='Moved'").fetchone()[0]
    assert rows == 1


@pytest.fixture
def database_module(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)          # the module-level db of database.py lands here if this is the first import
    import database
    return database


def test_fresh_file_gets_latest_version(database_module, tmp_path):
    path = str(tmp_path / 'fresh.db')
    database_module.PokerDatabase(path)
    c = sqlite3.connect(path)
    assert c.execute('PRAGMA user_version').fetchone()[0] == database_module.SCHEMA_VERSION
    assert c.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
    cols = [r[1] for r in c.execute('PRAGMA table_info(tables)')]
    assert 'variant' in cols and 'tournament_state' in cols


def test_unversioned_file_is_upgraded_in_place(database_module, tmp_path):
    path = str(tmp_path / 'old.db')
    c = sqlite3.connect(path)
    c.executescript('''
        CREATE TABLE users (id TEXT PRIMARY KEY, nickname TEXT NOT NULL, chips INTEGER DEFAULT 1000,
            games_played INTEGER DEFAULT 0, games_won INTEGER DEFAULT 0, total_winnings INTEGER DEFAULT 0,
            created_at REAL NOT NULL, last_active REAL NOT NULL);
        CREATE TABLE tables (id TEXT PRIMARY KEY, title TEXT NOT NULL, small_blind INTEGER NOT NULL,
            big_blind INTEGER NOT NULL, max_players INTEGER NOT NULL, initial_chips INTEGER NOT NULL,
            game_mode TEXT NOT NULL DEFAULT 'blinds', ante_percentage REAL DEFAULT 0.02,
            game_stage TEXT NOT NULL DEFAULT 'waiting', hand_number INTEGER DEFAULT 0, pot INTEGER DEFAULT 0,
            current_bet INTEGER DEFAULT 0, current_player_id TEXT, community_cards TEXT DEFAULT '[]',
            created_by TEXT NOT NULL, created_at REAL NOT NULL, last_activity REAL NOT NULL,
            is_active BOOLEAN DEFAULT 1);
        INSERT INTO users VALUES ('u1', 'Alice', 1234, 0, 0, 0, 1.0, 1.0);
    ''')
    c.commit()
    c.close()
    database_module.PokerDatabase(path)
    c = sqlite3.connect(path)
    assert c.execute('PRAGMA user_version').fetchone()[0] == database_module.SCHEMA_VERSION
    assert c.execute("SELECT chips FROM users WHERE id='u1'").fetchone()[0] == 1234      # data kept
    cols = [r[1] for r in c.execute('PRAGMA table_info(tables)')]
    assert 'variant' in cols and 'tournament_state' in cols
    assert c.execute("SELECT name FROM sqlite_master WHERE name='table_players'").fetchone()


def test_failed_migration_leaves_the_file_unchanged(database_module, tmp_path):
    path = str(tmp_path / 'm.db')
    database_module.PokerDatabase(path)                       # at the latest version

    def broken(cursor):
        cursor.execute('ALTER TABLE users ADD COLUMN half_done TEXT')
        raise RuntimeError('migration failed halfway')
    nxt = database_module.SCHEMA_VERSION + 1
    with pytest.raises(RuntimeError, match='halfway'):
        database_module.PokerDatabase(path, migrations=database_module.MIGRATIONS + [(nxt, broken)])
    c = sqlite3.connect(path)
    assert c.execute('PRAGMA user_version').fetchone()[0] == database_module.SCHEMA_VERSION
    assert 'half_done' not in [r[1] for r in c.execute('PRAGMA table_info(users)')]

    def good(cursor):
        cursor.execute('ALTER TABLE users ADD COLUMN extra TEXT')
    database_module.PokerDatabase(path, migrations=database_module.MIGRATIONS + [(nxt, good)])
    c = sqlite3.connect(path)
    assert c.execute('PRAGMA user_version').fetchone()[0] == nxt
    assert 'extra' in [r[1] for r in c.execute('PRAGMA table_info(users)')]
    database_module.PokerDatabase(path, migrations=database_module.MIGRATIONS + [(nxt, good)])   # no-op rerun


def test_newer_file_is_refused(database_module, tmp_path):
    path = str(tmp_path / 'new.db')
    database_module.PokerDatabase(path)
    c = sqlite3.connect(path)
    c.execute('PRAGMA user_version = 99')
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match='newer than this code'):
        database_module.PokerDatabase(path)


def test_instances_on_one_file_share_the_write_lock(database_module, tmp_path):
    path = str(tmp_path / 'shared.db')
    a, b = database_module.PokerDatabase(path), database_module.PokerDatabase(path)
    assert a.lock is b.lock
    assert database_module.PokerDatabase(str(tmp_path / 'other.db')).lock is not a.lock


def test_backup_is_consistent_while_writing_and_keeps_n(database_module, tmp_path):
    import db_config
    path = str(tmp_path / 'live.db')
    live = database_module.PokerDatabase(path)
    stop = threading.Event()

    def write():
        i = 0
        while not stop.is_set():
            i += 1
            live.create_user(f'w{i}')
    t = threading.Thread(target=write)
    t.start()
    try:
        time.sleep(0.3)
        dest = tmp_path / 'bk'
        base = datetime(2026, 12, 14, 3, 0, 0)
        made = []
        for k in range(3):
            made += db_config.backup_all(str(dest), keep=2, now=base + timedelta(days=k))
    finally:
        stop.set()
        t.join(10)
    mine = sorted(p for p in os.listdir(dest) if p.startswith('live-'))
    assert mine == ['live-20261215-030000.db', 'live-20261216-030000.db'], mine     # newest 2 kept
    c = sqlite3.connect(dest / mine[-1])
    assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert c.execute('SELECT COUNT(*) FROM users').fetchone()[0] > 0
    assert not list(dest.glob('*.part'))


def test_backup_due(tmp_path):
    import db_config
    d = tmp_path / 'bk'
    assert db_config.backup_due(str(d), interval_h=24)                  # no backup yet
    d.mkdir()
    f = d / 'x-20261214-030000.db'
    f.write_bytes(b'')
    assert not db_config.backup_due(str(d), interval_h=24)              # one just made
    assert db_config.backup_due(str(d), interval_h=24, now=time.time() + 25 * 3600)
    assert not db_config.backup_due(str(d), interval_h=0)               # 0 = off


WRITE_SQL = re.compile(r"""['"]\s*(INSERT|UPDATE|DELETE|REPLACE|ALTER|CREATE|DROP)\b|PRAGMA\s+optimize""", re.I)


def test_app_writes_only_through_the_db_layer():
    src = open(os.path.join(REPO, 'app.py'), encoding='utf-8').read()
    # control: the pattern finds the direct writes app.py had at c10646b
    assert WRITE_SQL.search("cursor.execute('''\n    INSERT OR IGNORE INTO users")
    assert WRITE_SQL.search("cursor.execute('PRAGMA optimize')")
    hits = [m.group(0) for m in WRITE_SQL.finditer(src)]
    assert hits == [], hits


def test_one_failing_file_does_not_stop_the_other_backups(tmp_path, monkeypatch):
    import db_config
    good, bad = tmp_path / 'good.db', tmp_path / 'bad.db'
    for p in (bad, good):
        c = sqlite3.connect(p)
        c.execute('CREATE TABLE t (x)')
        c.commit()
        c.close()
    dest = tmp_path / 'bk'
    dest.mkdir()
    (dest / 'old-20261201-000000.db.part').write_bytes(b'left by a crash')
    monkeypatch.setattr(db_config, 'known_files', lambda: [str(bad), str(good)])
    real = db_config.connect

    def connect(path, *a, **k):
        if os.path.basename(path) == 'bad.db':
            raise sqlite3.OperationalError('disk I/O error')
        return real(path, *a, **k)
    monkeypatch.setattr(db_config, 'connect', connect)
    made = db_config.backup_all(str(dest), keep=2, now=datetime(2026, 12, 14, 3, 0, 0))
    assert [os.path.basename(m) for m in made] == ['good-20261214-030000.db'], made
    assert not list(dest.glob('*.part')), list(dest.glob('*'))
