"""Whether a seat is a bot comes from the stored is_bot flag, never from the nickname (review finding #8).

Before: get_table_players (used to restore tables after a restart) and leave_table guessed from keywords such as
"AI", "CPU", "高手", so a human called "AIden" came back as a bot after a restart, and leaving could close a room
that still had that human in it.
"""
from database import PokerDatabase


def _db(tmp_path):
    return PokerDatabase(str(tmp_path / 'p.db'))


def test_human_with_bot_like_nickname_stays_human(tmp_path):
    db = _db(tmp_path)
    owner = db.create_user('Owner')
    tid = db.create_table('t', owner, max_players=4)
    for nick in ('AIden', '高手小王', 'CPU_fan'):
        uid = db.create_user(nick)
        assert db.join_table(tid, uid)
    rows = {r['nickname']: r['is_bot'] for r in db.get_table_players(tid)}
    assert rows == {'AIden': False, '高手小王': False, 'CPU_fan': False}, rows


def test_stored_bot_flag_is_used(tmp_path):
    db = _db(tmp_path)
    owner = db.create_user('Owner')
    tid = db.create_table('t', owner, max_players=4)
    bot = db.create_user('Plainname')
    assert db.join_table(tid, bot)
    with db.get_connection() as conn:
        conn.execute('UPDATE table_players SET is_bot = 1 WHERE player_id = ?', (bot,))
        conn.commit()
    rows = {r['nickname']: r['is_bot'] for r in db.get_table_players(tid)}
    assert rows == {'Plainname': True}, rows
