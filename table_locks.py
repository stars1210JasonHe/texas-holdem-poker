"""Per-table locks (WS7).

Every code path that reads-then-changes a Table holds that table's lock around the check and the change, so two
events for the same table (two tabs of one player, a player and the bot loop, a delayed removal and a new hand)
cannot both pass a check that only one of them should pass.

Lock order (deadlock rules):
1. A thread holds at most ONE table lock at a time. Work on a second table while holding one runs inside
   `with table_lock(first).released():` (joining or creating a room frees the old seat this way, at the same point
   of the handler as before the lock existed).
2. `_bot_processing_locks` in app.py (one bot loop per table) is only ever taken with blocking=False, so it can be
   taken before or after the table lock without a deadlock: a try that fails returns at once.
3. The table lock is never held across a sleep. The bot "thinking" delay calls TableLock.released(), which gives up
   every level this thread holds, sleeps, and takes them back; the engine re-checks after the delay that the bot is
   still the player to act in the same hand. Every level means the caller's too: a handler that runs the bot loop
   (player_action, a departure, handle_hand_end) is atomic only up to that call, and must re-read the table after
   it rather than rely on what it read before.
4. Emits happen under the lock on purpose. In both async modes an emit only queues the packet (engineio
   Socket.send puts it on the client's queue), so it does not block on the network, and emitting the state
   snapshot inside the lock keeps the broadcasts in the order of the changes they describe.

5. A handler's table id is resolved before the lock is taken and again after; if it changed while waiting (the
   socket joined or left a room meanwhile) the lock of the new id is taken instead.
6. Locks exist only for real tables: the resolvers in app.py return an id only if the table is in memory or in the
   database, so made-up ids sent by a client do not grow the registry.
7. Seating is serialised per PLAYER: create_table and join_table hold that player's lock (player_lock /
   @per_player) for the whole request, from the "seated elsewhere?" check to giving up the old seat, so two tabs
   cannot both pass the check. A player lock is taken FIRST, at handler entry, and never while a table lock is held
   (per_player raises if one is): order player -> table, never table -> player.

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
        def resolved(*args, **kwargs):
            try:
                table_id = resolve(*args, **kwargs)
            except Exception:
                return None
            return table_id if isinstance(table_id, str) and table_id else None

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            table_id = resolved(*args, **kwargs)
            for _ in range(3):                      # rule 5: re-resolve once the lock is held
                if table_id is None:
                    return fn(*args, **kwargs)
                lock = table_lock(table_id)
                lock.acquire()
                again = resolved(*args, **kwargs)
                if again == table_id:
                    try:
                        return fn(*args, **kwargs)
                    finally:
                        lock.release()
                lock.release()
                table_id = again
            if table_id is None:
                return fn(*args, **kwargs)
            with table_lock(table_id):          # still moving after 3 tries: run under the latest id's lock
                return fn(*args, **kwargs)
        return wrapper
    return deco


_player_locks = {}


def player_lock(player_id) -> threading.RLock:
    """The seating lock of one player (rule 7). Only ids of registered players reach here (see app._session_player)."""
    with _registry_lock:
        lock = _player_locks.get(player_id)
        if lock is None:
            lock = _player_locks[player_id] = threading.RLock()
        return lock


def per_player(resolve):
    """Decorator: hold the seating lock of the player `resolve(*args, **kwargs)` names for the whole call (rule 7).
    Must sit OUTSIDE @locked_table. No player id runs the call unlocked (the handler refuses it as before)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            player_id = resolve(*args, **kwargs)
            if not player_id:
                return fn(*args, **kwargs)
            if holding_any():
                raise RuntimeError('player lock taken while holding a table lock (table_locks rule 7)')
            with player_lock(player_id):
                return fn(*args, **kwargs)
        return wrapper
    return deco
