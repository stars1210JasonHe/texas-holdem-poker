"""An existing poker_game.db created by an older schema is migrated in place (columns added), never recreated.

OLD_SCHEMA is the users/tables/table_players DDL as database.py created it before the `variant` column existed
(copied from database.py at 3b3cc50, where `variant` was only added by the migration). A database made by 3b3cc50
itself (variant present, no tournament_state) is the second case.
"""
import json, sqlite3

import pytest


@pytest.fixture(autouse=True)
def PokerDatabase(tmp_path, monkeypatch):
    # database.py creates a module-level PokerDatabase() in the cwd on import: import it from a temp cwd
    monkeypatch.chdir(tmp_path)
    import database
    return database.PokerDatabase

OLD_SCHEMA = '''
CREATE TABLE users (
    id TEXT PRIMARY KEY, nickname TEXT NOT NULL, chips INTEGER DEFAULT 1000, games_played INTEGER DEFAULT 0,
    games_won INTEGER DEFAULT 0, total_winnings INTEGER DEFAULT 0, created_at REAL NOT NULL, last_active REAL NOT NULL
);
CREATE TABLE tables (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, small_blind INTEGER NOT NULL, big_blind INTEGER NOT NULL,
    max_players INTEGER NOT NULL, initial_chips INTEGER NOT NULL, game_mode TEXT NOT NULL DEFAULT 'blinds',
    ante_percentage REAL DEFAULT 0.02, game_stage TEXT NOT NULL DEFAULT 'waiting', hand_number INTEGER DEFAULT 0,
    pot INTEGER DEFAULT 0, current_bet INTEGER DEFAULT 0, current_player_id TEXT, community_cards TEXT DEFAULT '[]',
    created_by TEXT NOT NULL, created_at REAL NOT NULL, last_activity REAL NOT NULL, is_active BOOLEAN DEFAULT 1,
    FOREIGN KEY (created_by) REFERENCES users (id), FOREIGN KEY (current_player_id) REFERENCES users (id)
);
CREATE TABLE table_players (
    id INTEGER PRIMARY KEY AUTOINCREMENT, table_id TEXT NOT NULL, player_id TEXT NOT NULL, position INTEGER NOT NULL,
    chips INTEGER NOT NULL, current_bet INTEGER DEFAULT 0, status TEXT DEFAULT 'waiting', hole_cards TEXT DEFAULT '[]',
    has_acted BOOLEAN DEFAULT 0, is_bot BOOLEAN DEFAULT 0, bot_level TEXT, joined_at REAL NOT NULL,
    FOREIGN KEY (table_id) REFERENCES tables (id), FOREIGN KEY (player_id) REFERENCES users (id),
    UNIQUE(table_id, player_id), UNIQUE(table_id, position)
);
INSERT INTO users VALUES ('u1', 'Alice', 1000, 0, 0, 0, 1.0, 1.0);
INSERT INTO tables (id, title, small_blind, big_blind, max_players, initial_chips, created_by, created_at,
                    last_activity) VALUES ('t1', 'old room', 10, 20, 6, 1000, 'u1', 1.0, 1.0);
INSERT INTO table_players (table_id, player_id, position, chips, joined_at) VALUES ('t1', 'u1', 0, 870, 1.0);
'''


def columns(path, table):
    con = sqlite3.connect(path)
    try:
        return [r[1] for r in con.execute(f'PRAGMA table_info({table})')]
    finally:
        con.close()


@pytest.mark.parametrize('with_variant', [False, True])
def test_old_database_is_migrated_in_place(tmp_path, capsys, with_variant, PokerDatabase):
    path = str(tmp_path / 'under_test.db')
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    if with_variant:   # a database created by 3b3cc50 (variant migrated, no tournament_state yet)
        con.execute("ALTER TABLE tables ADD COLUMN variant TEXT NOT NULL DEFAULT 'nlhe'")
        con.execute("UPDATE tables SET variant = 'short_deck'")
    con.commit()
    con.close()
    assert 'tournament_state' not in columns(path, 'tables')

    db = PokerDatabase(path)
    cols = columns(path, 'tables')
    assert 'variant' in cols and 'tournament_state' in cols
    # existing data untouched; an old room is a cash table (no tournament state)
    row = db.get_table('t1')
    assert row['title'] == 'old room' and row['tournament_state'] is None
    assert row['variant'] == ('short_deck' if with_variant else 'nlhe')
    assert [p['chips'] for p in db.get_table_players('t1')] == [870]

    # the new columns work on the migrated file, and a second open does not migrate twice
    db.save_table_checkpoint('t1', [('u1', 640)], json.dumps({'version': 1}))
    db2 = PokerDatabase(path)
    assert columns(path, 'tables') == cols
    assert db2.get_table('t1')['tournament_state'] == json.dumps({'version': 1})
    assert [p['chips'] for p in db2.get_table_players('t1')] == [640]


def test_checkpoint_without_tournament_keeps_column_null(tmp_path, capsys, PokerDatabase):
    db = PokerDatabase(str(tmp_path / 'under_test.db'))
    db.create_user('Bob')
    uid = db.get_user_by_nickname('Bob')['id']
    tid = db.create_table('cash', uid)
    assert db.join_table(tid, uid)
    db.save_table_checkpoint(tid, [(uid, 1234)], None)
    assert db.get_table(tid)['tournament_state'] is None
    assert db.get_table_players(tid)[0]['chips'] == 1234
