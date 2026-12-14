"""Undoing a failed join deletes exactly that seat and never closes the room (second review round, F1).
leave_table closes the room and deletes every seat when no human is left, which is right for a real departure
but wrong for undoing a half-done join."""
from database import PokerDatabase


def test_remove_seat_deletes_one_row_and_keeps_the_room(tmp_path):
    db = PokerDatabase(str(tmp_path / 'p.db'))
    owner = db.create_user('Owner')
    tid = db.create_table('t', owner, max_players=4)
    bot = db.create_user('SomeBot')
    assert db.join_table(tid, bot)
    with db.get_connection() as conn:
        conn.execute('UPDATE table_players SET is_bot = 1 WHERE player_id = ?', (bot,))
        conn.commit()
    joiner = db.create_user('Joiner')
    assert db.join_table(tid, joiner)
    db.remove_seat(tid, joiner)
    left = {r['nickname'] for r in db.get_table_players(tid)}
    assert left == {'SomeBot'}, left
    assert db.get_table(tid)['is_active'], db.get_table(tid)
