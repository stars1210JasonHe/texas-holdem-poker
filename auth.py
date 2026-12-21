"""Accounts and sessions (WS5).

Two kinds of name (option B):
- An ACCOUNT is a users row with a password. Only a session that logged in to it (the signed Flask session cookie)
  can use it, on the socket or the REST API.
- A name without a password (a guest, or any name from before accounts) is NOT protected: whoever uses the name
  while it is free gets that row and its chips, as before accounts existed. While the name is in live use (a
  connected socket, or a seat in an unsettled hand or a running tournament) another session cannot take it; the
  session that holds it (same cookie) can always come back.
- The cookie carries the user id, the user's session epoch and a nonce for this login. Changing the password or
  logging out everywhere bumps users.session_epoch, which makes every older cookie invalid.
- Passwords: werkzeug.security (scrypt), 8-128 characters.
- SECRET_KEY: POKER_SECRET_KEY (or the older SECRET_KEY), else a key generated once and kept in
  <data dir>/secret_key, so sessions survive a restart.

Settings (environment):
  POKER_REQUIRE_ACCOUNTS   1 = no guests (public servers). Default 0.
  POKER_NAME_CLAIM         how a name used before accounts existed (a users row with no password) gets one:
                           code (default) = with a one-time code an admin prints (python manage.py claim-code NAME);
                           open = whoever sets a password first; off = old names cannot be claimed.
  POKER_COOKIE_SECURE      1 = session cookie only over https. Default 0 (LAN is plain http).
  POKER_LOGIN_MAX_FAILS / POKER_LOGIN_WINDOW_S   rate limit per (ip, name) and per ip (x4). Default 5 / 900.
"""
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque
from functools import wraps

from flask import g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import db_config

PASSWORD_MIN, PASSWORD_MAX = 8, 128
REQUIRE_ACCOUNTS = os.environ.get('POKER_REQUIRE_ACCOUNTS', '0').lower() in ('1', 'true', 'yes')
NAME_CLAIM = os.environ.get('POKER_NAME_CLAIM', 'code').strip().lower()
if NAME_CLAIM not in ('code', 'open', 'off'):
    print(f"⚠️ POKER_NAME_CLAIM={NAME_CLAIM!r} 无效，使用 code")
    NAME_CLAIM = 'code'
COOKIE_SECURE = os.environ.get('POKER_COOKIE_SECURE', '0').lower() in ('1', 'true', 'yes')
CLAIM_CODE_TTL_S = 7 * 24 * 3600


def _int_env(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


LOGIN_MAX_FAILS = _int_env('POKER_LOGIN_MAX_FAILS', 5)
LOGIN_WINDOW_S = _int_env('POKER_LOGIN_WINDOW_S', 900)


# ---------------------------------------------------------------- secret key
def load_secret_key() -> str:
    """POKER_SECRET_KEY (or SECRET_KEY), else the key kept in <data dir>/secret_key (created once)."""
    env = os.environ.get('POKER_SECRET_KEY') or os.environ.get('SECRET_KEY')
    if env:
        return env
    path = os.path.join(db_config.DATA_DIR, 'secret_key')
    try:
        with open(path, encoding='utf-8') as f:
            key = f.read().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_hex(32)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # Written whole under a private name, then linked into place: the key file is never seen half-written (a crash
    # between create and write used to leave an empty file, then '' was used as the key), and the link fails if
    # another process got there first (then theirs is used). Builtin open, not os.fdopen: eventlet patches fdopen
    # into a GreenPipe, which fails on a Windows file (measured: the eventlet server died at start-up).
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        f.write(key)
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise
        except OSError:                         # no hard links here (FAT, some mounts): exclusive create instead
            with open(path, 'x', encoding='utf-8', opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
                f.write(key)
    except FileExistsError:
        with open(path, encoding='utf-8') as f:
            key = f.read().strip()
    finally:
        os.remove(tmp)
    if not key:
        raise RuntimeError(f'{path} is empty: delete it (everyone is logged out) or set POKER_SECRET_KEY')
    return key


def configure(app) -> None:
    app.config['SECRET_KEY'] = load_secret_key()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=COOKIE_SECURE, PERMANENT_SESSION_LIFETIME=30 * 24 * 3600)


# ---------------------------------------------------------------- rate limit
class RateLimiter:
    """Failures per key in a sliding window (in memory; resets on restart)."""

    def __init__(self, max_fails: int, window_s: float, max_keys: int = 10000):
        self.max_fails, self.window_s, self.max_keys = max_fails, window_s, max_keys
        self._fails = {}
        self._lock = threading.Lock()

    def _bound(self, now):
        """Keys are otherwise pruned only when asked about: many distinct keys (addresses, long names) would grow
        the table forever. Sweep expired keys; if still too many, drop the ones whose last failure is oldest."""
        if len(self._fails) <= self.max_keys:
            return
        for k in list(self._fails):
            self._recent(k, now)
        if len(self._fails) > self.max_keys:
            for k in sorted(self._fails, key=lambda k: self._fails[k][-1])[:len(self._fails) - self.max_keys]:
                del self._fails[k]

    def _recent(self, key, now):
        q = self._fails.get(key)
        if q is None:
            return 0
        while q and now - q[0] > self.window_s:
            q.popleft()
        if not q:
            self._fails.pop(key, None)
            return 0
        return len(q)

    def blocked(self, key, now=None) -> bool:
        with self._lock:
            return self._recent(key, now or time.time()) >= self.max_fails

    def fail(self, key, now=None) -> None:
        with self._lock:
            now = now or time.time()
            self._recent(key, now)
            self._fails.setdefault(key, deque()).append(now)
            self._bound(now)


login_limit = RateLimiter(LOGIN_MAX_FAILS, LOGIN_WINDOW_S)
ip_limit = RateLimiter(LOGIN_MAX_FAILS * 4, LOGIN_WINDOW_S)


# How many reverse proxies stand in front of the app (0 = none, the header is ignored: anyone could write it).
TRUSTED_PROXIES = max(0, _int_env('POKER_TRUSTED_PROXIES', 0))


def client_ip() -> str:
    """The address the rate limits count. Behind N trusted proxies: the Nth X-Forwarded-For entry from the right, the
    one the outermost trusted proxy wrote; entries further left come from the client and are not used."""
    if TRUSTED_PROXIES:
        hops = [h.strip() for h in ','.join(request.headers.getlist('X-Forwarded-For')).split(',') if h.strip()]
        if len(hops) >= TRUSTED_PROXIES:
            return hops[-TRUSTED_PROXIES]
    return request.remote_addr or '?'


# ---------------------------------------------------------------- passwords and claim codes
def valid_password(pw) -> bool:
    return isinstance(pw, str) and PASSWORD_MIN <= len(pw) <= PASSWORD_MAX


def hash_password(pw: str) -> str:
    return generate_password_hash(pw)          # werkzeug 3: scrypt


def password_ok(stored_hash, pw) -> bool:
    if not stored_hash or not isinstance(pw, str) or len(pw) > PASSWORD_MAX:
        return False
    return check_password_hash(stored_hash, pw)


def new_claim_code() -> str:
    return secrets.token_urlsafe(9)


def claim_code_digest(code: str) -> str:
    return hashlib.sha256(code.strip().encode('utf-8')).hexdigest()


def claim_allowed(user: dict, code=None, now=None) -> bool:
    """The one place the name-claim rule lives (POKER_NAME_CLAIM; the default may still change).
    user: a users row with no password that this session did not create itself."""
    if NAME_CLAIM == 'off':
        return False
    if NAME_CLAIM == 'open':
        return True
    digest, expires = user.get('claim_code_hash'), user.get('claim_code_expires') or 0
    if not digest or not code or (now or time.time()) > expires:
        return False
    return hmac.compare_digest(digest, claim_code_digest(code))


# ---------------------------------------------------------------- session
def login_session(user: dict) -> None:
    """Start a fresh session for this user (rotation: nothing from the previous session is kept but the language)."""
    keep = {k: session[k] for k in ('lang',) if k in session}
    session.clear()
    session.update(keep)
    session.permanent = True
    session['uid'] = user['id']
    session['ep'] = int(user.get('session_epoch') or 0)
    session['sn'] = secrets.token_urlsafe(12)     # this login; logout disconnects the sockets that carry it
    session['csrf'] = secrets.token_urlsafe(24)
    g.pop('poker_user', None)


def logout_session() -> None:
    session.clear()
    g.pop('poker_user', None)


def current_user(db):
    """The users row of this request's session, or None (no session, unknown user, or an epoch from before a
    password change / log-out-everywhere). Cached per request."""
    if 'poker_user' in g:
        return g.poker_user
    user = None
    uid = session.get('uid')
    if uid:
        row = db.get_user(uid)
        if row and int(row.get('session_epoch') or 0) == session.get('ep'):
            if not (REQUIRE_ACCOUNTS and not row.get('password_hash')):
                user = row
    g.poker_user = user
    return user


def csrf_token() -> str:
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(24)
    return session['csrf']


def csrf_ok() -> bool:
    sent = request.headers.get('X-CSRF-Token') or (request.form.get('csrf_token') if request.form else None)
    want = session.get('csrf')
    return bool(sent) and bool(want) and hmac.compare_digest(sent.encode('utf-8'), want.encode('utf-8'))


def require_user(db, csrf=False):
    """REST decorator: 401 without a valid session; with csrf=True, 403 without the session's CSRF token.
    The handler reads the player from current_user(db), never from the request."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_user(db) is None:
                return jsonify({'success': False, 'message': '请先登录', 'code': 'login_required'}), 401
            if csrf and not csrf_ok():
                return jsonify({'success': False, 'message': '请求无效（CSRF）', 'code': 'csrf'}), 403
            return fn(*args, **kwargs)
        return wrapper
    return deco
