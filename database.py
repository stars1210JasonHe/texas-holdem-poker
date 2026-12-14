import os
import sqlite3
import uuid
import time
import json
from typing import Optional, Dict, List, Any
import threading
from contextlib import contextmanager

from db_config import connect as db_connect, data_path, prepare as db_prepare, write_lock

def _migration_1(cursor):
    """Schema as of c10646b: users, tables, table_players, plus the variant and tournament_state columns
    (idempotent, so a database created before versioning passes through it unchanged)."""
    
    # 用户表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            nickname TEXT NOT NULL,
            chips INTEGER DEFAULT 1000,
            games_played INTEGER DEFAULT 0,
            games_won INTEGER DEFAULT 0,
            total_winnings INTEGER DEFAULT 0,
            created_at REAL NOT NULL,
            last_active REAL NOT NULL
        )
    ''')
    
    # 房间表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tables (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            small_blind INTEGER NOT NULL,
            big_blind INTEGER NOT NULL,
            max_players INTEGER NOT NULL,
            initial_chips INTEGER NOT NULL,
            game_mode TEXT NOT NULL DEFAULT 'blinds',
            ante_percentage REAL DEFAULT 0.02,
            game_stage TEXT NOT NULL DEFAULT 'waiting',
            hand_number INTEGER DEFAULT 0,
            pot INTEGER DEFAULT 0,
            current_bet INTEGER DEFAULT 0,
            current_player_id TEXT,
            community_cards TEXT DEFAULT '[]',
            created_by TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_activity REAL NOT NULL,
            is_active BOOLEAN DEFAULT 1,
            FOREIGN KEY (created_by) REFERENCES users (id),
            FOREIGN KEY (current_player_id) REFERENCES users (id)
        )
    ''')
    
    # 房间玩家关系表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS table_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            table_id TEXT NOT NULL,
            player_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            chips INTEGER NOT NULL,
            current_bet INTEGER DEFAULT 0,
            status TEXT DEFAULT 'waiting',
            hole_cards TEXT DEFAULT '[]',
            has_acted BOOLEAN DEFAULT 0,
            is_bot BOOLEAN DEFAULT 0,
            bot_level TEXT,
            joined_at REAL NOT NULL,
            FOREIGN KEY (table_id) REFERENCES tables (id),
            FOREIGN KEY (player_id) REFERENCES users (id),
            UNIQUE(table_id, player_id),
            UNIQUE(table_id, position)
        )
    ''')
    
    # 迁移：旧库的 tables 表没有 variant 列（玩法，默认德州扑克）
    cursor.execute("PRAGMA table_info(tables)")
    table_columns = [row[1] for row in cursor.fetchall()]
    if 'variant' not in table_columns:
        cursor.execute("ALTER TABLE tables ADD COLUMN variant TEXT NOT NULL DEFAULT 'nlhe'")
    # 迁移：锦标赛检查点（Tournament.to_state() 的 JSON；NULL = 普通牌桌）。
    # Migration: tournament checkpoint (JSON of Tournament.to_state(); NULL = cash table).
    if 'tournament_state' not in table_columns:
        cursor.execute("ALTER TABLE tables ADD COLUMN tournament_state TEXT")


def _migration_2(cursor):
    """Room options of the variant (JSON, e.g. Short Deck hand order; a39923b). NULL = a room stored before
    options existed: it keeps the rules it was created with (Variant defaults). The column check covers a file that
    got the column from a39923b's unversioned init before this migration existed."""
    cursor.execute("PRAGMA table_info(tables)")
    if 'variant_options' not in [row[1] for row in cursor.fetchall()]:
        cursor.execute("ALTER TABLE tables ADD COLUMN variant_options TEXT")


def _migration_3(cursor):
    """Accounts (WS5). password_hash NULL = a name without a password (a guest, or a name from before accounts).
    session_epoch: bumped by a password change or log-out-everywhere; a session cookie carrying an older epoch is
    void. claim_code_*: a one-time code an admin issued for this name (POKER_NAME_CLAIM=code), stored as a hash."""
    cursor.execute("PRAGMA table_info(users)")
    have = {row[1] for row in cursor.fetchall()}
    for name, ddl in (('password_hash', 'TEXT'), ('session_epoch', 'INTEGER NOT NULL DEFAULT 0'),
                      ('claim_code_hash', 'TEXT'), ('claim_code_expires', 'REAL')):
        if name not in have:
            cursor.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_users_nickname ON users(nickname)")


# (version, function(cursor)) in ascending order. Add a new entry for every schema change; never edit a released one.
MIGRATIONS = [(1, _migration_1), (2, _migration_2), (3, _migration_3)]
SCHEMA_VERSION = MIGRATIONS[-1][0]


class PokerDatabase:
    def __init__(self, db_path: str = None, migrations=None):
        self.db_path = db_path or data_path('poker_game.db')   # absolute (POKER_DB_PATH / POKER_DATA_DIR)
        self.lock = write_lock(self.db_path)   # one write lock per file, shared by every instance on it
        self.init_database(migrations)
    
    @contextmanager
    def get_connection(self):
        """获取数据库连接的上下文管理器"""
        conn = db_connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()
    
    def init_database(self, migrations=None):
        """Create or upgrade the schema: run every migration newer than the file's PRAGMA user_version, each in
        its own transaction together with the version bump (a failed migration leaves the file as it was).
        A file newer than this code (user_version > SCHEMA_VERSION) is refused rather than used."""
        migrations = MIGRATIONS if migrations is None else migrations
        latest = max(v for v, _ in migrations)
        db_prepare(self.db_path)
        with self.lock:
            conn = db_connect(self.db_path)
            conn.isolation_level = None          # explicit BEGIN/COMMIT: DDL and the version bump in one transaction
            try:
                version = conn.execute('PRAGMA user_version').fetchone()[0]
                if version > latest:
                    raise RuntimeError(f"{self.db_path}: schema version {version} is newer than this code "
                                       f"({latest}); use the newer code or restore a backup")
                for target, migrate in sorted(migrations, key=lambda m: m[0]):
                    if target <= version:
                        continue
                    conn.execute('BEGIN IMMEDIATE')
                    try:
                        migrate(conn.cursor())
                        conn.execute(f'PRAGMA user_version = {int(target)}')
                        conn.execute('COMMIT')
                    except Exception:
                        conn.execute('ROLLBACK')
                        raise
                    print(f"数据库迁移完成: {os.path.basename(self.db_path)} v{version} -> v{target}")
                    version = target
            finally:
                conn.close()
        print("数据库初始化完成")

    def create_user(self, nickname: str) -> str:
        """创建新用户，返回用户ID"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # 检查昵称是否已存在
                cursor.execute('SELECT id FROM users WHERE nickname = ?', (nickname,))
                existing = cursor.fetchone()
                
                if existing:
                    # 如果昵称已存在，生成唯一昵称
                    base_nickname = nickname
                    counter = 1
                    while existing:
                        new_nickname = f"{base_nickname}_{counter}"
                        cursor.execute('SELECT id FROM users WHERE nickname = ?', (new_nickname,))
                        existing = cursor.fetchone()
                        if not existing:
                            nickname = new_nickname
                            break
                        counter += 1
                
                # 创建新用户
                user_id = str(uuid.uuid4())
                current_time = time.time()
                
                cursor.execute('''
                    INSERT INTO users (id, nickname, chips, created_at, last_active)
                    VALUES (?, ?, ?, ?, ?)
                ''', (user_id, nickname, 1000, current_time, current_time))
                
                conn.commit()
                print(f"创建新用户: {nickname} (ID: {user_id})")
                return user_id
    
    def ensure_user_row(self, user_id: str, nickname: str, chips: int) -> None:
        """A users row for this id if none exists (bots get one so table_players can refer to them)."""
        with self.lock:
            with self.get_connection() as conn:
                now = time.time()
                conn.execute('INSERT OR IGNORE INTO users (id, nickname, chips, created_at, last_active) '
                             'VALUES (?, ?, ?, ?, ?)', (user_id, nickname, chips, now, now))
                conn.commit()

    def mark_seat_bot(self, table_id: str, player_id: str, bot_level: str) -> None:
        """Flag a seat as a bot of this level (table_from_db_row restores it as a Bot)."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('UPDATE table_players SET is_bot = 1, bot_level = ? WHERE table_id = ? AND player_id = ?',
                             (bot_level, table_id, player_id))
                conn.commit()

    def optimize(self) -> None:
        """PRAGMA optimize (maintenance)."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('PRAGMA optimize')
                conn.commit()

    def get_user(self, user_id: str) -> Optional[Dict]:
        """根据ID获取用户信息"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM users WHERE id = ?', (user_id,))
            row = cursor.fetchone()
            
            if row:
                return dict(row)
            return None
    
    def get_account_by_nickname(self, nickname: str) -> Optional[Dict]:
        """The account (a users row with a password) of this name, or None."""
        with self.get_connection() as conn:
            row = conn.execute('SELECT * FROM users WHERE nickname = ? AND password_hash IS NOT NULL '
                               'ORDER BY created_at LIMIT 1', (nickname,)).fetchone()
            return dict(row) if row else None

    def set_password(self, user_id: str, password_hash: str) -> int:
        """Set the password and bump the session epoch (every older session of this user is void). Clears any
        claim code. Returns the new epoch."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('UPDATE users SET password_hash = ?, session_epoch = session_epoch + 1, '
                             'claim_code_hash = NULL, claim_code_expires = NULL WHERE id = ?',
                             (password_hash, user_id))
                conn.commit()
                return conn.execute('SELECT session_epoch FROM users WHERE id = ?', (user_id,)).fetchone()[0]

    def claim_password(self, user_id: str, password_hash: str) -> bool:
        """Set the first password of a name that has none. False if it got one meanwhile (two claims at once: the
        first wins)."""
        with self.lock:
            with self.get_connection() as conn:
                cur = conn.execute('UPDATE users SET password_hash = ?, session_epoch = session_epoch + 1, '
                                   'claim_code_hash = NULL, claim_code_expires = NULL '
                                   'WHERE id = ? AND password_hash IS NULL', (password_hash, user_id))
                conn.commit()
                return cur.rowcount == 1

    def bump_session_epoch(self, user_id: str) -> int:
        """Log out everywhere: every session of this user is void. Returns the new epoch."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('UPDATE users SET session_epoch = session_epoch + 1 WHERE id = ?', (user_id,))
                conn.commit()
                return conn.execute('SELECT session_epoch FROM users WHERE id = ?', (user_id,)).fetchone()[0]

    def reset_password(self, user_id: str) -> None:
        """Admin: remove the password (the name is claimable again) and end every session of the user."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('UPDATE users SET password_hash = NULL, session_epoch = session_epoch + 1 '
                             'WHERE id = ?', (user_id,))
                conn.commit()

    def set_claim_code(self, user_id: str, code_hash: Optional[str], expires: Optional[float]) -> None:
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('UPDATE users SET claim_code_hash = ?, claim_code_expires = ? WHERE id = ?',
                             (code_hash, expires, user_id))
                conn.commit()

    def get_user_by_nickname(self, nickname: str) -> Optional[Dict]:
        """根据昵称获取用户信息"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM users WHERE nickname = ?', (nickname,))
            row = cursor.fetchone()
            
            if row:
                return dict(row)
            return None
    
    def update_user_activity(self, user_id: str):
        """更新用户最后活动时间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    UPDATE users SET last_active = ? WHERE id = ?
                ''', (time.time(), user_id))
                conn.commit()
    
    def create_table(self, title: str, created_by: str, small_blind: int = 10, 
                    big_blind: int = 20, max_players: int = 9, initial_chips: int = 1000,
                    game_mode: str = "blinds", ante_percentage: float = 0.02,
                    variant: str = "nlhe", tournament_state: Optional[str] = None,
                    variant_options: Optional[str] = None) -> str:
        """创建新房间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                table_id = str(uuid.uuid4())
                current_time = time.time()
                
                cursor.execute('''
                    INSERT INTO tables (
                        id, title, small_blind, big_blind, max_players, initial_chips,
                        game_mode, ante_percentage, created_by, created_at, last_activity, variant,
                        tournament_state, variant_options
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (table_id, title, small_blind, big_blind, max_players,
                      initial_chips, game_mode, ante_percentage, created_by,
                      current_time, current_time, variant, tournament_state, variant_options))
                
                conn.commit()
                print(f"创建新房间: {title} (ID: {table_id}) by {created_by}, 模式: {game_mode}")
                return table_id
    
    def save_table_checkpoint(self, table_id: str, player_chips, tournament_state: Optional[str]) -> None:
        """一手牌结算后的检查点：各座位筹码与锦标赛状态，在同一个事务里写入（重启后从这里恢复）。
        Checkpoint after a settled hand: every seat's chips and the tournament state, in one transaction.
        player_chips: [(player_id, chips)]; tournament_state: JSON text, or None to leave the column alone."""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                for player_id, chips in player_chips:
                    cursor.execute('UPDATE table_players SET chips = ? WHERE table_id = ? AND player_id = ?',
                                   (int(chips), table_id, player_id))
                if tournament_state is not None:
                    cursor.execute('UPDATE tables SET tournament_state = ? WHERE id = ?',
                                   (tournament_state, table_id))
                conn.commit()

    def get_table(self, table_id: str) -> Optional[Dict]:
        """获取房间信息"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM tables WHERE id = ? AND is_active = 1', (table_id,))
            row = cursor.fetchone()
            
            if row:
                return dict(row)
            return None
    
    def get_player_table_ids(self, player_id: str) -> List[str]:
        """获取玩家当前所在的所有活跃房间ID（用于大厅判断'进入房间'而非'加入房间'）"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT tp.table_id FROM table_players tp
                INNER JOIN tables t ON tp.table_id = t.id
                WHERE tp.player_id = ? AND t.is_active = 1
            ''', (player_id,))
            return [row['table_id'] for row in cursor.fetchall()]

    def get_all_active_tables(self) -> List[Dict]:
        """获取所有活跃房间"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT t.*, u.nickname as creator_nickname,
                       COUNT(tp.player_id) as player_count
                FROM tables t
                LEFT JOIN users u ON t.created_by = u.id
                LEFT JOIN table_players tp ON t.id = tp.table_id
                WHERE t.is_active = 1
                GROUP BY t.id
                ORDER BY t.created_at DESC
            ''')
            
            tables = []
            for row in cursor.fetchall():
                table_dict = dict(row)
                tables.append(table_dict)
            
            return tables
    
    def join_table(self, table_id: str, player_id: str, position: int = None) -> bool:
        """玩家加入房间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # 检查玩家是否已在房间中
                cursor.execute('''
                    SELECT id FROM table_players WHERE table_id = ? AND player_id = ?
                ''', (table_id, player_id))
                
                if cursor.fetchone():
                    print(f"玩家 {player_id} 已在房间 {table_id} 中")
                    return True
                
                # 获取房间信息
                table = self.get_table(table_id)
                if not table:
                    return False
                
                # 检查房间是否已满
                cursor.execute('''
                    SELECT COUNT(*) as count FROM table_players WHERE table_id = ?
                ''', (table_id,))
                
                current_players = cursor.fetchone()['count']
                if current_players >= table['max_players']:
                    return False
                
                # 找到空位
                if position is None:
                    cursor.execute('''
                        SELECT position FROM table_players WHERE table_id = ?
                        ORDER BY position
                    ''', (table_id,))
                    
                    occupied_positions = {row['position'] for row in cursor.fetchall()}
                    for i in range(table['max_players']):
                        if i not in occupied_positions:
                            position = i
                            break
                    
                    if position is None:
                        return False
                
                # 加入房间
                cursor.execute('''
                    INSERT INTO table_players (
                        table_id, player_id, position, chips, joined_at
                    ) VALUES (?, ?, ?, ?, ?)
                ''', (table_id, player_id, position, table['initial_chips'], time.time()))
                
                # 更新房间活动时间
                cursor.execute('''
                    UPDATE tables SET last_activity = ? WHERE id = ?
                ''', (time.time(), table_id))
                
                conn.commit()
                print(f"玩家 {player_id} 加入房间 {table_id}，位置 {position}")
                return True
    
    def get_table_players(self, table_id: str) -> List[Dict]:
        """获取房间中的所有玩家"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT tp.*, u.nickname
                FROM table_players tp
                LEFT JOIN users u ON tp.player_id = u.id
                WHERE tp.table_id = ?
                ORDER BY tp.position
            ''', (table_id,))
            
            players = []
            for row in cursor.fetchall():
                player_dict = dict(row)
                # 解析JSON字段
                player_dict['hole_cards'] = json.loads(player_dict['hole_cards'])
                
                # 判断是否是机器人
                nickname = player_dict['nickname'] or f"Bot_{player_dict['player_id'][:8]}"
                
                # 机器人关键词（更全面的检测）
                bot_keywords = [
                    '新手', '菜鸟', '学徒', '小白', '萌新',
                    '老司机', '高手', '大神', '专家', '老手', 
                    '大师', '传奇', '王者', '至尊', '无敌',
                    'Bot_', 'bot_', 'BOT_',
                    '初级机器人', '中级机器人', '高级机器人', '神级机器人',
                    '机器人', '电脑', 'AI', 'CPU'
                ]
                
                # Only the stored flag decides (every bot insert sets is_bot = 1). Guessing from the nickname turned
                # humans called e.g. "AIden" or "高手小王" into bots when a table was restored.
                is_bot = bool(player_dict['is_bot'])
                
                player_dict['nickname'] = nickname
                player_dict['is_bot'] = is_bot
                    
                players.append(player_dict)
            
            return players
    
    def remove_seat(self, table_id: str, player_id: str) -> None:
        """Delete exactly one seat row (no room closing): undoes a join_table whose in-memory half failed."""
        with self.lock:
            with self.get_connection() as conn:
                conn.execute('DELETE FROM table_players WHERE table_id = ? AND player_id = ?', (table_id, player_id))
                conn.commit()

    def leave_table(self, table_id: str, player_id: str) -> bool:
        """玩家离开房间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # 从房间中移除玩家
                cursor.execute('''
                    DELETE FROM table_players WHERE table_id = ? AND player_id = ?
                ''', (table_id, player_id))
                
                # 检查房间是否还有玩家
                cursor.execute('''
                    SELECT COUNT(*) as count FROM table_players WHERE table_id = ?
                ''', (table_id,))
                
                remaining_players = cursor.fetchone()['count']
                
                # 如果房间为空，关闭房间
                if remaining_players == 0:
                    cursor.execute('''
                        UPDATE tables SET is_active = 0 WHERE id = ?
                    ''', (table_id,))
                    print(f"房间 {table_id} 已关闭（无玩家）")
                else:
                    # 检查剩余的玩家是否都是机器人
                    cursor.execute('''
                        SELECT tp.*, u.nickname
                        FROM table_players tp
                        LEFT JOIN users u ON tp.player_id = u.id
                        WHERE tp.table_id = ?
                    ''', (table_id,))
                    
                    remaining_player_records = cursor.fetchall()
                    human_players = 0
                    
                    for player_record in remaining_player_records:
                        nickname = player_record['nickname'] or f"Bot_{player_record['player_id'][:8]}"
                        
                        # 机器人关键词检测
                        bot_keywords = [
                            '新手', '菜鸟', '学徒', '小白', '萌新',
                            '老司机', '高手', '大神', '专家', '老手', 
                            '大师', '传奇', '王者', '至尊', '无敌',
                            'Bot_', 'bot_', 'BOT_',
                            '初级机器人', '中级机器人', '高级机器人', '神级机器人',
                            '机器人', '电脑', 'AI', 'CPU'
                        ]
                        
                        is_bot = bool(player_record['is_bot'])   # stored flag only, see get_table_players
                        
                        if not is_bot:
                            human_players += 1
                    
                    # 如果只剩机器人，关闭房间
                    if human_players == 0:
                        cursor.execute('''
                            UPDATE tables SET is_active = 0 WHERE id = ?
                        ''', (table_id,))
                        cursor.execute('''
                            DELETE FROM table_players WHERE table_id = ?
                        ''', (table_id,))
                        print(f"房间 {table_id} 已关闭（只剩机器人）")
                    else:
                        # 更新房间活动时间
                        cursor.execute('''
                            UPDATE tables SET last_activity = ? WHERE id = ?
                        ''', (time.time(), table_id))
                
                conn.commit()
                print(f"玩家 {player_id} 离开房间 {table_id}，剩余玩家: {remaining_players}")
                return True
    
    def close_specific_table(self, table_id: str):
        """关闭指定的房间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # 关闭房间
                cursor.execute('''
                    UPDATE tables SET is_active = 0 WHERE id = ?
                ''', (table_id,))
                
                # 清理房间中的玩家记录
                cursor.execute('''
                    DELETE FROM table_players WHERE table_id = ?
                ''', (table_id,))
                
                conn.commit()
                print(f"关闭房间: {table_id}")
                return True

    def close_empty_tables(self):
        """关闭所有空房间和只有机器人的房间"""
        with self.lock:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # 查找没有玩家的活跃房间
                cursor.execute('''
                    SELECT t.id, t.title
                    FROM tables t
                    LEFT JOIN table_players tp ON t.id = tp.table_id
                    WHERE t.is_active = 1
                    GROUP BY t.id
                    HAVING COUNT(tp.player_id) = 0
                ''')
                
                empty_tables = cursor.fetchall()
                
                # 查找只有机器人的活跃房间 - 修复逻辑
                cursor.execute('''
                    SELECT DISTINCT t.id, t.title
                    FROM tables t
                    INNER JOIN table_players tp ON t.id = tp.table_id
                    LEFT JOIN users u ON tp.player_id = u.id
                    WHERE t.is_active = 1
                    GROUP BY t.id
                    HAVING COUNT(tp.player_id) > 0 AND COUNT(CASE WHEN u.nickname NOT LIKE '%新手%' 
                           AND u.nickname NOT LIKE '%菜鸟%' 
                           AND u.nickname NOT LIKE '%学徒%' 
                           AND u.nickname NOT LIKE '%小白%' 
                           AND u.nickname NOT LIKE '%萌新%' 
                           AND u.nickname NOT LIKE '%老司机%' 
                           AND u.nickname NOT LIKE '%高手%' 
                           AND u.nickname NOT LIKE '%大神%' 
                           AND u.nickname NOT LIKE '%专家%' 
                           AND u.nickname NOT LIKE '%老手%' 
                           AND u.nickname NOT LIKE '%大师%' 
                           AND u.nickname NOT LIKE '%传奇%' 
                           AND u.nickname NOT LIKE '%王者%' 
                           AND u.nickname NOT LIKE '%至尊%' 
                           AND u.nickname NOT LIKE '%无敌%' 
                           AND u.nickname NOT LIKE 'Bot_%' 
                           THEN 1 END) = 0
                ''')
                
                bot_only_tables = cursor.fetchall()
                
                # 合并需要关闭的房间
                tables_to_close = empty_tables + bot_only_tables
                
                for table in tables_to_close:
                    cursor.execute('''
                        UPDATE tables SET is_active = 0 WHERE id = ?
                    ''', (table['id'],))
                    
                    # 清理房间中的玩家记录
                    cursor.execute('''
                        DELETE FROM table_players WHERE table_id = ?
                    ''', (table['id'],))
                    
                    print(f"自动关闭房间: {table['title']} (ID: {table['id']})")
                
                if tables_to_close:
                    conn.commit()
                    print(f"共关闭 {len(tables_to_close)} 个房间（空房间: {len(empty_tables)}, 纯机器人房间: {len(bot_only_tables)}）")
                
                return len(tables_to_close)

# 全局数据库实例
db = PokerDatabase() 