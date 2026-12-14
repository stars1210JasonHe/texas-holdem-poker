"""What the browser page does before it opens the game socket (WS5): /api/join with the CSRF token sets the signed
session cookie, and the socket is opened with that cookie. A returning player (page reload, reconnect, server
restart) comes back with the SAME cookie; a different browser has none. Not a pytest file: the socket drivers import it.

Since WS5 a guest name in live use (connected, or seated in an unsettled hand / running tournament) cannot be taken
by a session that is not its own, so a driver that reconnects with a fresh client and only a nickname is a stranger.
"""


def enter(A, nickname, cookie=None):
    """-> (web client, socket client) for `nickname`; `cookie` = the session cookie value from an earlier process."""
    web = A.app.test_client()
    if cookie:
        web.set_cookie('session', cookie)
    me = web.get('/api/me').get_json(silent=True) or {}
    csrf = me.get('csrf', '')
    if cookie:   # a returning browser: the server must still know who it is, or this is a stranger after all
        assert (me.get('user') or {}).get('nickname') == nickname, ('cookie not accepted', nickname, me.get('user'))
    else:
        r = web.post('/api/join', json={'nickname': nickname}, headers={'X-CSRF-Token': csrf})
        assert r.status_code == 200, (nickname, r.status_code, r.get_json(silent=True))
    return web, A.socketio.test_client(A.app, flask_test_client=web)


def cookie_of(web):
    """The session cookie value, to hand to a later process (a restart)."""
    c = web.get_cookie('session')
    return c.value if c else None


class Browsers:
    """One browser per name within a process: the first socket for a name enters through the page (/api/join);
    later sockets for the same name are the same browser coming back (same cookie), as a reload or reconnect is."""

    def __init__(self, A):
        self.A, self.web = A, {}

    def socket(self, nickname):
        if nickname in self.web:
            return self.A.socketio.test_client(self.A.app, flask_test_client=self.web[nickname])
        web, s = enter(self.A, nickname)
        self.web[nickname] = web
        return s
