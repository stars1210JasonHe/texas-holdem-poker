"""Concurrent-write stress on the SQLite files, counting "database is locked" (WS12 control).

Two loads, run together for DURATION seconds:
- in-process: WRITERS threads write through the DB layer (users, seats, table checkpoints) and through the game
  logger, while READERS threads read the lobby list and seat lists;
- another process: a reader that holds a read transaction open on poker_game.db for HOLD seconds, again and again
  (what a backup tool, an admin script or a DB browser does). In rollback-journal mode a writer cannot commit while
  a reader holds the file, and gives up after the connection timeout; in WAL mode readers do not block writers.

Run in a temp cwd (the DB files are created in the cwd unless POKER_DATA_DIR says otherwise).
usage: python tests/stress_db.py [duration_s] [hold_s]   -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sqlite3, subprocess, sys, threading, time, traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 20
HOLD = float(sys.argv[2]) if len(sys.argv) > 2 else 7
WRITERS, READERS = 6, 3

if len(sys.argv) > 3 and sys.argv[3] == '--hold-reader':
    # child process: hold a read transaction on the main DB, repeatedly, until killed
    path = sys.argv[4]
    while True:
        try:
            c = sqlite3.connect(path, timeout=30)
            c.execute('BEGIN')
            c.execute('SELECT COUNT(*) FROM users').fetchone()     # takes the shared lock (rollback mode)
            print('HOLDING', flush=True)
            time.sleep(HOLD)
            c.rollback()
            c.close()
        except Exception as e:
            print('HOLD-ERR', e, flush=True)
        time.sleep(0.2)

with contextlib.redirect_stdout(io.StringIO()):
    from database import db
    from game_logger import log_table_created

counts = {'writes_ok': 0, 'reads_ok': 0, 'locked': 0, 'other_errors': 0}
samples = []
mu = threading.Lock()
stop = time.monotonic() + DURATION


def tally(key, err=None):
    with mu:
        counts[key] += 1
        if err is not None and len(samples) < 5:
            samples.append(f'{type(err).__name__}: {err}')


def classify(e):
    tally('locked' if 'database is locked' in str(e) else 'other_errors', e)


def writer(n):
    i, uid, tid = 0, None, None
    while time.monotonic() < stop:
        i += 1
        try:
            if uid is None:
                uid = db.create_user(f'stress{n}')
            if tid is None:
                tid = db.create_table(f'stress table {n}', uid)
            db.update_user_activity(uid)
            db.join_table(tid, uid)
            db.save_table_checkpoint(tid, [(uid, 1000 + i)], None)
            db.leave_table(tid, uid)
            log_table_created(f"{tid}-{i}", f"t{i}", 1, 0)
            tally('writes_ok')
        except Exception as e:
            classify(e)


def reader():
    while time.monotonic() < stop:
        try:
            db.get_all_active_tables()
            db.get_user_by_nickname('stress0')
            tally('reads_ok')
        except Exception as e:
            classify(e)


main_db = os.path.abspath(db.db_path)
holder = subprocess.Popen([sys.executable, os.path.abspath(__file__), str(DURATION), str(HOLD), '--hold-reader',
                           main_db], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
                          errors='replace')
first = holder.stdout.readline().strip()      # wait until the reader really holds the file
threads = [threading.Thread(target=writer, args=(n,)) for n in range(WRITERS)] + \
          [threading.Thread(target=reader) for _ in range(READERS)]
try:
    # stdout redirected once for all threads: a redirect per thread swaps the process-wide sys.stdout out of order
    with contextlib.redirect_stdout(io.StringIO()):
        for t in threads:
            t.start()
        for t in threads:
            t.join(DURATION + 120)
finally:
    holder.kill()
    holder.wait(10)

journal = sqlite3.connect(main_db).execute('PRAGMA journal_mode').fetchone()[0]
print('RESULT ' + json.dumps({'duration_s': DURATION, 'hold_s': HOLD, 'holder_first_line': first,
                              'journal_mode': journal, **counts, 'samples': samples}, ensure_ascii=False),
      file=sys.__stdout__, flush=True)
