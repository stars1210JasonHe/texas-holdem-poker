"""Where the SQLite files live and how every connection to them is opened (WS12).

Settings (environment):
  POKER_DATA_DIR             directory of the four SQLite files (poker_game.db, game_logs.db, players.db,
                             table_states.db). Resolved to an absolute path once, at import, so a later chdir does
                             not move them. Default: the working directory at start-up (as before).
  POKER_DB_PATH              path of the main database (poker_game.db) alone, overriding POKER_DATA_DIR for it.
  POKER_DB_BUSY_TIMEOUT      seconds a connection waits for a lock before "database is locked" (default 30;
                             sqlite3's default was 5).
  POKER_BACKUP_DIR           where daily backups go (default <data dir>/backups).
  POKER_BACKUP_INTERVAL_H    hours between backups (default 24; 0 = no backups).
  POKER_BACKUP_KEEP          backups kept per database file (default 7).

Every file is switched to WAL on first open (persistent in the file): readers no longer block writers, so a backup
or a DB browser holding a read open does not make the game's writes fail.
"""
import os
import sqlite3
import threading
import time
from datetime import datetime


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


DATA_DIR = os.path.abspath(os.environ.get('POKER_DATA_DIR') or os.getcwd())
BUSY_TIMEOUT_S = _env_float('POKER_DB_BUSY_TIMEOUT', 30)
BACKUP_DIR = os.path.abspath(os.environ.get('POKER_BACKUP_DIR') or os.path.join(DATA_DIR, 'backups'))
BACKUP_INTERVAL_H = _env_float('POKER_BACKUP_INTERVAL_H', 24)
BACKUP_KEEP = max(1, int(_env_float('POKER_BACKUP_KEEP', 7)))

_registry_lock = threading.Lock()
_write_locks = {}
_known_files = []          # every database file opened through prepare(), for backups


def data_path(filename: str) -> str:
    """Absolute path of one of the SQLite files."""
    if filename == 'poker_game.db' and os.environ.get('POKER_DB_PATH'):
        return os.path.abspath(os.environ['POKER_DB_PATH'])
    return os.path.join(DATA_DIR, filename)


def connect(path: str) -> sqlite3.Connection:
    """A connection with the configured busy timeout (the one way this code opens a database)."""
    return sqlite3.connect(path, timeout=BUSY_TIMEOUT_S)


def write_lock(path: str) -> threading.Lock:
    """One lock per database file, shared by every object that writes to it (two PokerDatabase instances on the
    same file share it too)."""
    key = os.path.normcase(os.path.abspath(path))
    with _registry_lock:
        lock = _write_locks.get(key)
        if lock is None:
            lock = _write_locks[key] = threading.Lock()
        return lock


def prepare(path: str) -> str:
    """Create the directory, switch the file to WAL, and remember it for backups. Returns the journal mode."""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = connect(path)
    try:
        mode = conn.execute('PRAGMA journal_mode=WAL').fetchone()[0]
    finally:
        conn.close()
    with _registry_lock:
        if path not in _known_files:
            _known_files.append(path)
    return mode


def known_files():
    with _registry_lock:
        return list(_known_files)


def backup_all(dest_dir: str = None, keep: int = None, now: datetime = None) -> list:
    """Copy every known database with the SQLite online backup API (a consistent copy while the game writes) to
    <dest_dir>/<name>-YYYYMMDD-HHMMSS.db, then keep the newest `keep` copies per file. Returns the new paths."""
    dest_dir = os.path.abspath(dest_dir or BACKUP_DIR)
    keep = keep or BACKUP_KEEP
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    os.makedirs(dest_dir, exist_ok=True)
    for f in os.listdir(dest_dir):              # copies a crash left half-written
        if f.endswith('.db.part'):
            try:
                os.remove(os.path.join(dest_dir, f))
            except OSError:
                pass
    made = []
    for src_path in known_files():
        if not os.path.exists(src_path):
            continue
        stem = os.path.splitext(os.path.basename(src_path))[0]
        final = os.path.join(dest_dir, f'{stem}-{stamp}.db')
        tmp = final + '.part'
        try:                                    # one file failing does not stop the others
            src = connect(src_path)
            try:
                dst = sqlite3.connect(tmp)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            os.replace(tmp, final)
        except Exception as e:
            print(f"❌ 备份失败 {src_path}: {e}")
            try:
                os.remove(tmp)
            except OSError:
                pass
            continue
        made.append(final)
        old = sorted(f for f in os.listdir(dest_dir)
                     if f.startswith(stem + '-') and f.endswith('.db') and f[len(stem) + 1:-3].replace('-', '').isdigit())
        for f in old[:-keep]:
            try:
                os.remove(os.path.join(dest_dir, f))
            except OSError as e:
                print(f"⚠️ 删除旧备份失败 {f}: {e}")
    return made


def backup_due(dest_dir: str = None, interval_h: float = None, now: float = None) -> bool:
    """True when backups are on and the newest backup in dest_dir is older than the interval (or there is none)."""
    interval_h = BACKUP_INTERVAL_H if interval_h is None else interval_h
    if interval_h <= 0:
        return False
    dest_dir = os.path.abspath(dest_dir or BACKUP_DIR)
    try:
        newest = max((os.path.getmtime(os.path.join(dest_dir, f)) for f in os.listdir(dest_dir)
                      if f.endswith('.db')), default=None)
    except FileNotFoundError:
        newest = None
    return newest is None or (now or time.time()) - newest >= interval_h * 3600


def maybe_backup() -> list:
    """Called from the maintenance loop: back up when one is due. Never raises (a failed backup is logged)."""
    try:
        if backup_due():
            made = backup_all()
            print(f"💾 数据库备份完成: {len(made)} 个文件 -> {BACKUP_DIR}")
            return made
    except Exception as e:
        print(f"❌ 数据库备份失败: {e}")
    return []
