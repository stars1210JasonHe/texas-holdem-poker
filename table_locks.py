"""Per-table locks (WS7).

Every code path that reads-then-changes a Table holds that table's lock around the check and the change, so two
events for the same table (two tabs of one player, a player and the bot loop, a delayed removal and a new hand)
cannot both pass a check that only one of them should pass.

Lock order (deadlock rules):
1. A thread holds at most ONE table lock at a time. Work on a second table while holding one is deferred with
   defer_until_unlocked() and runs after the last table lock this thread holds is released (joining or creating a
   room frees the old seat this way).
2. `_bot_processing_locks` in app.py (one bot loop per table) is only ever taken with blocking=False, so it can be
   taken before or after the table lock without a deadlock: a try that fails returns at once.
3. The table lock is never held across a sleep. The bot "thinking" delay calls TableLock.released(), which gives up
   every level this thread holds, sleeps, and takes them back; the engine re-checks that the bot is still the player
   to act after the delay.
4. Emits happen under the lock on purpose. In both async modes an emit only queues the packet (engineio
   Socket.send puts it on the client's queue), so it does not block on the network, and emitting the state
   snapshot inside the lock keeps the broadcasts in the order of the changes they describe.

Works in both async modes: under eventlet, threading is monkey-patched before this module is imported, so the
underlying Lock is a green lock and get_ident() names the green thread.
"""
import contextlib
import functools
import threading


class TableLock:
    """Re-entrant lock that can be fully released for a wait and taken back at the same depth."""

    def __init__(self):
        self._lock = threading.Lock()
        self._owner = None
        self._count = 0

    def acquire(self):
        me = threading.get_ident()
        if self._owner == me:
            self._count += 1
            return True
        self._lock.acquire()
        self._owner, self._count = me, 1
        _held().append(self)
        return True

    def release(self):
        if self._owner != threading.get_ident():
            raise RuntimeError('release of a table lock this thread does not hold')
        self._count -= 1
        if self._count == 0:
            self._owner = None
            held = _held()
            held.remove(self)
            self._lock.release()
            if not held:
                _run_deferred()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False

    def held_by_me(self) -> bool:
        return self._owner == threading.get_ident()

    @contextlib.contextmanager
    def released(self):
        """Give up every level this thread holds for the duration of the block (a sleep), then take them back."""
        if not self.held_by_me():
            yield
            return
        depth = self._count
        self._owner, self._count = None, 0
        _held().remove(self)
        self._lock.release()
        try:
            yield
        finally:
            self._lock.acquire()
            self._owner, self._count = threading.get_ident(), depth
            _held().append(self)


_local = threading.local()
_registry_lock = threading.Lock()
_locks = {}


def _held():
    if not hasattr(_local, 'held'):
        _local.held = []
    return _local.held


def _run_deferred():
    calls = getattr(_local, 'deferred', None)
    while calls:
        fn, args, kwargs = calls.pop(0)
        try:
            fn(*args, **kwargs)
        except Exception as e:      # a deferred clean-up must not turn the finished handler into a failure
            print(f"❌ deferred {getattr(fn, '__name__', fn)} failed: {e}")


def table_lock(table_id) -> TableLock:
    """The lock of one table id. It exists before the table does (restoring a room from the database is guarded
    too) and is kept after the table is removed, so a thread already waiting on it never holds a stale object."""
    with _registry_lock:
        lock = _locks.get(table_id)
        if lock is None:
            lock = _locks[table_id] = TableLock()
        return lock


def holding_any() -> bool:
    return bool(_held())


def defer_until_unlocked(fn, *args, **kwargs) -> None:
    """Run fn now if this thread holds no table lock, else right after it releases the last one (rule 1)."""
    if not holding_any():
        fn(*args, **kwargs)
        return
    if not hasattr(_local, 'deferred'):
        _local.deferred = []
    _local.deferred.append((fn, args, kwargs))


def sleep_unlocked(table_id, seconds, sleep=None) -> None:
    """Sleep without holding this table's lock (rule 3). `sleep` defaults to time.sleep looked up at call time,
    so tests that shorten time.sleep shorten this too."""
    import time
    with table_lock(table_id).released():
        (sleep or time.sleep)(seconds)


def locked_table(resolve):
    """Decorator: hold the lock of the table `resolve(*args, **kwargs)` names for the whole call. No table id
    (missing or bad input) runs the call unlocked; the handler then refuses the request as it did before."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                table_id = resolve(*args, **kwargs)
            except Exception:
                table_id = None
            if not isinstance(table_id, str) or not table_id:
                return fn(*args, **kwargs)
            with table_lock(table_id):
                return fn(*args, **kwargs)
        return wrapper
    return deco
