"""
德州扑克游戏主应用
Texas Hold'em Poker Game Main Application
"""

import os

# 运行模式配置（可通过环境变量覆盖，便于 Android 内置服务器等场景）
#   POKER_ASYNC_MODE: eventlet（默认，PC/局域网）或 threading（Android 单机，无 C 扩展依赖）
#   POKER_HOST / POKER_PORT: 监听地址与端口（默认 0.0.0.0:8888）
#   POKER_DEBUG: 是否开启 debug 模式（默认 false；debugger 允许能访问端口的人执行代码，只在本机开发时设为 1）
POKER_ASYNC_MODE = os.environ.get('POKER_ASYNC_MODE', 'eventlet')
POKER_HOST = os.environ.get('POKER_HOST', '0.0.0.0')
POKER_PORT = int(os.environ.get('POKER_PORT', '8888'))
POKER_DEBUG = os.environ.get('POKER_DEBUG', 'false').lower() in ('1', 'true', 'yes')
#   POKER_ALLOW_WERKZEUG: threading 模式下 Flask-SocketIO 只在 stdin 是终端时才肯启动 Werkzeug 服务器；
#   无终端启动（自动化测试的子进程）时设为 1 显式放行。默认关闭，行为不变。
POKER_ALLOW_WERKZEUG = os.environ.get('POKER_ALLOW_WERKZEUG', 'false').lower() in ('1', 'true', 'yes')
#   Absent players (WS6):
#   POKER_RECONNECT_GRACE: seconds a disconnected player keeps the seat before leaving (default 30; cash tables, and
#     tournaments in 'eliminate' mode).
#   POKER_RESTORE_ABSENT_TIMEOUT: after a restart, seconds a tournament player restored as disconnected has to come
#     back before leaving the tournament (default 300; 0 = never). Only in 'eliminate' mode.
#   POKER_ABSENT_TOURNAMENT: blind_off (default) = an absent tournament player keeps the seat, is dealt in, posts
#     blinds and antes, and is checked/folded automatically until they come back or bust (whether they disconnected
#     or were restored after a restart); eliminate = they leave after the grace / restore timeout.
def _env_seconds(name, default):
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except ValueError:
        print(f"⚠️ {name} 不是数字，使用默认值 {default}")
        return float(default)


POKER_RECONNECT_GRACE = _env_seconds('POKER_RECONNECT_GRACE', 30)
POKER_RESTORE_ABSENT_TIMEOUT = _env_seconds('POKER_RESTORE_ABSENT_TIMEOUT', 300)
POKER_ABSENT_TOURNAMENT = os.environ.get('POKER_ABSENT_TOURNAMENT', 'blind_off').strip().lower()
if POKER_ABSENT_TOURNAMENT not in ('blind_off', 'eliminate'):
    print(f"⚠️ POKER_ABSENT_TOURNAMENT={POKER_ABSENT_TOURNAMENT!r} 无效，使用 blind_off")
    POKER_ABSENT_TOURNAMENT = 'blind_off'

# ⚠️ eventlet 模式必须在导入其他库之前完成 monkey patch，
# 否则 time.sleep 等调用会阻塞整个服务器（所有玩家连接卡死）
if POKER_ASYNC_MODE == 'eventlet':
    import eventlet
    eventlet.monkey_patch()

import uuid
import time
import re
import traceback
from typing import Dict, List, Optional
from flask import Flask, request, jsonify, render_template, session
from flask_socketio import SocketIO, emit, join_room, leave_room, rooms
import threading
import sqlite3
from datetime import datetime
import json
import os
import secrets

from poker_engine import Player, Table, Bot, BotLevel
from poker_engine.player import PlayerAction, PlayerStatus
from poker_engine.table import GameStage
from poker_engine.variant import Variant
from poker_engine import families
from poker_engine.tournament import (Tournament, default_schedule, parse_schedule, validate_schedule,
                                     DEFAULT_HANDS_PER_LEVEL)
from database import db
import auth
from game_logger import (
    log_table_created, log_hand_started, log_hand_ended, 
    log_player_action, log_stage_change, game_logger
)
from table_state_manager import (
    record_table_state, register_restart_callback, mark_restart_completed,
    TableStateChange
)
from player_persistence import update_player_chips, get_player
from table_locks import table_lock, locked_table, sleep_unlocked, per_player
from db_config import maybe_backup


# 创建Flask应用
app = Flask(__name__)
# Session cookie and SECRET_KEY (kept in the data dir, so sessions survive a restart): see auth.py.
auth.configure(app)
# POKER_ALLOWED_ORIGINS: pages on other origins that may open the game socket (comma-separated, or '*').
# Default: same origin only, so another site cannot drive a player's socket with their cookie.
_origins = os.environ.get('POKER_ALLOWED_ORIGINS', '').strip()
POKER_ALLOWED_ORIGINS = None if not _origins else '*' if _origins == '*' else [o.strip() for o in _origins.split(',')
                                                                                  if o.strip()]


def _own_origins(environ):
    """The page's own origin(s), as engine.io computes same-origin (incl. X-Forwarded-Proto/Host behind a proxy)."""
    host, scheme = environ.get('HTTP_HOST'), environ.get('wsgi.url_scheme')
    if not host or not scheme:
        return set()
    own = {f'{scheme}://{host}'}
    if 'HTTP_X_FORWARDED_PROTO' in environ or 'HTTP_X_FORWARDED_HOST' in environ:
        fs = environ.get('HTTP_X_FORWARDED_PROTO', scheme).split(',')[0].strip()
        fh = environ.get('HTTP_X_FORWARDED_HOST', host).split(',')[0].strip()
        own.add(f'{fs}://{fh}')
    return own


def _origin_allowed(origin, environ):
    """A listed origin is IN ADDITION to the page's own: engine.io's list form would replace same-origin and refuse
    the game's own pages (measured: listed setting -> own page's handshake 400)."""
    return origin in POKER_ALLOWED_ORIGINS or origin in _own_origins(environ)


socketio = SocketIO(app, cors_allowed_origins=(_origin_allowed if isinstance(POKER_ALLOWED_ORIGINS, list)
                                               else POKER_ALLOWED_ORIGINS), async_mode=POKER_ASYNC_MODE, 
                  logger=False, engineio_logger=False, ping_timeout=30, ping_interval=25)

# Socket.IO错误处理
@socketio.on_error_default
def default_error_handler(e):
    """默认错误处理器"""
    if 'Session is disconnected' in str(e):
        # 会话断开连接是正常的网络状况，只记录调试信息
        print(f"🔌 Socket会话断开连接: {request.sid}")
    else:
        # 其他错误需要记录详细信息
        print(f"❌ Socket.IO错误: {e}")
        import traceback
        traceback.print_exc()
    return False  # 不向客户端发送错误信息

# 全局状态管理
tables: Dict[str, Table] = {}
players: Dict[str, Player] = {}
player_sessions: Dict[str, str] = {}  # session_id -> player_id
MAX_CHIPS = 1_000_000_000   # upper bound for initial stacks and blinds
MAX_TABLES = max(0, auth._int_env('POKER_MAX_TABLES', 0))   # open tables at once on this server; 0 = no limit
session_tables: Dict[str, str] = {}   # session_id -> table_id

# 游戏日志状态管理
table_sessions: Dict[str, int] = {}   # table_id -> session_id (日志会话ID)
current_hands: Dict[str, int] = {}    # table_id -> hand_id (当前手牌ID)

# 添加下一轮开始相关的数据结构
next_round_votes = {}  # {table_id: {player_id: True/False}}

_bot_processing_locks: Dict[str, threading.Lock] = {}


# ---- 牌桌检查点与重启恢复 / table checkpoint and reload after a server restart ----
# Rule (README "Tournaments and server restarts"): at the end of every settled hand the seats' chips and, for a
# tournament, Tournament.to_state() plus the dealer are written to the database in one transaction. A reloaded
# room comes back in exactly that state; a hand cut off by the restart is void (it was never checkpointed).

def tournament_state_json(tournament, dealer_id=None) -> Optional[str]:
    if tournament is None:
        return None
    state = tournament.to_state()
    state['dealer_id'] = dealer_id
    return json.dumps(state, ensure_ascii=False)


def checkpoint_table(table) -> None:
    """Write the checkpoint. A failure is printed loudly and re-raised to the caller's handler."""
    try:
        db.save_table_checkpoint(table.id, [(p.id, p.chips) for p in table.players],
                                 tournament_state_json(table.tournament, table.dealer_id))
    except Exception as e:
        print(f"❌ 牌桌检查点写入失败 / checkpoint failed for {table.id}: {e}")
        raise


def stored_variant(row: Dict) -> Variant:
    """The variant a stored room plays, with its stored room options (NULL = created before options existed)."""
    return Variant.for_room(row.get('variant') or 'nlhe',
                            json.loads(row['variant_options']) if row.get('variant_options') else None)


def private_cards_payload(player) -> Dict:
    """The 'your_cards' event, sent only to the owner's socket: their own face-down cards. hole_cards is the older
    key; down_cards / up_cards follow the client state contract (poker_engine/state_contract.py)."""
    cards = [card.to_dict() for card in player.hole_cards]
    return {'hole_cards': cards, 'down_cards': list(cards), 'up_cards': []}


def table_from_db_row(row: Dict) -> Table:
    """Rebuild a room from its database row (lobby list / join after a restart). A tournament room comes back as a
    tournament with its schedule, progress and every seat; raises if its stored state cannot be trusted."""
    state = json.loads(row['tournament_state']) if row.get('tournament_state') else None
    tournament = Tournament.from_state(state) if state is not None else None
    variant = stored_variant(row)
    # the engine class comes from the family registry (poker_engine/families.py), not a fixed class
    table = families.engine_for(variant)(
        table_id=row['id'],
        title=row['title'],
        small_blind=row['small_blind'],
        big_blind=row['big_blind'],
        max_players=row['max_players'],
        initial_chips=row['initial_chips'],
        game_mode=row.get('game_mode') or 'blinds',
        ante_percentage=row.get('ante_percentage') or 0.02,
        variant=variant,
        tournament=tournament
    )
    if tournament is not None:
        _restore_tournament_seats(table, state)
        table.deal_in_absent = blinds_off(table)
        schedule_restored_absent(table)
    return table


def _restore_tournament_seats(table: Table, state: Dict) -> None:
    """Seat everyone from the database with their checkpointed chips. Humans start DISCONNECTED (not dealt in
    until they rejoin) rather than absent: an absent entrant would be recorded as eliminated at the next hand."""
    from poker_engine.bot import Bot, BotLevel
    for row in db.get_table_players(table.id):
        chips = int(row['chips'])
        if row.get('is_bot'):
            try:
                level = BotLevel[(row.get('bot_level') or 'beginner').upper()]
            except KeyError:
                level = BotLevel.BEGINNER
            p = Bot(row['player_id'], row['nickname'], chips, level)
            p.status = PlayerStatus.WAITING if chips > 0 else PlayerStatus.BROKE
        else:
            p = Player(row['player_id'], row['nickname'], chips)
            p.status = PlayerStatus.DISCONNECTED if chips > 0 else PlayerStatus.BROKE
        if not table.add_player_at_position(p, row['position']):
            raise RuntimeError(f"reload {table.id}: seat {row['position']} taken twice")
    t = table.tournament
    table.dealer_id = state.get('dealer_id')
    table.hand_number = t.hands_played       # > 0 makes the next hand move the button on from dealer_id
    table.small_blind, table.big_blind = t.blinds_for_hand(max(1, t.hands_played))
    table.min_raise = table.big_blind


# --- lock resolvers (WS7, table_locks.py): which table a handler's lock is for ---
def _session_table_id(*_args, **_kwargs):
    """Lock resolver: the table this socket is in."""
    return session_tables.get(request.sid)


def _seat_table_id(*_args, **_kwargs):
    """Lock resolver: the table where this socket's player has a seat."""
    info = player_sessions.get(request.sid)
    if not isinstance(info, dict):
        return None
    current = tables.get(session_tables.get(request.sid))
    if current is not None and current.get_player(info.get('player_id')) is not None:
        return current.id
    for tid, t in list(tables.items()):
        if t.get_player(info.get('player_id')) is not None:
            return tid
    return None


def _known_table_id(table_id):
    """table_id if that table exists (in memory or in the database), else None: a made-up id from a client
    must not create a lock (table_locks rule 6)."""
    if not isinstance(table_id, str) or not table_id or len(table_id) > 64:
        return None
    if table_id in tables:
        return table_id
    try:
        return table_id if db.get_table(table_id) else None
    except Exception:
        return None


def _data_table_id(data=None, *_args, **_kwargs):
    """Lock resolver: the table_id field of the event data."""
    return _known_table_id(data.get('table_id')) if isinstance(data, dict) else None


def _first_arg(table_id=None, *_args, **_kwargs):
    """Lock resolver: a helper whose first argument is the table id."""
    return table_id


def _json_table_id(*_args, **_kwargs):
    """Lock resolver: the table_id field of a JSON request body."""
    body = request.get_json(silent=True)
    return _known_table_id(body.get('table_id')) if isinstance(body, dict) else None


def seated_elsewhere(player_id: str, table_id: Optional[str] = None) -> Optional[Table]:
    """The table (other than table_id) where this player already sits. One Player object per user is shared by
    every table it joins, so sitting at two tables at once would share chips, cards and status between them."""
    for tid, t in tables.items():
        if tid != table_id and t.get_player(player_id) is not None:
            return t
    return None


@locked_table(_first_arg)
def depart_table(table_id: str, player_id: str) -> None:
    """Take a player off a table the way the leave_table event does (memory, database, broadcast, clean-up)."""
    table = tables.get(table_id)
    if not table or table.get_player(player_id) is None:
        return
    table.remove_player(player_id)
    db.leave_table(table_id, player_id)
    socketio.emit('player_left', {'player_id': player_id, 'table': table.get_table_state()}, room=table_id)
    for sid, info in list(player_sessions.items()):
        if isinstance(info, dict) and info.get('player_id') == player_id:
            if session_tables.get(sid) == table_id:
                del session_tables[sid]
            leave_room(table_id, sid=sid, namespace='/')
    if not check_and_cleanup_table(table_id):
        try:
            after_player_departure(table_id)
        except Exception as e:
            print(f"❌ 离桌后处理失败: {e}")
    socketio.emit('lobby_update')
    socketio.emit('stats_update', {'online_players': len(player_sessions), 'active_tables': len(tables)})


# table_id -> player ids whose reconnect grace expired while they were all-in: removed in handle_hand_end
pending_departures: Dict[str, set] = {}
# player id -> when the absent-removal timer for them fires (time.time()): their seat is still theirs until then
absent_until: Dict[str, float] = {}


@locked_table(_first_arg)
def depart_pending(table_id: str) -> bool:
    """After a hand is settled: remove the players recorded in pending_departures who are still offline.
    Returns True when a departure finished the tournament (after_player_departure has then sent game_over)."""
    table = tables.get(table_id)
    t = table.tournament if table else None
    was_finished = bool(t and t.finished)
    for pid in list(pending_departures.pop(table_id, ())):
        if any(isinstance(s, dict) and s.get('player_id') == pid for s in list(player_sessions.values())):
            continue   # reconnected meanwhile
        try:
            depart_table(table_id, pid)
        except Exception as e:
            print(f"❌ 移除断线全下玩家失败: {e}")
    return bool(t and t.finished and not was_finished)


def hand_unsettled(table) -> bool:
    """A hand has been dealt and its pot not yet awarded (includes SHOWDOWN, unlike hand_in_progress)."""
    return table.game_stage not in (GameStage.WAITING, GameStage.FINISHED)


def other_table_blocker(player_id: str, table_id: Optional[str] = None) -> Optional[str]:
    """Read-only. Before creating or joining table_id: an error message if the player's seat at another table
    cannot be given up (live in an unsettled hand there, or chips in a running tournament), else None.
    An abandoned seat elsewhere is not a blocker: leave_other_table() frees it once the new seat exists, so a
    create or join that fails at any step keeps the old seat."""
    other = seated_elsewhere(player_id, table_id)
    if other is None:
        return None
    p = other.get_player(player_id)
    live_in_hand = hand_unsettled(other) and p.status in (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)
    in_tournament = (other.tournament is not None and other.tournament.started
                     and not other.tournament.finished and p.chips > 0)
    if live_in_hand or in_tournament:
        return f'你还在房间「{other.title}」的牌局中，请先回到该房间离开'
    return None


def leave_other_table(player_id: str, table_id: Optional[str] = None) -> None:
    """Free an abandoned seat at any table other than table_id (call once the player is seated at table_id)."""
    other = seated_elsewhere(player_id, table_id)
    if other is not None:
        try:
            depart_table(other.id, player_id)
        except Exception as e:   # the new seat already exists: report, do not fail the create/join
            print(f"❌ 离开原房间失败: {e}")
            traceback.print_exc()


def online_player_ids() -> set:
    return {info.get('player_id') for info in list(player_sessions.values()) if isinstance(info, dict)}


socket_logins: Dict[str, tuple] = {}   # socket sid -> (user id, login nonce 'sn') of its session cookie


def name_in_live_use(user_id: str, except_sid: Optional[str] = None) -> bool:
    """A name without a password cannot be taken by another session while it is in live use: a connected socket
    (other than except_sid), or a seat in an unsettled hand or in a running tournament (option B), or a seat with
    chips whose holder dropped out and is still inside the reconnect grace or waiting to leave after this hand
    (else a stranger typing the name inherits the seat and chips)."""
    for sid, info in list(player_sessions.items()):
        if sid != except_sid and isinstance(info, dict) and info.get('player_id') == user_id:
            return True
    for table in list(tables.values()):
        p = table.get_player(user_id)
        if p is None or p.is_bot:
            continue
        t = table.tournament
        if hand_unsettled(table) or (t is not None and t.started and not t.finished and p.chips > 0):
            return True
        if p.chips > 0 and (absent_until.get(user_id, 0.0) > time.time()
                            or user_id in pending_departures.get(table.id, ())):
            return True
    return False


def disconnect_sockets(user_id: str, keep_login: Optional[str] = None, only_login: Optional[str] = None) -> None:
    """Close the game sockets of a user: all of them, all but one login (keep_login), or one login (only_login).
    Used at logout and password change; the closed pages reconnect with whatever cookie they now have."""
    for sid, (uid, login) in list(socket_logins.items()):   # not player_sessions: a newer tab drops older ones there
        if uid != user_id:
            continue
        if keep_login is not None and login == keep_login:
            continue
        if only_login is not None and login != only_login:
            continue
        try:
            socketio.server.disconnect(sid, namespace='/')
        except Exception as e:
            print(f"⚠️ 断开会话失败 {sid}: {e}")


def blinds_off(table) -> bool:
    """A running tournament (started, not finished) where absent players are blinded off rather than removed
    (POKER_ABSENT_TOURNAMENT). Before the start and after the end, absent players leave after the grace as before."""
    t = table.tournament
    return t is not None and t.started and not t.finished and POKER_ABSENT_TOURNAMENT == 'blind_off'


def tournament_over(table) -> None:
    """The tournament just finished: players who are away were kept while it ran (blind-off); now they leave after
    the usual grace, so a finished table with nobody left online is closed."""
    online = online_player_ids()
    for p in table.players:
        if not p.is_bot and p.id not in online:
            schedule_absent_removal(p.id, p.nickname, POKER_RECONNECT_GRACE, {table.id})


def check_votes(table_id: str) -> None:
    """Under the table lock. Bots vote; if every voter (vote_voters) has voted, the next hand starts. Called after a
    vote, and after a disconnect in blind-off mode (the player who left no longer counts, so the vote may now be
    complete). With no voter online nothing starts."""
    table = tables.get(table_id)
    if table is None or table.hand_in_progress():
        return
    votes = next_round_votes.setdefault(table_id, {})
    for p in table.players:
        if p.is_bot and p.id not in votes:
            votes[p.id] = True
    voters = vote_voters(table)
    all_voted = bool(voters) and all(p.id in votes for p in voters)
    print(f"🗳️ 投票检查: 投票人数={len(voters)}, 当前投票数={len(votes)}, 全部投票={all_voted}")
    socketio.emit('next_round_vote_update', {
        'votes': len(votes),
        'required': len(voters),
        'players_voted': [p.nickname for p in table.players if p.id in votes]
    }, room=table_id)
    if all_voted:
        print(f"🎮 所有人投票完成，调用start_next_round")
        start_next_round(table_id)


def vote_voters(table) -> list:
    """Humans whose vote starts the next hand. In blind-off mode absent players do not hold the table up."""
    humans = [p for p in table.players if not p.is_bot]
    if blinds_off(table):
        online = online_player_ids()
        humans = [p for p in humans if p.id in online]
    return humans


def back_online(table, player_id: str) -> None:
    """A player of this table is connected again: they act for themselves from now on."""
    away = getattr(table, 'away_ids', None)
    if away:
        away.discard(player_id)


def remove_if_still_absent(player_id: str, nickname: str, table_ids=None) -> None:
    """Take a player who has not come back off their tables (all tables, or only table_ids). A tournament table in
    blind-off mode keeps them. An all-in player in an unsettled hand is removed when that hand is settled."""
    if player_id in online_player_ids():
        return
    print(f"移除未重连的玩家 {nickname}")
    tables_to_check = []
    for table_id, table in list(tables.items()):
        if table_ids is not None and table_id not in table_ids:
            continue
        with table_lock(table_id):
            if blinds_off(table):
                continue
            for player in [p for p in table.players if p.id == player_id]:
                # all-in: still owed a share of the pot. handle_hand_end removes them once the
                # hand is settled (no time limit, and no thread waiting on a stalled table)
                if hand_unsettled(table) and player.status == PlayerStatus.ALL_IN:
                    pending_departures.setdefault(table_id, set()).add(player.id)
                    continue
                table.remove_player(player.id)
                db.leave_table(table_id, player.id)  # 从数据库移除
                socketio.emit('player_left', {
                    'nickname': player.nickname,
                    'remaining_players': len(table.players),
                    'table': table.get_table_state()
                }, room=table_id)
                tables_to_check.append(table_id)
    # 检查并清理空房间
    for table_id in set(tables_to_check):
        if not check_and_cleanup_table(table_id):
            try:
                after_player_departure(table_id)
            except Exception as e:
                print(f"❌ 断线移除后处理失败: {e}")
    socketio.emit('stats_update', {'online_players': len(player_sessions), 'active_tables': len(tables)})


def schedule_absent_removal(player_id: str, nickname: str, delay: float, table_ids=None) -> None:
    """The one timer for absent players: a disconnect (POKER_RECONNECT_GRACE) and a restore after a restart
    (POKER_RESTORE_ABSENT_TIMEOUT) both use it."""
    absent_until[player_id] = max(absent_until.get(player_id, 0.0), time.time() + delay)
    def run():
        time.sleep(delay)
        try:
            remove_if_still_absent(player_id, nickname, table_ids)
        except Exception as e:
            print(f"❌ 移除未重连玩家失败: {e}")
    socketio.start_background_task(run)


def schedule_restored_absent(table) -> None:
    """After a restart: tournament players restored as disconnected leave after POKER_RESTORE_ABSENT_TIMEOUT
    unless they come back (eliminate mode; 0 = never). In blind-off mode they stay and are blinded off."""
    if table.tournament is None or blinds_off(table) or POKER_RESTORE_ABSENT_TIMEOUT <= 0:
        return
    for p in table.players:
        if not p.is_bot and p.status == PlayerStatus.DISCONNECTED:
            schedule_absent_removal(p.id, p.nickname, POKER_RESTORE_ABSENT_TIMEOUT, {table.id})


def mark_offline_humans(table) -> None:
    """Before dealing: a human with no live session is DISCONNECTED (not dealt in), whatever status the last hand
    left them with. Players who went offline while folded or all-in keep that status until here.
    In blind-off mode the engine deals DISCONNECTED players in anyway and acts for them (Table.deal_in_absent)."""
    table.deal_in_absent = blinds_off(table)
    online = online_player_ids()
    for p in table.players:
        if not p.is_bot and p.id not in online and p.status not in (PlayerStatus.BROKE, PlayerStatus.DISCONNECTED):
            p.status = PlayerStatus.DISCONNECTED


@locked_table(_first_arg)
def after_player_departure(table_id: str) -> None:
    """A player has been removed (Leave button, or the delayed removal after a disconnect).
    No hand in progress: a tournament records the departure now and finishes if one player with chips is left.
    Hand in progress: drive the game flow, so a hand left with one player is settled (and, in a tournament,
    the departure is recorded by that settlement)."""
    table = tables.get(table_id)
    if table is None:
        return
    if table.game_stage in (GameStage.WAITING, GameStage.FINISHED):
        t = table.tournament
        if t is None or not t.started or t.finished:
            return
        t.record_departures(table)
        checkpoint_table(table)
        if t.finished:
            next_round_votes.pop(table_id, None)
            socketio.emit('game_over', build_game_over_data(table), room=table_id)
            tournament_over(table)
    else:
        process_bot_actions(table_id)


def process_bot_actions(table_id: str):
    """处理机器人动作。同一牌桌同时只允许一个处理循环，避免两个任务替同一个机器人重复行动"""
    lock = _bot_processing_locks.setdefault(table_id, threading.Lock())
    while True:
        if not lock.acquire(blocking=False):
            print(f"⏭️ 房间 {table_id} 已有机器人处理在进行，跳过")
            return None
        try:
            with table_lock(table_id):
                result = _process_bot_actions_locked(table_id)
        finally:
            lock.release()
        # 处理结束的瞬间可能有玩家刚行动而被跳过：若仍轮到机器人，则再处理一轮
        with table_lock(table_id):
            table = tables.get(table_id)
            if (result and result.get('hand_complete')) or not table or table.game_stage == GameStage.FINISHED:
                return result
            current = table.get_current_player()
            if not (current and table.acts_automatically(current)):
                return result


def _process_bot_actions_locked(table_id: str):
    """处理机器人动作（调用方需持有该牌桌的处理锁）"""
    try:
        if table_id not in tables:
            return
        
        table = tables[table_id]
        
        # 设置机器人逐步行动回调：每个机器人行动后立即广播桌面状态，让玩家看到节奏
        def _bot_action_callback(player):
            try:
                socketio.emit('table_updated', table.get_table_state(), room=table_id)
            except Exception as e:
                print(f"⚠️ 机器人行动广播失败: {e}")
        table.on_bot_action = _bot_action_callback
        table.sleep_unlocked = lambda seconds: sleep_unlocked(table_id, seconds)
        
        # 🔧 修复：如果游戏已结束，不处理机器人动作
        if table.game_stage == GameStage.FINISHED:
            print(f"🛑 游戏已结束，停止机器人处理 (table_id: {table_id})")
            return None
        
        # 检查是否有机器人需要行动，如果有就先通知前端
        current_player = table.get_current_player()
        if current_player and current_player.is_bot:
            # 获取机器人等级和对应的思考时间 - 每个机器人决策间隔1秒
            from poker_engine.bot import BotLevel
            thinking_delays = {
                BotLevel.BEGINNER: 1.0,      # 初级 1秒
                BotLevel.INTERMEDIATE: 1.0,  # 中级 1秒
                BotLevel.ADVANCED: 1.0,      # 高级 1秒
                BotLevel.GOD: 1.0            # 德州扑克之神 1秒
            }
            delay = thinking_delays.get(current_player.bot_level, 0.0)
            
            # 增强调试信息
            print(f"🤖 机器人行动准备: {current_player.nickname}")
            print(f"  - 机器人ID: {current_player.id}")
            print(f"  - 机器人类型: {type(current_player)}")
            print(f"  - 是否是Bot实例: {isinstance(current_player, Bot)}")
            print(f"  - bot_level属性存在: {hasattr(current_player, 'bot_level')}")
            if hasattr(current_player, 'bot_level'):
                print(f"  - 机器人等级: {current_player.bot_level}")
                print(f"  - 等级值: {current_player.bot_level.value}")
                print(f"  - 等级类型: {type(current_player.bot_level)}")
                print(f"  - 思考时间: {delay}秒")
            else:
                print(f"  - ❌ 机器人缺少bot_level属性，使用默认延迟1秒")
                delay = 1.0
            
            # 通知前端机器人正在思考
            socketio.emit('bot_thinking', {
                'bot_name': current_player.nickname,
                'bot_level': current_player.bot_level.value,
                'thinking_time': delay
            }, room=table_id)
        
        result = table.process_bot_actions()
        
        # 调试：打印机器人处理结果
        print(f"🤖 机器人处理结果: {result}")
        print(f"🤖 游戏阶段: {table.game_stage.value}")
        
        # 检查是否手牌结束
        if result and result.get('hand_complete'):
            print(f"🏆 机器人处理导致手牌结束")
            showdown_info = result.get('showdown_info', {})
            winner = result.get('winner')
            print(f"🏆 准备调用handle_hand_end，winner: {winner}, showdown_info: {showdown_info}")
            handle_hand_end(table_id, winner, showdown_info)
            return result
        else:
            print(f"🔍 手牌未结束，继续游戏流程")
        
        # 广播更新后的桌面状态
        socketio.emit('table_updated', table.get_table_state(), room=table_id)
        
        # 检查是否轮到人类玩家行动
        current_player = table.get_current_player()
        if current_player and not current_player.is_bot:
            # 检查玩家是否有筹码
            if current_player.chips <= 0 or current_player.status.value == 'broke':
                print(f"🚫 玩家 {current_player.nickname} 没有筹码，跳过行动通知")
                return result
                
            # 找到该玩家的session并发送行动通知
            player_session = None
            for session_id, session_info in player_sessions.items():
                if session_info['player_id'] == current_player.id:
                    player_session = session_id
                    break
            
            if player_session:
                print(f"🎯 轮到人类玩家 {current_player.nickname} 行动")
                socketio.emit('your_turn', _your_turn_payload(table, current_player), room=player_session)
                
                return result
    except Exception as e:
        print(f"❌ 处理机器人动作失败: {e}")
        return None

@locked_table(_first_arg)
def handle_restart_needed(table_id: str, state_type, data: Dict):
    """处理需要重启的回调"""
    try:
        print(f"🔄 收到重启信号: {table_id} - {data}")
        
        # 检查房间是否还存在
        if table_id not in tables:
            print(f"❌ 房间 {table_id} 不存在，跳过重启")
            return
        
        table = tables[table_id]
        hand_number = data.get('hand_number', 0)
        
        print(f"🔍 检查房间状态: table_id={table_id}, 房间存在=True")
        print(f"🔍 房间玩家数量: {len(table.players)}")
        
        # 检查玩家状态
        active_players = [p for p in table.players if p.status != PlayerStatus.DISCONNECTED]
        print(f"🔍 当前玩家状态:")
        for player in table.players:
            player_type = "🤖" if player.is_bot else "👤"
            print(f"  {player_type} {player.nickname}: 状态={player.status.value}, 筹码=${player.chips}")
        
        if len(active_players) < 2:
            print(f"❌ 玩家数量不足，无法重启 (需要>=2，当前={len(active_players)})")
            mark_restart_completed(table_id, hand_number, success=False)
            return
        
        print("✅ 房间检查通过，开始新手牌...")
        
        # 开始新手牌
        mark_offline_humans(table)
        success = table.start_new_hand()
        if not success:
            print(f"❌ 新手牌创建失败")
            mark_restart_completed(table_id, hand_number, success=False)
            return
        
        print(f"✅ 新手牌创建成功，手牌编号: {table.hand_number}")
        
        # 记录手牌开始到日志数据库
        if table_id in table_sessions:
            session_id_log = table_sessions[table_id]
            hand_id = log_hand_started(session_id_log, table.hand_number, table_id)
            current_hands[table_id] = hand_id
        
        # 记录状态变化
        record_table_state(
            table_id, TableStateChange.HAND_STARTED,
            game_stage=table.game_stage.value,
            hand_number=table.hand_number,
            player_count=len(table.players),
            active_player_count=len(active_players),
            pot=table.pot,
            current_bet=table.current_bet
        )
        
        # 发送手牌给人类玩家
        for player in table.players:
            if not player.is_bot and player.status == PlayerStatus.PLAYING:
                player_session = None
                for session_id, player_id in player_sessions.items():
                    if player_id == player.id:
                        player_session = session_id
                        break
                
                if player_session and len(player.hole_cards) == table.variant.hole_cards:
                    print(f"📤 发送手牌给玩家: {player.nickname}")
                    socketio.emit('your_cards', private_cards_payload(player), room=player_session)
        
        # 广播新手牌开始
        print(f"📡 广播新手牌开始事件...")
        socketio.emit('hand_started', {
            'table': table.get_table_state()
        }, room=table_id)
        
        print(f"房间 {table.title} 自动开始新手牌")
        
        # 后台显示所有玩家的手牌
        print("=" * 50)
        print(f"🃏 新一轮玩家手牌信息 (手牌#{table.hand_number})：")
        for i, player in enumerate(table.players):
            if player.status == PlayerStatus.PLAYING and len(player.hole_cards) == table.variant.hole_cards:
                cards_str = " ".join(f"{c.rank.symbol}{c.suit.value}" for c in player.hole_cards)
                player_type = "🤖" if player.is_bot else "👤"
                print(f"  {player_type} {player.nickname}: {cards_str} (筹码: ${player.chips}, 状态: {player.status.value})")
        print(f"🎯 游戏阶段: {table.game_stage.value}")
        print(f"💰 当前底池: ${table.pot}")
        print(f"💵 当前投注: ${table.current_bet}")
        print("=" * 50)
        
        # 启动机器人处理
        def start_bot_processing():
            time.sleep(1)  # 给玩家一点时间接收状态
            process_bot_actions(table_id)
        
        threading.Thread(target=start_bot_processing, daemon=True).start()
        
        # 标记重启完成
        mark_restart_completed(table_id, hand_number, success=True)
        
        # 🔧 新增：在重启前保存所有玩家筹码到数据库
        print(f"💾 保存玩家筹码到数据库...")
        for player in table.players:
            if not player.is_bot:  # 只保存人类玩家
                try:
                    update_player_chips(player.id, player.chips)
                    print(f"💰 保存玩家筹码: {player.nickname} -> ${player.chips}")
                except Exception as e:
                    print(f"❌ 保存筹码失败: {player.nickname} - {e}")
        
        # 如果房间没有人类玩家了，关闭房间
        human_players = [p for p in table.players if not p.is_bot]
        if len(human_players) == 0:
            print(f"房间 {table_id} 已关闭（无人类玩家）")
            if table_id in tables:
                del tables[table_id]
                pending_departures.pop(table_id, None)
            if table_id in next_round_votes:
                del next_round_votes[table_id]
        
    except Exception as e:
        print(f"❌ 处理重启失败: {e}")
        hand_number = data.get('hand_number', 0)
        mark_restart_completed(table_id, hand_number, success=False)


def get_lan_ips() -> List[str]:
    """本机的局域网 IPv4 地址（私有网段），默认路由所在网卡排在最前。
    不包含回环、链路本地以及 100.64.0.0/10（NordVPN、Tailscale 等 VPN 常用）地址"""
    import socket
    import ipaddress

    candidates = []
    try:
        # 连接一个外部地址（UDP 不会真正发包）以得到默认路由网卡的 IP
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            candidates.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        candidates += [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass

    ips = []
    for ip in candidates:
        addr = ipaddress.ip_address(ip)
        if addr.is_private and not addr.is_loopback and not addr.is_link_local and ip not in ips:
            ips.append(ip)
    return ips


def is_bot_practice(table) -> bool:
    """纯人机练习：牌桌上最多只有 1 名真人玩家。牌型分析/胜率等辅助功能仅在此时可用"""
    return sum(1 for p in table.players if not p.is_bot) <= 1


def validate_nickname(nickname: str) -> bool:
    """验证昵称格式"""
    if not nickname or len(nickname.strip()) == 0:
        return False
    
    nickname = nickname.strip()
    if len(nickname) > 20 or len(nickname) < 1:
        return False
    
    # 允许中文、英文、数字和基本符号
    pattern = r'^[\u4e00-\u9fa5a-zA-Z0-9_\-\s]+$'
    return bool(re.match(pattern, nickname))


# REST API 路由

@app.context_processor
def _csrf_for_templates():
    return {'csrf_token': auth.csrf_token}


@app.route('/')
def index():
    """主页"""
    return render_template('index.html')


@app.route('/lobby')
def lobby():
    """大厅页面"""
    return render_template('lobby.html')


@app.route('/table/<table_id>')
def table_page(table_id):
    """牌桌页面"""
    if table_id not in tables:
        return "牌桌不存在", 404
    return render_template('table.html', table_id=table_id)


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _user_json(row):
    return {'id': row['id'], 'nickname': row['nickname'], 'chips': row.get('chips', 1000),
            'account': bool(row.get('password_hash'))}


def _fail(status, code, message):
    return jsonify({'success': False, 'code': code, 'message': message}), status


@app.before_request
def _csrf_guard():
    """Every POST to /api/ must carry the session's CSRF token (X-CSRF-Token), which only pages of this site get."""
    if request.method == 'POST' and request.path.startswith('/api/') and not auth.csrf_ok():
        return _fail(403, 'csrf', '页面已过期，请刷新后重试')


@app.route('/api/me', methods=['GET'])
def api_me():
    """Who this session is (or null), and the CSRF token for the page's POSTs."""
    me = auth.current_user(db)
    return jsonify({'success': True, 'user': _user_json(me) if me else None, 'csrf': auth.csrf_token(),
                    'require_accounts': auth.REQUIRE_ACCOUNTS, 'name_claim': auth.NAME_CLAIM})


@app.route('/api/join', methods=['POST'])
def join_game():
    """Enter with a name that has no password (a guest). A name with a password needs /api/login; a free name of
    this kind is anyone's while nobody is using it (README: guests)."""
    try:
        if auth.REQUIRE_ACCOUNTS:
            return _fail(403, 'accounts_required', '本服务器需要注册账号，请登录或注册')
        nickname = (_json_body().get('nickname') or '').strip()
        if not validate_nickname(nickname):
            return _fail(400, 'bad_nickname', '昵称无效。请使用2-20个字符，仅包含字母、数字、中文和基本符号。')
        me = auth.current_user(db)
        made = False
        if me and me['nickname'] == nickname:
            row = me
        else:
            row = db.get_user_by_nickname(nickname)
            if row and row.get('password_hash'):
                return _fail(409, 'login_required', '该昵称已注册账号，请输入密码登录')
            if row and name_in_live_use(row['id']):
                return _fail(409, 'name_in_use', '该昵称正在使用中，请换一个')
            if row is None:
                row = db.get_user(db.create_user(nickname))
                made = True
        db.update_user_activity(row['id'])
        if not (me and me['id'] == row['id']):
            auth.login_session(row)
        if made:
            session['made'] = row['id']          # created by this session: it may set a password without a claim
        if row['id'] not in players:
            players[row['id']] = Player(row['id'], row['nickname'], row['chips'])
        return jsonify({'success': True, 'player': _user_json(row), 'csrf': auth.csrf_token()})
    except Exception as e:
        print(f"加入游戏失败: {e}")
        return _fail(500, 'server', '服务器错误，请稍后重试')


register_limit = auth.RateLimiter(auth.LOGIN_MAX_FAILS * 2, auth.LOGIN_WINDOW_S)


@app.route('/api/register', methods=['POST'])
def api_register():
    """Set a password on a name: a new name, a name this session created, or (POKER_NAME_CLAIM) an existing name
    without a password: with an admin's one-time code (code), by being first (open), or never (off)."""
    try:
        ip = auth.client_ip()
        if register_limit.blocked(ip):
            return _fail(429, 'rate_limited', '尝试次数过多，请稍后再试')
        register_limit.fail(ip)                     # every attempt counts (registering is not a login)
        data = _json_body()
        nickname = (data.get('nickname') or '').strip()
        password = data.get('password')
        code = (data.get('claim_code') or '').strip() or None
        if not validate_nickname(nickname):
            return _fail(400, 'bad_nickname', '昵称无效。请使用2-20个字符，仅包含字母、数字、中文和基本符号。')
        if not auth.valid_password(password):
            return _fail(400, 'bad_password', f'密码长度需在 {auth.PASSWORD_MIN}-{auth.PASSWORD_MAX} 个字符之间')
        me = auth.current_user(db)
        row = db.get_user_by_nickname(nickname)
        if row is None:
            uid = db.create_user(nickname)
            if not db.claim_password(uid, auth.hash_password(password)):
                return _fail(409, 'name_taken', '该昵称已被注册')
        else:
            if row.get('password_hash'):
                return _fail(409, 'name_taken', '该昵称已被注册')
            own = session.get('made') == row['id']
            if not own and not auth.claim_allowed(row, code):
                if auth.NAME_CLAIM == 'off':
                    return _fail(403, 'claim_off', '旧昵称不能认领，请换一个新昵称注册')
                return _fail(403, 'claim_code_required', '这个昵称已有人用过；认领需要管理员发的认领码')
            if name_in_live_use(row['id']) and not (me and me['id'] == row['id']):
                return _fail(409, 'name_in_use', '该昵称正在使用中')
            uid = row['id']
            if not db.claim_password(uid, auth.hash_password(password)):
                return _fail(409, 'name_taken', '该昵称已被注册')
        row = db.get_user(uid)
        old_login = session.get('sn') if me and me['id'] == uid else None
        auth.login_session(row)                     # new session (rotation); the epoch bump voided older ones
        if old_login:
            disconnect_sockets(uid, keep_login=session['sn'])
        return jsonify({'success': True, 'player': _user_json(row), 'csrf': auth.csrf_token()})
    except Exception as e:
        print(f"注册失败: {e}")
        return _fail(500, 'server', '服务器错误，请稍后重试')


@app.route('/api/login', methods=['POST'])
def api_login():
    """Log in to an account. 5 failures per (address, name) or 20 per address in 15 minutes -> 429."""
    try:
        data = _json_body()
        nickname = (data.get('nickname') or '').strip()[:21]   # over 20 (validate_nickname) is no account; short key
        password = data.get('password')
        ip = auth.client_ip()
        key = (ip, nickname)
        if auth.login_limit.blocked(key) or auth.ip_limit.blocked(ip):
            return _fail(429, 'rate_limited', '尝试次数过多，请稍后再试')
        row = db.get_account_by_nickname(nickname) if nickname else None
        if row is None or not auth.password_ok(row.get('password_hash'), password):
            auth.login_limit.fail(key)
            auth.ip_limit.fail(ip)
            return _fail(401, 'bad_credentials', '昵称或密码不正确')
        auth.login_session(row)
        db.update_user_activity(row['id'])
        return jsonify({'success': True, 'player': _user_json(row), 'csrf': auth.csrf_token()})
    except Exception as e:
        print(f"登录失败: {e}")
        return _fail(500, 'server', '服务器错误，请稍后重试')


@app.route('/api/logout', methods=['POST'])
def api_logout():
    """End this session (and its sockets). everywhere=true: every session of the user."""
    me = auth.current_user(db)
    login = session.get('sn')
    everywhere = bool(_json_body().get('everywhere'))
    auth.logout_session()
    if me:
        if everywhere:
            db.bump_session_epoch(me['id'])
            disconnect_sockets(me['id'])
        elif login:
            disconnect_sockets(me['id'], only_login=login)
    return jsonify({'success': True, 'csrf': auth.csrf_token()})


@app.route('/api/password', methods=['POST'])
@auth.require_user(db)
def api_password():
    """Change the password of the logged-in account. Every other session of the user ends."""
    me = auth.current_user(db)
    data = _json_body()
    if not me.get('password_hash'):
        return _fail(400, 'no_account', '请先注册')
    if not auth.password_ok(me['password_hash'], data.get('old_password')):
        ip = auth.client_ip()
        auth.login_limit.fail((ip, me['nickname']))
        return _fail(403, 'bad_credentials', '原密码不正确')
    if not auth.valid_password(data.get('new_password')):
        return _fail(400, 'bad_password', f'密码长度需在 {auth.PASSWORD_MIN}-{auth.PASSWORD_MAX} 个字符之间')
    db.set_password(me['id'], auth.hash_password(data['new_password']))
    auth.login_session(db.get_user(me['id']))
    disconnect_sockets(me['id'], keep_login=session['sn'])
    return jsonify({'success': True, 'csrf': auth.csrf_token()})


@app.route('/api/tables', methods=['GET'])
def get_tables():
    """获取所有活跃房间列表"""
    try:
        # 从数据库获取活跃房间
        db_tables = db.get_all_active_tables()
        
        # 获取请求者已加入的房间（用于大厅显示"进入房间"而不是"房间已满"）
        player_id = request.args.get('player_id')
        member_table_ids = set()
        if player_id:
            try:
                member_table_ids = set(db.get_player_table_ids(player_id))
            except Exception as e:
                print(f"获取玩家房间列表失败: {e}")
        
        # 转换为前端需要的格式
        tables_data = []
        for table_data in db_tables:
            # 同步内存中的Table对象
            table_id = table_data['id']
            with table_lock(table_id):
                restore_failed = False
                if table_id not in tables:
                    # 如果内存中没有，创建一个新的Table对象
                    try:
                        tables[table_id] = table_from_db_row(table_data)
                    except Exception as e:
                        # 一个房间的检查点损坏不能让整个大厅列表失败：跳过它（进入该房间时会报错）
                        print(f"❌ 房间 {table_id} 无法从数据库恢复，大厅中不显示: {e}")
                        restore_failed = True
            if restore_failed:
                continue
            
            # 构建返回数据
            table_info = {
                'id': table_id,
                'title': table_data['title'],
                'small_blind': table_data['small_blind'],
                'big_blind': table_data['big_blind'],
                'max_players': table_data['max_players'],
                'current_players': table_data['player_count'],
                'game_stage': table_data['game_stage'],
                'game_mode': table_data.get('game_mode', 'blinds'),
                'ante_percentage': table_data.get('ante_percentage', 0.02),
                'variant': table_data.get('variant') or 'nlhe',
                **tables[table_id].variant.room_options(),   # e.g. the Short Deck hand order
                'created_by': table_data['creator_nickname'],
                'created_by_id': table_data['created_by'],
                'created_at': table_data['created_at'],
                'is_member': table_id in member_table_ids,
                'tournament': tables[table_id].tournament is not None if table_id in tables else False
            }
            tables_data.append(table_info)
        
        return jsonify({
            'success': True,
            'tables': tables_data
        })
        
    except Exception as e:
        print(f"获取房间列表失败: {e}")
        return jsonify({
            'success': False,
            'message': '获取房间列表失败'
        }), 500


@app.route('/api/stats', methods=['GET'])
def get_stats():
    """获取服务器统计信息"""
    try:
        # 获取在线玩家数（通过session管理）
        online_players = len(player_sessions)
        print(f"🔍 当前在线玩家数: {online_players}, 会话: {list(player_sessions.keys())}")
        
        # 获取活跃房间数 - 使用内存中的tables而不是数据库
        active_tables = len(tables)
        
        # 计算总游戏中玩家数
        total_players_in_game = 0
        for table in tables.values():
            human_players = [p for p in table.players if not p.is_bot]
            total_players_in_game += len(human_players)
        
        stats = {
            'online_players': online_players,
            'active_tables': active_tables,
            'players_in_game': total_players_in_game
        }
        
        print(f"📊 统计信息: {stats}")
        
        return jsonify({
            'success': True,
            'stats': stats
        })
        
    except Exception as e:
        print(f"获取统计信息失败: {e}")
        return jsonify({
            'success': False,
            'message': '获取统计信息失败'
        }), 500


@app.route('/api/showdown_history/<table_id>', methods=['GET'])
def get_showdown_history(table_id):
    """获取牌桌的摊牌历史记录"""
    try:
        from game_logger import game_logger
        
        # 获取该牌桌的最近几手摊牌记录
        with game_logger.get_connection() as conn:
            cursor = conn.cursor()
            
            # 查询最近10手的摊牌详情
            cursor.execute('''
                SELECT h.id, h.hand_number, h.ended_at, h.winner_nickname, h.pot,
                       sd.player_id, sd.nickname, sd.is_bot, sd.hole_cards, 
                       sd.hand_description, sd.rank_position, sd.result, sd.winnings
                FROM hands h
                LEFT JOIN showdown_details sd ON h.id = sd.hand_id
                WHERE h.table_id = ? AND h.status = 'completed' 
                      AND sd.hand_id IS NOT NULL
                ORDER BY h.ended_at DESC, sd.rank_position ASC
                LIMIT 100
            ''', (table_id,))
            
            rows = cursor.fetchall()
                
            # 按手牌组织数据
            hands_data = {}
            for row in rows:
                hand_id = row[0]
                if hand_id not in hands_data:
                    hands_data[hand_id] = {
                        'hand_id': hand_id,
                        'hand_number': row[1],
                        'ended_at': row[2],
                        'winner_nickname': row[3],
                        'pot': row[4],
                        'players': []
                    }
                
                hands_data[hand_id]['players'].append({
                    'player_id': row[5],
                    'nickname': row[6],
                    'is_bot': bool(row[7]),
                    'hole_cards': json.loads(row[8]) if row[8] else [],
                    'hand_description': row[9],
                    'rank_position': row[10],
                    'result': row[11],
                    'winnings': row[12]
                })
            
            # 转换为列表并按时间排序
            history = list(hands_data.values())
            history.sort(key=lambda x: x['ended_at'], reverse=True)
            
            return jsonify({
                'success': True,
                'history': history[:10]  # 只返回最近10手
            })
            
    except Exception as e:
        print(f"获取摊牌历史失败: {e}")
        return jsonify({
            'success': False,
            'message': f'获取摊牌历史失败: {str(e)}'
        }), 500


def _own_id_or_403(player_id):
    me = auth.current_user(db)
    if player_id and player_id != me['id']:
        return _fail(403, 'forbidden', '只能查看自己的数据')
    return None


@app.route('/api/player_showdown_summary/<player_id>', methods=['GET'])
@auth.require_user(db)
def get_player_showdown_summary(player_id):
    """获取玩家摊牌统计摘要（只能查看自己的）"""
    denied = _own_id_or_403(player_id)
    if denied:
        return denied
    try:
        from game_logger import game_logger
        
        with game_logger.get_connection() as conn:
            cursor = conn.cursor()
            
            # 查询玩家的摊牌统计
            cursor.execute('''
                SELECT 
                    COUNT(*) as total_showdowns,
                    SUM(CASE WHEN result = 'winner' THEN 1 ELSE 0 END) as wins,
                    SUM(CASE WHEN result = 'loser' THEN 1 ELSE 0 END) as losses,
                    SUM(winnings) as total_winnings,
                    AVG(CASE WHEN result = 'winner' THEN winnings ELSE 0 END) as average_winnings,
                    nickname
                FROM showdown_details 
                WHERE player_id = ?
                GROUP BY player_id
            ''', (player_id,))
            
            row = cursor.fetchone()
            
            if not row or row[0] == 0:
                return jsonify({
                    'success': True,
                    'has_data': False,
                    'message': '暂无摊牌记录'
                })
            
            total_showdowns, wins, losses, total_winnings, avg_winnings, nickname = row
            win_rate = round((wins / total_showdowns * 100), 1) if total_showdowns > 0 else 0
            
            # 获取手牌类型分布
            cursor.execute('''
                SELECT hand_rank, COUNT(*) as count
                FROM showdown_details
                WHERE player_id = ?
                GROUP BY hand_rank
                ORDER BY count DESC
            ''', (player_id,))
            
            hand_types = dict(cursor.fetchall())
            
            return jsonify({
                'success': True,
                'has_data': True,
                'nickname': nickname,
                'overall_stats': {
                    'total_showdowns': total_showdowns,
                    'wins': wins,
                    'losses': losses,
                    'win_rate': win_rate,
                    'total_winnings': int(total_winnings) if total_winnings else 0,
                    'average_winnings': round(avg_winnings, 2) if avg_winnings else 0
                },
                'hand_type_distribution': hand_types
            })
        
    except Exception as e:
        print(f"获取玩家摊牌统计失败: {e}")
        return jsonify({
            'success': False,
            'message': f'获取玩家摊牌统计失败: {str(e)}'
        }), 500


@app.route('/api/player_showdown_history/<player_id>', methods=['GET'])
@auth.require_user(db)
def get_player_showdown_history(player_id):
    """获取玩家摊牌历史记录（只能查看自己的）"""
    denied = _own_id_or_403(player_id)
    if denied:
        return denied
    try:
        from game_logger import game_logger
        limit = request.args.get('limit', 10, type=int)
        limit = max(1, min(limit or 10, 100))   # negative = unlimited in SQLite
        limit = min(limit, 50)  # 最多50条记录
        
        with game_logger.get_connection() as conn:
            cursor = conn.cursor()
            
            # 查询玩家的摊牌历史
            cursor.execute('''
                SELECT 
                    sd.hand_id, h.hand_number, h.ended_at, h.winner_nickname, h.pot,
                    sd.nickname, sd.is_bot, sd.hole_cards, sd.hand_description,
                    sd.rank_position, sd.result, sd.winnings
                FROM showdown_details sd
                JOIN hands h ON sd.hand_id = h.id
                WHERE sd.player_id = ?
                ORDER BY h.ended_at DESC
                LIMIT ?
            ''', (player_id, limit))
            
            rows = cursor.fetchall()
            
            history = []
            for row in rows:
                history.append({
                    'hand_id': row[0],
                    'hand_number': row[1],
                    'ended_at': row[2],
                    'winner_nickname': row[3],
                    'pot': row[4],
                    'nickname': row[5],
                    'is_bot': bool(row[6]),
                    'hole_cards': json.loads(row[7]) if row[7] else [],
                    'hand_description': row[8],
                    'rank_position': row[9],
                    'result': row[10],
                    'winnings': row[11]
                })
            
            return jsonify({
                'success': True,
                'history': history
            })
            
    except Exception as e:
        print(f"获取玩家摊牌历史失败: {e}")
        return jsonify({
            'success': False,
            'message': f'获取玩家摊牌历史失败: {str(e)}'
        }), 500


@app.route('/api/win_probability', methods=['POST'])
@auth.require_user(db)
@locked_table(_json_table_id)
def api_win_probability():
    """胜率计算API，仅纯人机练习时可用（玩家 = 本会话的用户）"""
    try:
        data = _json_body()
        table_id = data.get('table_id')
        denied = _own_id_or_403(data.get('player_id'))
        if denied:
            return denied
        player_id = auth.current_user(db)['id']
        if not table_id:
            return jsonify({'success': False, 'message': '参数缺失'}), 400

        # 获取内存中的Table对象
        table = tables.get(table_id)
        if not table:
            return jsonify({'success': False, 'message': '房间不存在'}), 404
        if not is_bot_practice(table):
            return jsonify({'success': False, 'message': '多名真人玩家同桌，辅助功能已关闭'}), 403
        # only a human seated here: a bot's id would return the equity of the bot's real hole cards
        target = table.get_player(player_id)
        if target is None or target.is_bot:
            return jsonify({'success': False, 'message': '无权限访问此功能'}), 403

        result = table.calculate_win_probability(player_id)
        if not result:
            return jsonify({'success': False, 'message': '无法计算胜率，可能未发牌'}), 400
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        print(f"胜率计算API异常: {e}")
        return jsonify({'success': False, 'message': '服务器错误'}), 500


# WebSocket 事件处理

@socketio.on('connect')
def handle_connect():
    """客户端连接。POKER_REQUIRE_ACCOUNTS: a socket without a logged-in session is refused."""
    me = auth.current_user(db)
    if auth.REQUIRE_ACCOUNTS and me is None:
        return False
    if me is not None:
        socket_logins[request.sid] = (me['id'], session.get('sn'))
    try:
        print(f"Client connected: {request.sid}")
        emit('connected', {'session_id': request.sid})
    except Exception as e:
        print(f"连接处理错误: {e}")


@socketio.on('disconnect')
def handle_disconnect():
    """处理玩家断线"""
    try:
        session_id = request.sid
        socket_logins.pop(session_id, None)
        
        if session_id in player_sessions:
            player_info = player_sessions[session_id]
            nickname = player_info['nickname']
            player_id = player_info['player_id']
            
            print(f"玩家 {nickname} 断线")
            
            # 立即清理会话，避免重复计数
            del player_sessions[session_id]
            print(f"会话 {session_id} 立即清理完成")
            
            # 从session_tables中清理
            if session_id in session_tables:
                del session_tables[session_id]
            
            # 广播更新统计信息
            online_players = len(player_sessions)
            active_tables = len(tables)
            socketio.emit('stats_update', {
                'online_players': online_players,
                'active_tables': active_tables
            })
            
            # 玩家断线：标记为断线状态，不移除玩家（30秒内可重连，页面跳转/刷新场景）
            for table_id, table in list(tables.items()):
                with table_lock(table_id):
                    for player in table.players:
                        if player.id == player_id:
                            # mid-hand a folded or all-in player has nothing left to decide: keep the status, so the
                            # all-in stays a contender and the fold stays a fold (mark_offline_humans catches them
                            # before the next hand is dealt)
                            # A player who still has to act stays in the hand too: the table waits for them until the grace
                            # period ends (remove_if_still_absent). Taking them out at once gave the pot away, or left the
                            # table with nobody to act, whenever a phone lost its connection for a second.
                            keep = table.hand_in_progress() and (
                                player.status in (PlayerStatus.FOLDED, PlayerStatus.ALL_IN)
                                or (player.status == PlayerStatus.PLAYING and player in table.hand_players))
                            if (blinds_off(table) and table.hand_in_progress()
                                    and player.status == PlayerStatus.PLAYING and player in table.hand_players):
                                # blind-off: stays in this hand, checked/folded automatically when it is their turn
                                table.away_ids = set(getattr(table, 'away_ids', ())) | {player.id}
                            if player.status != PlayerStatus.BROKE and not keep:
                                player.status = PlayerStatus.DISCONNECTED
                                print(f"玩家 {nickname} 在房间 {table.title} 标记为断线")
                            # 广播更新的房间状态（其他玩家看到"断线"标识）
                            socketio.emit('player_away', {'player_id': player_id}, room=table_id)
                            socketio.emit('table_updated', table.get_table_state(), room=table_id)
                            break
            
            schedule_absent_removal(player_id, nickname, POKER_RECONNECT_GRACE)
            for table_id, table in list(tables.items()):
                if not (blinds_off(table) and table.get_player(player_id) is not None):
                    continue
                if player_id in getattr(table, 'away_ids', ()):
                    # blind-off: if the absent player is the one to act now, act for them
                    socketio.start_background_task(process_bot_actions, table_id)
                elif next_round_votes.get(table_id):
                    # between hands with a vote open: the player who left no longer counts
                    with table_lock(table_id):
                        check_votes(table_id)
            
            print(f"玩家 {nickname} 断线，会话已清理，等待重连...")
    except Exception as e:
        print(f"处理断线错误: {e}")


@socketio.on('register_player')
def handle_register_player(data):
    """处理玩家注册"""
    try:
        # Who this socket is: the session cookie's user if it has one (the nickname sent is ignored); otherwise a
        # name without a password that is not in live use by another session (auth.py, option B).
        me = auth.current_user(db)
        if me is not None:
            player_data = me
            nickname = me['nickname']
        elif auth.REQUIRE_ACCOUNTS:
            emit('error', {'message': '本服务器需要登录账号', 'code': 'login_required'})
            return
        else:
            nickname = (data.get('nickname') or '').strip() if isinstance(data, dict) else ''
            if not nickname:
                emit('error', {'message': '昵称不能为空'})
                return
            if not validate_nickname(nickname):
                # same rule as /api/join: 1-20 chars, CJK / letters / digits / _ - space only
                emit('error', {'message': '昵称只能包含中文、英文、数字、下划线、连字符和空格，长度1-20个字符'})
                return
            player_data = db.get_user_by_nickname(nickname)
            if player_data and player_data.get('password_hash'):
                emit('error', {'message': '该昵称已注册账号，请先登录', 'code': 'login_required'})
                return
            if player_data and name_in_live_use(player_data['id'], except_sid=request.sid):
                emit('error', {'message': '该昵称正在使用中，请换一个', 'code': 'name_in_use'})
                return

        # 检查是否已经有相同昵称的玩家在线
        existing_player = None
        for table_id, table in tables.items():
            for player in table.players:
                if player.nickname == nickname and not player.is_bot:
                    existing_player = player
                    break
            if existing_player:
                break

        # 清理当前会话的重复会话（同一用户的其他标签页）
        old_sessions_to_remove = []
        for sid, session_info in player_sessions.items():
            if session_info['nickname'] == nickname and sid != request.sid:
                old_sessions_to_remove.append(sid)

        if old_sessions_to_remove:
            print(f"发现玩家 {nickname} 的重复会话，清理旧会话")
            for old_sid in old_sessions_to_remove:
                print(f"移除旧会话: {old_sid}")
                if old_sid in player_sessions:
                    del player_sessions[old_sid]
                if old_sid in session_tables:
                    del session_tables[old_sid]
                # 不主动断开旧连接：旧页面的客户端会自动重连并重新注册，反过来把新会话挤掉；
                # 旧会话已从记录中移除，页面关闭时连接会自然断开

            print(f"玩家 {nickname} 旧会话已清理")

        # 创建或获取玩家数据
        if not player_data:
            player_id = db.create_user(nickname)
            player_data = db.get_user(player_id)
        
        if not player_data:
            emit('error', {'message': '玩家创建失败'})
            return
        
        # 注册会话
        session_id = request.sid
        player_sessions[session_id] = {
            'player_id': player_data['id'],
            'nickname': nickname,
            'timestamp': datetime.now()
        }
        for pending in pending_departures.values():   # back online: a later disconnect gets its own grace period
            pending.discard(player_data['id'])
        absent_until.pop(player_data['id'], None)
        
        print(f"玩家会话注册成功: {nickname} (ID: {player_data['id']}, Session: {session_id})")
        
        emit('register_response', {
            'success': True,
            'nickname': nickname,
            'player_id': player_data['id'],
            'chips': player_data.get('chips', 1000)
        })
        
        # 广播更新统计信息
        online_players = len(player_sessions)
        active_tables = len(tables)
        socketio.emit('stats_update', {
            'online_players': online_players,
            'active_tables': active_tables
        })
        
    except Exception as e:
        print(f"玩家注册错误: {e}")
        emit('error', {'message': '注册失败，请重试'})


def _session_player(*args, **kwargs):
    """The player id of this socket's session (a registered player), or None."""
    info = player_sessions.get(request.sid)
    return info.get('player_id') if isinstance(info, dict) else None


@socketio.on('create_table')
@per_player(_session_player)
def handle_create_table(data):
    """创建牌桌"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        player_info = player_sessions[session_id]
        player_id = player_info['player_id']
        nickname = player_info['nickname']
        busy = other_table_blocker(player_id)
        if busy:
            emit('error', {'message': busy})
            return
        
        if MAX_TABLES and len(tables) >= MAX_TABLES:
            emit('error', {'message': '服务器上的牌桌已满，请稍后再试，或加入已有的牌桌'})
            return

        # 获取创建参数
        title = data.get('name', data.get('title', '新牌桌')).strip()
        max_players = int(data.get('max_players', 9))
        initial_chips = int(data.get('initial_chips', 1000))
        bots_config = data.get('bots', {})
        try:
            variant = Variant.by_name(data.get('variant', 'nlhe'))
        except ValueError:
            emit('error', {'message': '未知的玩法'})
            return
        # room options of the variant (Short Deck: hand order); only the options this variant has are read
        try:
            variant = Variant.for_room(variant.name, {k: data[k] for k in Variant.ROOM_OPTIONS.get(variant.kind, {})
                                                      if k in data}, new_room=True)
        except ValueError:
            emit('error', {'message': '玩法选项无效'})
            return
        # 盲注 / 按比例下注（此前这里没有读取 game_mode，选「按比例下注」的房间实际按盲注进行）
        game_mode = data.get('game_mode', 'blinds')
        if game_mode not in ('blinds', 'ante'):
            emit('error', {'message': '未知的游戏模式'})
            return
        if game_mode == 'ante' and variant.name != 'nlhe':
            emit('error', {'message': '按比例下注只支持德州扑克'})
            return
        try:
            ante_percentage = float(data.get('ante_percentage', 0.02))
        except (TypeError, ValueError):
            ante_percentage = -1
        if game_mode == 'ante' and not 0 < ante_percentage <= 0.5:
            emit('error', {'message': '按比例下注的比例无效'})
            return
        tournament = None
        if data.get('tournament'):
            # 单桌锦标赛：固定起始筹码、按手数升盲；只用盲注结构，不能与按比例下注(ante)组合
            if data.get('game_mode', 'blinds') != 'blinds':
                emit('error', {'message': '锦标赛只支持盲注模式'})
                return
            try:
                hands_per_level = int(data.get('hands_per_level') or DEFAULT_HANDS_PER_LEVEL)
                if not 1 <= hands_per_level <= 100:
                    raise ValueError('hands_per_level must be 1..100')
                sched = data.get('blind_schedule')
                if isinstance(sched, str) and sched.strip():
                    schedule = parse_schedule(sched)
                elif isinstance(sched, list) and sched:
                    schedule = validate_schedule(sched)
                else:
                    schedule = default_schedule(int(data.get('small_blind', 10)), int(data.get('big_blind', 20)))
                if max(bb for _, bb in schedule) > MAX_CHIPS:
                    raise ValueError(f'blinds must not exceed {MAX_CHIPS}')
                tournament = Tournament(initial_chips, schedule, hands_per_level)
            except (ValueError, TypeError) as e:
                emit('error', {'message': f'锦标赛参数无效: {e}'})
                return
            # 房间的盲注 = 盲注表第一级
            data = dict(data, small_blind=schedule[0][0], big_blind=schedule[0][1])
        if tournament is not None and variant.name != 'nlhe':
            emit('error', {'message': '锦标赛目前只支持德州扑克'})
            return
        
        # 验证参数
        if not title or len(title) > 50:
            emit('error', {'message': '房间名称无效'})
            return
        small_blind = int(data.get('small_blind', 10))
        big_blind = int(data.get('big_blind', 20))

        if small_blind <= 0 or big_blind <= small_blind or max_players < 2 or max_players > 9:
            emit('error', {'message': '游戏参数无效'})
            return
        # bounded so stacks fit SQLite's INTEGER: a huge value made the end-of-hand checkpoint fail and hung the table
        if not big_blind <= initial_chips <= MAX_CHIPS or big_blind > MAX_CHIPS:
            emit('error', {'message': f'初始筹码需在大盲注与 {MAX_CHIPS} 之间'})
            return
        
        # 生成房间ID
        import uuid
        table_id = str(uuid.uuid4())
        
        # 创建房间到数据库
        try:
            db_table_id = db.create_table(
                title=title,
                created_by=player_id,
                small_blind=small_blind,
                big_blind=big_blind,
                max_players=max_players,
                initial_chips=initial_chips,
                game_mode=game_mode,
                ante_percentage=ante_percentage,
                variant=variant.name,
                tournament_state=tournament_state_json(tournament),
                variant_options=json.dumps(variant.room_options()) if variant.room_options() else None
            )
            if db_table_id:
                table_id = db_table_id
        except Exception as e:
            print(f"数据库创建房间失败: {e}")
            emit('error', {'message': '创建房间失败，请重试'})
            return
        
        # 创建内存中的Table对象（引擎类按玩法的 family 从注册表取）
        table = families.engine_for(variant)(
            table_id=table_id,
            title=title,
            small_blind=small_blind,
            big_blind=big_blind,
            max_players=max_players,
            initial_chips=initial_chips,
            game_mode=game_mode,
            ante_percentage=ante_percentage,
            variant=variant,
            tournament=tournament
        )

        tables[table_id] = table
        
        # 创建Player对象
        player_data = db.get_user(player_id)
        if not player_data:
            emit('error', {'message': '玩家数据获取失败'})
            return
        
        player = Player(player_id, nickname, initial_chips)
        
        # 创建者自动加入房间
        if table.add_player(player) and db.join_table(table_id, player_id):
            join_room(table_id)
            session_tables[session_id] = table_id
            with table_lock(table_id).released():   # never two table locks at once (table_locks rule 1)
                leave_other_table(player_id, table_id)   # the new room exists: now give up the abandoned seat
            
            # 添加机器人
            bots_added = 0
            total_bots_requested = 0
            if bots_config:
                from poker_engine.bot import Bot, BotLevel
                import uuid
                
                bot_names = {
                    'beginner': ['新手', '菜鸟', '学徒', '小白', '萌新'],
                    'intermediate': ['老司机', '高手', '大神', '专家', '老手'],
                    'advanced': ['大师', '传奇', '王者', '至尊', '无敌'],
                    'god': ['德州之神', '扑克天神', '全知全能', '透视眼', '作弊之王']
                }

                for level, count in bots_config.items():
                    if level in bot_names and count > 0:
                        total_bots_requested += count
                        available_names = bot_names[level]
                        
                        for i in range(count):
                            if len(table.players) >= max_players:
                                break
                                
                            bot_name = f"{available_names[i % len(available_names)]}{bots_added + 1}"
                            bot_id = str(uuid.uuid4())
                            
                            try:
                                level_enum = BotLevel[level.upper()]
                            except KeyError:
                                level_enum = BotLevel.BEGINNER
                            
                            bot = Bot(bot_id, bot_name, initial_chips, level_enum)
                            
                            if table.add_player(bot):
                                # 在users表中创建机器人记录
                                db.ensure_user_row(bot_id, bot_name, initial_chips)
                                
                                # 将机器人也保存到数据库，正确设置is_bot标识
                                if db.join_table(table_id, bot_id):
                                    # 手动更新机器人的is_bot和bot_level字段
                                    db.mark_seat_bot(table_id, bot_id, level_enum.value)
                                    print(f"✅ 机器人 {bot_name} 数据库标识已更新: is_bot=1, bot_level={level_enum.value}")
                                bots_added += 1
                                print(f"机器人 {bot_name} ({level}) 加入房间 {title}")
                            else:
                                print(f"添加机器人 {bot_name} 失败")
            
            emit('room_created', {
                'success': True,
                'table_id': table_id,
                'message': f'房间 "{title}" 创建成功！添加了 {bots_added}/{total_bots_requested} 个机器人'
            })
            
            # 同时发送table_joined事件
            table_state = table.get_table_state()
            print(f"🔍 发送table_joined事件，玩家数: {len(table_state.get('players', []))}")
            for p in table_state.get('players', []):
                print(f"  - {p.get('nickname')} (is_bot: {p.get('is_bot')})")
            
            emit('table_joined', {
                'success': True,
                'table_id': table_id,
                'table': table_state
            })
            
            # 广播新房间创建给所有在大厅的用户
            socketio.emit('lobby_update', {
                'type': 'new_table',
                'table': {
                    'id': table_id,
                    'title': title,
                    'small_blind': small_blind,
                    'big_blind': big_blind,
                    'max_players': max_players,
                    'tournament': tournament is not None,
                    'current_players': len([p for p in table.players if not p.is_bot]),
                    'game_stage': 'waiting',
                    'created_by': nickname
                }
            })
            
            # 广播更新统计信息
            online_players = len(player_sessions)
            active_tables = len(tables)
            socketio.emit('stats_update', {
                'online_players': online_players,
                'active_tables': active_tables
            })
            
            print(f"玩家 {player.nickname} 创建并加入房间 {title} (ID: {table_id}), 添加了 {bots_added} 个机器人")
        else:
            emit('error', {'message': '加入房间失败'})
            
    except Exception as e:
        print(f"创建房间失败: {e}")
        emit('error', {'message': f'创建房间失败: {str(e)}'})


@socketio.on('join_table')
@per_player(_session_player)
@locked_table(_data_table_id)
def handle_join_table(data):
    """加入牌桌"""
    try:
        session_id = request.sid
        table_id = data.get('table_id')
        
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        if not table_id:
            emit('error', {'message': '房间ID无效'})
            return
        
        # 检查房间是否存在，先从内存检查，再从数据库检查
        table = tables.get(table_id)
        if not table:
            # 如果内存中没有，尝试从数据库加载
            db_table = db.get_table(table_id)
            if not db_table:
                emit('error', {'message': '房间不存在', 'code': 'table_gone'})
                return
            
            # 重新创建内存中的Table对象
            table = table_from_db_row(db_table)
            tables[table_id] = table
            print(f"从数据库重新加载房间: {table.title}")
        
        player_id = player_sessions[session_id]['player_id']
        nickname = player_sessions[session_id]['nickname']
        
        # A fresh Player object for this table (as create_table does). Reusing one object across tables let a
        # second table overwrite status, bets and cards that the first table's unsettled hand still reads, and
        # carried chips over although the database seats the player with this table's initial_chips.
        player_data = db.get_user(player_id)
        if not player_data:
            emit('error', {'message': '玩家数据不存在'})
            return
        player = Player(player_id, nickname, table.initial_chips)
        players[player_id] = player
        
        # 检查玩家是否已在房间中（重连情况）
        db_players = db.get_table_players(table_id)
        existing_player = None
        
        for db_player in db_players:
            if db_player['player_id'] == player_id:
                existing_player = db_player
                break
        
        if existing_player:
            # 玩家重连
            session_tables[session_id] = table_id
            join_room(table_id)
            
            # 重新加载所有玩家到内存（包括机器人）
            for db_player in db_players:
                table_player = table.get_player(db_player['player_id'])
                if not table_player:
                    # 内存中没有，需要重新添加
                    if db_player.get('is_bot', False):
                        # 重新创建机器人
                        from poker_engine.bot import Bot, BotLevel
                        try:
                            # 优先使用数据库中的机器人等级（创建/添加时已正确记录 bot_level）
                            print(f"🔄 重新创建机器人: {db_player['nickname']}")
                            db_level = db_player.get('bot_level')
                            if db_level:
                                try:
                                    level = BotLevel[db_level.upper()]
                                    print(f"  - 使用数据库等级: {db_level}")
                                except KeyError:
                                    level = BotLevel.BEGINNER
                                    print(f"  - 数据库等级无效({db_level})，默认为初级机器人")
                            else:
                                # 旧数据兜底：从nickname推断机器人等级
                                print(f"  - 数据库无等级记录，从昵称推断")
                                if '新手' in db_player['nickname'] or '菜鸟' in db_player['nickname'] or '学徒' in db_player['nickname'] or '小白' in db_player['nickname'] or '萌新' in db_player['nickname']:
                                    level = BotLevel.BEGINNER
                                    print(f"  - 检测为初级机器人")
                                elif '老司机' in db_player['nickname'] or '高手' in db_player['nickname'] or '大神' in db_player['nickname'] or '专家' in db_player['nickname'] or '老手' in db_player['nickname']:
                                    level = BotLevel.INTERMEDIATE
                                    print(f"  - 检测为中级机器人")
                                elif '大师' in db_player['nickname'] or '传奇' in db_player['nickname'] or '王者' in db_player['nickname'] or '至尊' in db_player['nickname'] or '无敌' in db_player['nickname']:
                                    level = BotLevel.ADVANCED
                                    print(f"  - 检测为高级机器人")
                                elif '德州之神' in db_player['nickname'] or '扑克天神' in db_player['nickname'] or '全知全能' in db_player['nickname'] or '透视眼' in db_player['nickname'] or '作弊之王' in db_player['nickname']:
                                    level = BotLevel.GOD
                                    print(f"  - 检测为德州扑克之神机器人")
                                else:
                                    level = BotLevel.BEGINNER
                                    print(f"  - 未匹配，默认为初级机器人")
                            
                            bot = Bot(db_player['player_id'], db_player['nickname'], db_player['chips'], level)
                            bot.current_bet = db_player['current_bet']
                            bot.status = PlayerStatus[db_player['status'].upper()]
                            table.add_player_at_position(bot, db_player['position'])
                            print(f"  - ✅ 机器人创建成功，等级: {bot.bot_level}, 类型: {type(bot.bot_level)}")
                        except Exception as e:
                            print(f"  - ❌ 重新创建机器人失败: {e}")
                            import traceback
                            traceback.print_exc()
                    else:
                        # 重新创建人类玩家
                        if db_player['player_id'] == player_id:
                            player.chips = db_player['chips']
                            player.current_bet = db_player['current_bet']
                            player.status = PlayerStatus[db_player['status'].upper()]
                            table.add_player_at_position(player, db_player['position'])
            
            # Before the state is built: it used to be built first, so the one coming back got a table on which they were still
            # gone, and nobody else was told that they are back.
            # 恢复断线玩家的状态（页面跳转/刷新后的重连）
            back_online(table, player_id)
            table_player = table.get_player(player_id)
            if table_player and table_player.status == PlayerStatus.DISCONNECTED:
                if table_player.chips > 0:
                    table_player.status = (PlayerStatus.WAITING if table.game_stage == GameStage.WAITING
                                           or (table.hand_in_progress() and table_player not in table.hand_players)
                                           else PlayerStatus.PLAYING)
                    print(f"玩家 {nickname} 重连，状态恢复为 {table_player.status.value}")
                else:
                    table_player.status = PlayerStatus.BROKE
                    print(f"玩家 {nickname} 重连，无筹码恢复为观察者")
            
            emit('player_back', {'player_id': player_id}, room=table_id, include_self=False)
            emit('table_updated', table.get_table_state(), room=table_id, include_self=False)

            table_state = table.get_table_state(player_id)
            # 标记是否处于下一轮投票阶段（一局结束后刷新页面也能恢复投票按钮）
            table_state['next_round_voting'] = (table.game_stage == GameStage.FINISHED)
            if table_state['next_round_voting']:
                votes = next_round_votes.get(table_id, {})
                table_state['next_round_votes'] = len(votes)
                table_state['next_round_required'] = len(vote_voters(table))
                table_state['next_round_i_voted'] = player_id in votes

            emit('table_joined', {
                'success': True,
                'table_id': table_id,
                'table': table_state,
                'reconnected': True
            })
            
            # 如果游戏正在进行且玩家有手牌，发送手牌
            table_player = table.get_player(player_id)
            if table_player and table.game_stage != GameStage.WAITING and len(table_player.hole_cards) == table.variant.hole_cards:
                emit('your_cards', private_cards_payload(table_player))
                print(f"玩家 {player.nickname} 重连，发送手牌: {[f'{card.rank.symbol}{card.suit.value}' for card in table_player.hole_cards]}")
            
            print(f"玩家 {player.nickname} 重连到房间 {table.title}")
            return
        
        # 新玩家加入 - 处理选座位参数
        busy = other_table_blocker(player_id, table_id)
        if busy:
            emit('error', {'message': busy})
            return
        if table.tournament is not None and table.tournament.started:
            emit('error', {'message': '锦标赛已开始，不能再加入'})
            return
        position = data.get('position')  # 从前端获取选择的座位
        # validate before anything is written: an out-of-range seat used to leave a ghost row in the database
        # (the room then looked full, and a tournament could not be restored after a restart)
        if position is not None and (isinstance(position, bool) or not isinstance(position, int)
                                     or not 0 <= position < table.max_players):
            emit('error', {'message': '无效的座位'})
            return
        if len(table.players) >= table.max_players:
            emit('error', {'message': '房间已满'})
            return
        if position is not None and table.seats.get(position) is not None:
            emit('error', {'message': '该座位已有人'})
            return
        if db.join_table(table_id, player_id, position):
            # 内存中也要加入指定位置
            if position is not None and table.add_player_at_position(player, position):
                session_tables[session_id] = table_id
                join_room(table_id)
            elif position is None and table.add_player(player):  # 兼容没有指定位置的情况
                session_tables[session_id] = table_id
                join_room(table_id)
            else:
                db.remove_seat(table_id, player_id)   # undo only the row written above
                emit('error', {'message': f'座位{position + 1}已被占用或添加失败' if position is not None
                               else '添加失败'})
                return
            with table_lock(table_id).released():   # never two table locks at once (table_locks rule 1)
                leave_other_table(player_id, table_id)   # seated here now: give up the abandoned seat elsewhere
            
            emit('table_joined', {
                'success': True,
                'table_id': table_id,
                'table': table.get_table_state(player_id),
                'reconnected': False
            })
            
            # 向房间内其他玩家广播新玩家加入
            emit('player_joined', {
                'player': {
                    'id': player.id,
                    'nickname': player.nickname,
                    'chips': player.chips,
                    'position': table.get_player_position(player_id)
                },
                'table': table.get_table_state()
            }, room=table_id, include_self=False)
            
            print(f"玩家 {player.nickname} 加入房间 {table.title}")
        else:
            emit('error', {'message': '无法加入房间'})
            
    except Exception as e:
        print(f"加入房间失败: {e}")
        emit('error', {'message': f'加入房间失败: {str(e)}'})


@socketio.on('get_table_state')
@locked_table(_data_table_id)
def handle_get_table_state(data):
    """手动获取牌桌状态 - 用于处理连接问题时的备用方案"""
    try:
        session_id = request.sid
        table_id = data.get('table_id')
        
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        if not table_id:
            emit('error', {'message': '房间ID无效'})
            return
        
        # 检查房间是否存在
        table = tables.get(table_id)
        if not table:
            emit('error', {'message': '房间不存在'})
            return
        
        player_id = player_sessions[session_id]['player_id']
        
        # 确保玩家在正确的Socket.IO房间中
        join_room(table_id)
        session_tables[session_id] = table_id
        
        # 发送牌桌状态
        table_state = table.get_table_state(player_id)
        print(f"🔄 手动发送牌桌状态给 {session_id}，玩家数: {len(table_state.get('players', []))}")
        for p in table_state.get('players', []):
            print(f"  - {p.get('nickname')} (is_bot: {p.get('is_bot')})")
        
        emit('table_joined', {
            'success': True,
            'table_id': table_id,
            'table': table_state,
            'reconnected': True  # 标记为重连，避免重复通知
        })
        
        # 如果玩家有手牌，也发送手牌信息
        table_player = table.get_player(player_id)
        if table_player and table.game_stage != GameStage.WAITING and len(table_player.hole_cards) == table.variant.hole_cards:
            emit('your_cards', private_cards_payload(table_player))
        
    except Exception as e:
        print(f"❌ 获取牌桌状态异常: {e}")
        traceback.print_exc()
        emit('error', {'message': '服务器错误'})


@socketio.on('add_bot')
@locked_table(_seat_table_id)
def handle_add_bot(data):
    """添加机器人到牌桌"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        # 查找玩家所在的房间
        table_id = None
        for tid, table in tables.items():
            for player in table.players:
                if player.id == player_sessions[session_id]['player_id']:
                    table_id = tid
                    break
            if table_id:
                break
        
        if not table_id or table_id not in tables:
            emit('error', {'message': '您不在任何房间中'})
            return
        
        table = tables[table_id]
        
        # 检查房间是否已满
        if len(table.players) >= table.max_players:
            emit('error', {'message': '房间已满'})
            return
        if table.tournament is not None and table.tournament.started:
            emit('error', {'message': '锦标赛已开始，不能再加入'})
            return

        # 获取机器人等级
        from poker_engine.bot import Bot, BotLevel
        import uuid
        
        level_str = data.get('level', 'beginner')
        try:
            level_enum = BotLevel[level_str.upper()]
        except KeyError:
            level_enum = BotLevel.BEGINNER
        
        # 生成机器人名称
        bot_names = {
            'beginner': ['新手', '菜鸟', '学徒', '小白', '萌新'],
            'intermediate': ['老司机', '高手', '大神', '专家', '老手'],
            'advanced': ['大师', '传奇', '王者', '至尊', '无敌'],
            'god': ['德州之神', '扑克天神', '全知全能', '透视眼', '作弊之王']
        }
        
        available_names = bot_names.get(level_str, ['机器人'])
        existing_bots = [p for p in table.players if p.is_bot]
        bot_name = f"{available_names[len(existing_bots) % len(available_names)]}{len(existing_bots) + 1}"
        
        # 创建机器人
        bot_id = str(uuid.uuid4())
        bot = Bot(bot_id, bot_name, table.initial_chips, level_enum)
        
        # 添加到房间
        if table.add_player(bot):
            # 同时添加到数据库，正确设置机器人标识
            if db.join_table(table_id, bot_id):
                # 手动更新机器人的is_bot和bot_level字段
                db.mark_seat_bot(table_id, bot_id, level_enum.value)
                print(f"✅ 手动添加机器人 {bot_name} 数据库标识已更新: is_bot=1, bot_level={level_enum.value}")
            
            # 发送机器人添加成功消息
            socketio.emit('bot_added', {
                'success': True,
                'bot': bot.to_dict(),
                'message': f'机器人 {bot_name} ({level_str}) 已加入房间'
            }, room=table_id)
            
            # 广播更新后的桌面状态给所有玩家
            socketio.emit('table_updated', table.get_table_state(), room=table_id)
            
            print(f"机器人 {bot_name} ({level_str}) 加入房间 {table.title}")
        else:
            emit('error', {'message': '添加机器人失败'})
            
    except Exception as e:
        print(f"添加机器人失败: {e}")
        emit('error', {'message': f'添加机器人失败: {str(e)}'})



@socketio.on('start_hand')
@locked_table(_seat_table_id)
def handle_start_hand():
    """开始手牌"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        # 查找玩家所在的房间
        table_id = None
        player_id = player_sessions[session_id]['player_id']
        
        for tid, table in tables.items():
            for player in table.players:
                if player.id == player_id:
                    table_id = tid
                    break
            if table_id:
                break
        
        if not table_id or table_id not in tables:
            emit('error', {'message': '您不在任何房间中'})
            return
        
        table = tables[table_id]
        
        # 检查玩家数量（筹码为 0 的玩家只能观战）
        if len([p for p in table.players if p.chips > 0]) < 2:
            emit('error', {'message': '至少需要2名有筹码的玩家才能开始游戏'})
            return
        
        # 检查游戏状态
        if table.game_stage != GameStage.WAITING:
            emit('error', {'message': '游戏已在进行中'})
            return
        
        # 开始新手牌
        mark_offline_humans(table)
        if table.start_new_hand():
            # 广播手牌开始事件
            socketio.emit('hand_started', {
                'table': table.get_table_state(),
                'message': '新手牌开始！'
            }, room=table_id)
            
            # 发送玩家手牌给各自的玩家
            for player in table.players:
                if not player.is_bot and player.hole_cards:
                    player_session = None
                    for sid, session in player_sessions.items():
                        if session['player_id'] == player.id:
                            player_session = sid
                            break
                    
                    if player_session:
                        print(f"📤 发送手牌给玩家 {player.nickname}: {[f'{card.rank.symbol}{card.suit.value}' for card in player.hole_cards]}")
                        socketio.emit('your_cards', private_cards_payload(player), room=player_session)
            
            print(f"房间 {table.title} 开始新手牌")
            
            # 后台显示所有玩家的手牌
            print("=" * 50)
            print(f"🃏 新一轮玩家手牌信息 (手牌#{table.hand_number})：")
            for i, player in enumerate(table.players):
                if player.status == PlayerStatus.PLAYING and len(player.hole_cards) == table.variant.hole_cards:
                    cards_str = " ".join(f"{c.rank.symbol}{c.suit.value}" for c in player.hole_cards)
                    player_type = "🤖" if player.is_bot else "👤"
                    print(f"  {player_type} {player.nickname}: {cards_str} (筹码: ${player.chips}, 状态: {player.status.value})")
            print(f"🎯 游戏阶段: {table.game_stage.value}")
            print(f"💰 当前底池: ${table.pot}")
            print(f"💵 当前投注: ${table.current_bet}")
            print("=" * 50)
            
            # 开始机器人处理和行动通知
            socketio.start_background_task(process_bot_actions_delayed, table_id)
        else:
            emit('error', {'message': '开始游戏失败'})
            
    except Exception as e:
        print(f"开始手牌失败: {e}")
        emit('error', {'message': f'开始游戏失败: {str(e)}'})


def _your_turn_payload(table, player):
    return {
        'current_bet': table.current_bet,
        'min_bet': table.big_blind,
        'pot': table.pot,
        'your_bet': player.current_bet,
        'your_chips': player.chips,
        # 底池限注（PLO）：本次最多下注/加注到的总额，前端用作滑块与输入框上限
        **({'max_raise_to': table.pot_limit_bounds_for(player)['max_to']} if table.is_pot_limit else {}),
        # client state contract: what this player may do now, with amount bounds
        'legal_actions': table.legal_actions(player),
    }


@socketio.on('player_action')
@locked_table(_session_table_id)
def handle_player_action(data):
    """处理玩家动作"""
    try:
        session_id = request.sid
        
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        if session_id not in session_tables:
            emit('error', {'message': '请先加入房间'})
            return
        
        player_id = player_sessions[session_id]['player_id']
        table_id = session_tables[session_id]
        table = tables.get(table_id)
        
        if not table:
            emit('error', {'message': '房间不存在'})
            return
        
        action_str = data.get('action')
        amount = data.get('amount', 0)
        
        if not action_str:
            emit('error', {'message': '无效的动作'})
            return
        
        # 转换字符串动作为枚举
        from poker_engine.player import PlayerAction
        action_map = {
            'fold': PlayerAction.FOLD,
            'check': PlayerAction.CHECK,
            'call': PlayerAction.CALL,
            'bet': PlayerAction.BET,
            'raise': PlayerAction.RAISE,
            'all_in': PlayerAction.ALL_IN
        }
        
        action = action_map.get(action_str.lower())
        if not action:
            emit('error', {'message': f'无效的动作: {action_str}'})
            return
        
        # 执行玩家动作
        result = table.process_player_action(player_id, action, amount)
        
        # 记录玩家动作到日志数据库
        if table_id in current_hands and result.get('success'):
            hand_id = current_hands[table_id]
            player = table.get_player(player_id)
            if player:
                log_player_action(
                    hand_id, player_id, player.nickname, action_str, 
                    amount, table.game_stage.value, 
                    player.chips + result.get('amount', 0),  # chips_before
                    player.chips  # chips_after
                )
        
        # 调试：打印result的完整内容
        print(f"🔍 玩家动作处理结果: {result}")
        
        if result.get('success'):
            # 发送动作处理结果
            emit('action_processed', {
                'table': table.get_table_state(),
                'action': result.get('action'),
                'player_id': player_id,
                'amount': result.get('amount', 0),
                'description': result.get('description', '')
            }, room=table_id)
            
            # 检查手牌是否结束
            hand_ended = False
            winners = []
            
            if result.get('hand_complete'):
                print(f"🏆 玩家动作直接导致手牌结束")
                hand_ended = True
                showdown_info = result.get('showdown_info', {})
                winner = result.get('winner')
            else:
                # 手牌未结束，处理机器人动作
                try:
                    print(f"👤 {result.get('description', '')} 完成，开始处理机器人动作...")
                    bot_result = process_bot_actions(table_id)  # 使用修改后的函数
                    print(f"🔍 机器人处理结果: {bot_result}")
                    
                    # 注意：process_bot_actions 已经会发送状态更新、行动通知，
                    # 并在手牌结束时调用 handle_hand_end，这里不能再调用一次（否则结算消息重复）
                except Exception as bot_error:
                    print(f"处理机器人动作时出错: {bot_error}")
                    # 即使机器人处理出错，也要发送状态更新
                    emit('table_updated', table.get_table_state(), room=table_id)
            
            # 统一处理手牌结束后的状态记录
            if hand_ended:
                print(f"🏆 手牌结束，调用handle_hand_end函数")
                handle_hand_end(table_id, winner, showdown_info)
        else:
            # The page hides its buttons as soon as an action is sent. A refused one (a raise below the minimum, say) used to get
            # no answer, so the buttons never came back and the table waited forever. Give the turn back, then say why.
            # Not this player's turn (a double click whose first half counted): nothing to give back, stay silent as before.
            current = table.get_current_player()
            if current and current.id == player_id:
                emit('your_turn', _your_turn_payload(table, current))
                emit('error', {'message': result.get('message') or '无效的动作', 'code': 'action_refused'})
            
    except Exception as e:
        print(f"处理玩家动作失败: {e}")
        emit('error', {'message': f'动作执行失败: {str(e)}'})


@socketio.on('leave_table')
@locked_table(_session_table_id)
def handle_leave_table():
    """离开牌桌"""
    try:
        session_id = request.sid
        
        if session_id not in player_sessions:
            return
        
        if session_id not in session_tables:
            return
        
        player_id = player_sessions[session_id]['player_id']
        table_id = session_tables[session_id]
        table = tables.get(table_id)
        
        if table:
            # 从牌桌移除玩家
            table.remove_player(player_id)
            
            # 从数据库移除玩家
            db.leave_table(table_id, player_id)
            
            # 向房间内其他玩家广播玩家离开
            emit('player_left', {
                'player_id': player_id,
                'table': table.get_table_state()
            }, room=table_id, include_self=False)
            
            print(f"玩家 {player_id} 离开房间 {table.title}")
            
            # 立即检查是否需要清理房间
            if not check_and_cleanup_table(table_id):
                # 锦标赛只剩一名有筹码的玩家时结束；牌局进行中则推进流程（只剩一人时结算这手牌）
                try:
                    after_player_departure(table_id)
                except Exception as e:
                    print(f"❌ 离开后处理失败: {e}")
                    traceback.print_exc()
        
        # 清理会话
        if session_id in session_tables:
            del session_tables[session_id]
        
        leave_room(table_id)
        
        # 广播大厅更新
        socketio.emit('lobby_update')
        
        # 获取统计信息并广播
        online_players = len(player_sessions)
        active_tables = len(tables)
        socketio.emit('stats_update', {
            'online_players': online_players,
            'active_tables': active_tables
        })
        
    except Exception as e:
        print(f"离开房间失败: {e}")


@socketio.on('dissolve_table')
@locked_table(_data_table_id)
def handle_dissolve_table(data):
    """解散房间（仅创建者）"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        
        table_id = data.get('table_id')
        if not table_id or table_id not in tables:
            emit('error', {'message': '房间不存在'})
            return
        
        player_id = player_sessions[session_id]['player_id']
        table = tables[table_id]
        
        # 校验创建者身份（以数据库记录为准）
        db_table = db.get_table(table_id)
        if not db_table or db_table.get('created_by') != player_id:
            emit('error', {'message': '只有房间创建者才能解散房间'})
            return
        
        title = table.title
        print(f"💥 创建者解散房间: {title} ({table_id})")
        
        # 通知房间内所有玩家（含创建者自己）
        socketio.emit('table_dissolved', {
            'table_id': table_id,
            'title': title,
            'message': f'房间 "{title}" 已被创建者解散'
        }, room=table_id)
        
        # 清理房间内所有玩家的会话绑定
        for sid, tid in list(session_tables.items()):
            if tid == table_id:
                del session_tables[sid]
        
        # 关闭数据库记录（标记 is_active=0 并清理玩家记录）
        db.close_specific_table(table_id)
        
        # 从内存中删除房间
        del tables[table_id]
        pending_departures.pop(table_id, None)
        
        # 清理相关记录
        if table_id in next_round_votes:
            del next_round_votes[table_id]
        if table_id in table_sessions:
            del table_sessions[table_id]
        if table_id in current_hands:
            del current_hands[table_id]
        
        # 广播大厅更新
        socketio.emit('lobby_update')
        socketio.emit('stats_update', {
            'online_players': len(player_sessions),
            'active_tables': len(tables)
        })
        
        # 给创建者单独确认（如果创建者不在房间连接中）
        emit('table_dissolved', {
            'table_id': table_id,
            'title': title,
            'message': '房间已解散'
        })
        
    except Exception as e:
        print(f"解散房间失败: {e}")
        import traceback
        traceback.print_exc()
        emit('error', {'message': '解散房间失败'})


@locked_table(_first_arg)
def check_and_cleanup_table(table_id):
    """立即检查并清理单个房间"""
    try:
        if table_id not in tables:
            return
        
        table = tables[table_id]
        human_players = [p for p in table.players if not p.is_bot]
        
        # 如果房间没有人类玩家，立即关闭
        if len(human_players) == 0:
            print(f"房间 {table.title} 没有人类玩家，立即关闭")
            
            # 从数据库关闭房间
            db.close_specific_table(table_id)
            
            # 从内存中删除房间
            if table_id in tables:
                del tables[table_id]
                pending_departures.pop(table_id, None)
                print(f"从内存中清理房间: {table_id}")
            
            # 清理投票记录
            if table_id in next_round_votes:
                del next_round_votes[table_id]
                print(f"清理房间 {table_id} 的投票记录")
            
            return True
        
        return False
        
    except Exception as e:
        print(f"检查清理房间 {table_id} 时出错: {e}")
        return False

def cleanup_empty_tables():
    """定期清理空房间、机器人房间和长时间无活动的房间"""
    try:
        print("🧹 开始定期维护...")
        
        # 1. 使用数据库清理功能
        closed_count = db.close_empty_tables()
        
        # 2. 清理内存中的房间
        tables_to_remove = []
        for table_id, table in list(tables.items()):
            with table_lock(table_id):
                should_remove = False
            
                # 检查是否为空房间
                if len(table.players) == 0:
                    should_remove = True
                    print(f"   发现空房间: {table.title}")
            
                # 检查是否只有机器人
                human_players = [p for p in table.players if not p.is_bot]
                if len(human_players) == 0 and len(table.players) > 0:
                    should_remove = True
                    print(f"   发现纯机器人房间: {table.title}")
            
                # 检查是否有破产玩家卡住的情况
                # Not mid-hand (an all-in player has 0 chips behind but is still in the pot), and not in a tournament
                # (busted players stay seated as observers; the standings need them).
                if table.hand_in_progress() or table.tournament is not None:
                    broke_players = []
                else:
                    broke_players = [p for p in table.players if p.chips <= 0]
                if len(broke_players) > 0:
                    print(f"   发现破产玩家 {len(broke_players)} 个在房间 {table.title}")
                    # 移除破产玩家
                    for player in broke_players:
                        if player in table.players:
                            table.players.remove(player)
                            print(f"     移除破产玩家: {player.nickname}")
            
                if should_remove:
                    tables_to_remove.append(table_id)
        
        # 移除内存中的房间
        for table_id in tables_to_remove:
            with table_lock(table_id):
                # re-check under the lock that deletes: a human may have sat down since the first pass
                if table_id in tables and not [p for p in tables[table_id].players if not p.is_bot]:
                    table_title = tables[table_id].title
                    del tables[table_id]
                    pending_departures.pop(table_id, None)
                    print(f"   从内存中清理房间: {table_title}")
                
                    # 清理相关的会话数据
                    if table_id in next_round_votes:
                        del next_round_votes[table_id]
                    if table_id in table_sessions:
                        del table_sessions[table_id]
                    if table_id in current_hands:
                        del current_hands[table_id]
        
        # 3. 清理断开连接的玩家会话
        disconnected_sessions = []
        for session_id, session_info in player_sessions.items():
            # 检查会话是否还有效（这里可以添加更多检查）
            player_id = session_info.get('player_id')
            if not player_id:
                disconnected_sessions.append(session_id)
        
        for session_id in disconnected_sessions:
            if session_id in player_sessions:
                player_info = player_sessions[session_id]
                del player_sessions[session_id]
                print(f"   清理断开的会话: {player_info.get('nickname', 'Unknown')}")
        
        # 4. 优化数据库（每10次清理执行一次）
        import random
        if random.randint(1, 10) == 1:
            try:
                db.optimize()
                print("   📊 数据库优化完成")
            except Exception as e:
                print(f"   ❌ 数据库优化失败: {e}")
        
        total_cleaned = closed_count + len(tables_to_remove) + len(disconnected_sessions)
        if total_cleaned > 0:
            print(f"✅ 定期维护完成: 清理了 {total_cleaned} 项 (房间: {closed_count + len(tables_to_remove)}, 会话: {len(disconnected_sessions)})")
        else:
            print("✅ 定期维护完成: 无需清理")
            
        # 5. 显示当前状态
        print(f"📊 当前状态: {len(tables)} 个活跃房间, {len(player_sessions)} 个玩家会话")
        
    except Exception as e:
        print(f"❌ 清理房间时出错: {e}")
        import traceback
        traceback.print_exc()


@socketio.on('vote_next_round')
@locked_table(_data_table_id)
def handle_vote_next_round(data):
    """处理下一轮投票"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '未找到玩家会话'})
            return
        
        table_id = data.get('table_id')
        print(f"🗳️ 投票请求: table_id={table_id}, 当前房间数={len(tables)}")
        print(f"🗳️ 当前房间列表: {list(tables.keys())}")
        
        # 检查房间是否存在
        if not table_id:
            print(f"❌ 无效的房间ID")
            emit('error', {'message': '无效的房间ID'})
            return
            
        if table_id not in tables:
            print(f"❌ 房间 {table_id} 不存在")
            # 尝试从数据库恢复房间信息或提示用户
            emit('error', {'message': '房间不存在，请重新创建房间'})
            return
        
        table = tables[table_id]
        player_id = player_sessions[session_id]['player_id']
        
        # 检查玩家是否在房间中
        player = None
        for p in table.players:
            if p.id == player_id:
                player = p
                break
        
        if not player:
            emit('error', {'message': '玩家不在房间中'})
            return

        if table.hand_in_progress():
            emit('error', {'message': '本手牌尚未结束，无法投票开始下一轮'})
            return

        # 初始化投票记录
        if table_id not in next_round_votes:
            next_round_votes[table_id] = {}
        
        # 记录投票
        next_round_votes[table_id][player_id] = True
        print(f"玩家 {player.nickname} 投票开始下一轮")
        
        # 机器人自动投票、检查是否所有投票人都投了（blind-off 锦标赛中离线玩家不计）、广播、开始下一轮
        check_votes(table_id)
                        
    except Exception as e:
        print(f"下一轮投票错误: {e}")
        emit('error', {'message': '投票失败'})

@locked_table(_first_arg)
def start_next_round(table_id):
    """开始下一轮游戏"""
    try:
        if table_id not in tables:
            return
        
        table = tables[table_id]
        
        # 清理投票记录
        if table_id in next_round_votes:
            del next_round_votes[table_id]
        
        # 玩家状态由 start_new_hand 统一重置（有筹码的发牌，输光的转为观战，断线的保持断线）
        # 开始新手牌
        mark_offline_humans(table)
        success = table.start_new_hand()
        print(f"🎮 table.start_new_hand() 返回: {success}")
        
        if not success:
            print(f"❌ 新手牌开始失败")
            return
        
        print(f"🎮 房间 {table.title} 开始下一轮")
        
        # 广播新手牌开始
        game_state = table.get_table_state()
        print(f"🎮 广播new_hand_started事件到房间 {table_id}")
        socketio.emit('new_hand_started', game_state, room=table_id)
        
        # 广播玩家手牌给各自的玩家
        for player in table.players:
            if not player.is_bot and player.hole_cards:
                player_session = None
                for sid, session in player_sessions.items():
                    if session['player_id'] == player.id:
                        player_session = sid
                        break
                
                if player_session:
                    print(f"📤 发送手牌给玩家 {player.nickname}: {[f'{card.rank.symbol}{card.suit.value}' for card in player.hole_cards]}")
                    socketio.emit('your_cards', private_cards_payload(player), room=player_session)
        
        # 开始机器人处理
        socketio.start_background_task(process_bot_actions_delayed, table_id)
        
    except Exception as e:
        print(f"开始下一轮错误: {e}")

def process_bot_actions_delayed(table_id, delay=1):
    """延迟处理机器人动作"""
    import time
    time.sleep(delay)
    if table_id in tables:
        print(f"🤖 开始处理机器人动作 (table_id: {table_id})")
        process_bot_actions(table_id)

def build_game_over_data(table) -> Dict:
    """整局结束时的排名信息"""
    if table.tournament is not None and table.tournament.finished:
        # 锦标赛：按淘汰顺序排名（第 1 名 = 最后有筹码的人）
        chips = {p.id: p.chips for p in table.players}
        rows = table.tournament.standings()
        champion = rows[0]['nickname'] if rows else None
        return {
            'message': f'锦标赛结束，{champion} 夺冠' if champion else '锦标赛结束',
            'champion': champion,
            'standings': [{'nickname': r['nickname'], 'chips': chips.get(r['id'], 0), 'is_bot': r['is_bot'],
                           'place': r['place'], 'payout_pct': r['payout_pct']} for r in rows],
            'initial_chips': table.initial_chips,
            'tournament': True
        }
    standings = sorted(table.players, key=lambda p: p.chips, reverse=True)
    champion = standings[0] if standings and standings[0].chips > 0 else None
    return {
        'message': f'游戏结束，{champion.nickname} 赢得了全部筹码' if champion else '游戏结束',
        'champion': champion.nickname if champion else None,
        'standings': [{'nickname': p.nickname, 'chips': p.chips, 'is_bot': p.is_bot} for p in standings],
        'initial_chips': table.initial_chips
    }


@socketio.on('restart_game')
@locked_table(lambda data=None, *a, **k: _data_table_id(data) or _known_table_id(session_tables.get(request.sid)))
def handle_restart_game(data):
    """整局结束后重新开始：所有玩家筹码重置为初始值，并立即开始新的一手牌"""
    try:
        session_id = request.sid
        if session_id not in player_sessions:
            emit('error', {'message': '请先登录'})
            return
        table_id = (data or {}).get('table_id') or session_tables.get(session_id)
        table = tables.get(table_id)
        if not table:
            emit('error', {'message': '房间不存在'})
            return
        player_id = player_sessions[session_id]['player_id']
        if not table.get_player(player_id):
            emit('error', {'message': '您不在该房间中'})
            return
        # mid-hand an all-in player has 0 chips behind, so the chip count alone is not "game over"
        if table.hand_in_progress() or len([p for p in table.players if p.chips > 0]) >= 2:
            emit('error', {'message': '游戏尚未结束，无法重新开始'})
            return
        
        for player in table.players:
            player.chips = table.initial_chips
            if player.status != PlayerStatus.DISCONNECTED:
                player.status = PlayerStatus.WAITING
            if not player.is_bot:
                update_player_chips(player.id, player.chips)
        table.game_stage = GameStage.WAITING
        if table.tournament is not None:
            # 新一场锦标赛：清空淘汰记录，盲注回到第一级
            table.tournament.reset()
            table.small_blind, table.big_blind = table.tournament.schedule[0]
            table.min_raise = table.big_blind
        checkpoint_table(table)
        if table_id in next_round_votes:
            del next_round_votes[table_id]

        print(f"🔄 房间 {table.title} 重新开始，所有玩家筹码重置为 ${table.initial_chips}")
        socketio.emit('game_restarted', {
            'message': f'重新开始！所有玩家筹码重置为 ${table.initial_chips}',
            'initial_chips': table.initial_chips,
            'table': table.get_table_state()
        }, room=table_id)
        start_next_round(table_id)
    except Exception as e:
        print(f"重新开始失败: {e}")
        emit('error', {'message': f'重新开始失败: {str(e)}'})


@locked_table(_first_arg)
def handle_hand_end(table_id, winner, showdown_info):
    """处理手牌结束"""
    try:
        if table_id not in tables:
            print(f"❌ handle_hand_end: 房间 {table_id} 不存在")
            return
        
        table = tables[table_id]
        
        # 调试：打印传入的信息
        print(f"🏆 handle_hand_end 收到获胜者: {winner}")
        print(f"🏆 摊牌信息: {showdown_info}")
        
        # 确保 winner 是玩家对象，而不是字典
        winner_player = None
        if winner:
            if hasattr(winner, 'nickname'):
                # winner 是玩家对象
                winner_player = winner
                print(f"🎯 获胜者是Player对象: {winner_player.nickname}")
            elif isinstance(winner, dict):
                # winner 是字典，需要转换为玩家对象
                winner_id = winner.get('id')
                if winner_id:
                    winner_player = table.get_player(winner_id)
                if not winner_player:
                    # 如果找不到，根据昵称查找
                    winner_nickname = winner.get('nickname')
                    for player in table.players:
                        if player.nickname == winner_nickname:
                            winner_player = player
                            break
                print(f"🎯 获胜者是字典，转换为Player对象: {winner_player.nickname if winner_player else '未找到'}")
        else:
            print("🎯 没有获胜者信息")
        
        # 如果还没有找到获胜者，强制创建一个（结算出错、全部退回时没有获胜者）
        if not winner_player and not showdown_info.get('settlement_error'):
            print("⚠️ 没有获胜者信息，创建默认获胜者")
            if table.players:
                # 找筹码最多的玩家
                winner_player = max(table.players, key=lambda p: p.chips)
                print(f"🏆 创建默认获胜者: {winner_player.nickname}")
        
        # 记录手牌结束到数据库
        if table_id in current_hands:
            hand_id = current_hands[table_id]
            winner_id = winner_player.id if winner_player else None
            winner_nickname = winner_player.nickname if winner_player else None
            winning_amount = (showdown_info['winners'][0]['amount'] if showdown_info.get('winners')
                              else 0 if showdown_info.get('settlement_error')
                              else showdown_info.get('pot', table.pot))
            community_cards = [card.to_dict() for card in table.community_cards]
            
            log_hand_ended(hand_id, winner_id, winner_nickname, 
                          winning_amount, table.pot, community_cards, showdown_info)
        
        # 保存玩家筹码到数据库
        for player in table.players:
            if not player.is_bot:
                update_player_chips(player.id, player.chips)
        # 检查点：各座位筹码 + 锦标赛进度（服务器重启后从这里恢复）
        checkpoint_table(table)
        
        # 处理获胜者信息
        winner_list = []
        winner_message = "手牌结束"
        showdown_players = []
        
        if showdown_info.get('settlement_error'):
            winner_message = f"本手牌结算出错，所有下注（${showdown_info.get('refunded', 0)}）已退回"
        elif showdown_info.get('winners'):
            # 引擎按边池/平分结算后的真实赢得金额（可能有多名赢家）
            winner_list = [{'nickname': w['nickname'], 'chips': w['chips'], 'amount': w['amount']}
                           for w in showdown_info['winners']]
            names = '、'.join(w['nickname'] for w in winner_list)
            if showdown_info.get('win_reason') == 'others_folded':
                winner_message = f"手牌结束，{names} 获胜（其他玩家弃牌）"
            else:
                winner_message = f"手牌结束，{names} 获胜"
        elif winner_player:
            winning_amount = showdown_info.get('pot', table.pot)
            winner_list = [{
                'nickname': winner_player.nickname,
                'chips': winner_player.chips,
                'amount': winning_amount
            }]
            winner_message = f"手牌结束，{winner_player.nickname} 获胜"
        
        # 如果有摊牌信息，添加详细信息
        if showdown_info.get('is_showdown') and showdown_info.get('showdown_players'):
            print(f"🃏 处理摊牌信息，参与玩家数: {len(showdown_info['showdown_players'])}")
            showdown_players = []
            for i, player_info in enumerate(showdown_info['showdown_players']):
                print(f"  摊牌玩家{i+1}: {player_info['nickname']} - {player_info['hand_description']}")
                showdown_players.append({
                    'nickname': player_info['nickname'],
                    'is_bot': player_info['is_bot'],
                    'hole_cards': player_info['hole_cards'],
                    'hole_cards_str': player_info['hole_cards_str'],
                    'hand_description': player_info['hand_description'],
                    'rank': player_info['rank'],
                    'result': player_info['result'],
                    'winnings': player_info['winnings'],
                    'returned': player_info.get('returned', 0)
                })
        else:
            print(f"🃏 没有摊牌信息或不是摊牌: is_showdown={showdown_info.get('is_showdown')}, players={len(showdown_info.get('showdown_players', []))}")
        
        # 广播手牌结束信息和更新后的游戏状态
        updated_game_state = table.get_table_state()
        hand_ended_data = {
            'winners': winner_list,
            'message': winner_message,
            'table_state': updated_game_state,  # 包含更新后的筹码信息
            'tournament_eliminated': [{'nickname': e['nickname'], 'is_bot': e['is_bot']}
                                      for e in showdown_info.get('tournament_eliminated', [])],
            'showdown_info': {
                'is_showdown': showdown_info.get('is_showdown', False),
                'community_cards': showdown_info.get('community_cards', []),
                'showdown_players': showdown_players,
                'pots': showdown_info.get('pots', [])
            }
        }
        
        # 调试：打印摊牌数据
        print(f"🎯 发送hand_ended事件:")
        print(f"  - is_showdown: {hand_ended_data['showdown_info']['is_showdown']}")
        print(f"  - showdown_players数量: {len(hand_ended_data['showdown_info']['showdown_players'])}")
        if hand_ended_data['showdown_info']['showdown_players']:
            for i, player in enumerate(hand_ended_data['showdown_info']['showdown_players']):
                print(f"    玩家{i+1}: {player['nickname']} - {player['hand_description']}")
        
        socketio.emit('hand_ended', hand_ended_data, room=table_id)
        
        # players whose reconnect grace expired while all-in leave now that the hand is settled
        if pending_departures.get(table_id):
            if depart_pending(table_id):
                return   # the departure finished the tournament; game_over has been sent
            if tables.get(table_id) is not table:
                return   # the room was closed

        # 检查是否还有足够玩家继续游戏
        active_players = [p for p in table.players if p.chips > 0]
        if len(active_players) < 2:
            # 只剩一名玩家有筹码：整局结束，前端显示排名并可选择重新开始
            if table_id in next_round_votes:
                del next_round_votes[table_id]
            socketio.emit('game_over', build_game_over_data(table), room=table_id)
            if table.tournament is not None:
                tournament_over(table)
            return
        
        # 提示开始下一轮投票
        voters = vote_voters(table)
        if voters:
            socketio.emit('show_next_round_vote', {
                'message': '准备开始下一轮？',
                'required_votes': len(voters)
            }, room=table_id)
        elif not any(not p.is_bot for p in table.players):
            # 如果只有机器人，自动开始下一轮
            socketio.start_background_task(start_next_round, table_id)
        else:
            # blind-off tournament with every human offline: wait for one to come back (a returning player
            # sees the vote) rather than play the tournament out with nobody there
            print(f"⏸️ 房间 {table.title}: 没有在线的真人，等待有人回来再发下一手")
        
    except Exception as e:
        print(f"处理手牌结束错误: {e}")
        if pending_departures.get(table_id):
            depart_pending(table_id)


@app.route('/api/table_players')
def api_table_players():
    """返回指定房间所有玩家及其座位信息，供前端选座"""
    table_id = request.args.get('table_id')
    if not table_id:
        return jsonify({'success': False, 'message': '缺少table_id'}), 400
    try:
        # no cards in a public seat list (anyone may ask; the column is not written today, it must not leak if it is)
        players = [{k: v for k, v in p.items() if k != 'hole_cards'} for p in db.get_table_players(table_id)]
        db_table = db.get_table(table_id)
        max_players = db_table['max_players'] if db_table else 6
        return jsonify({'success': True, 'players': players, 'max_players': max_players})
    except Exception as e:
        print(f"/api/table_players error: {e}")
        return jsonify({'success': False, 'message': '服务器错误'}), 500


@app.route('/api/game_history')
def api_game_history():
    """获取游戏历史记录"""
    table_id = request.args.get('table_id')
    limit = request.args.get('limit', 10, type=int)
    limit = max(1, min(limit or 10, 100))   # negative = unlimited in SQLite
    
    if not table_id:
        return jsonify({'success': False, 'message': '缺少table_id参数'}), 400
    
    try:
        from game_logger import game_logger
        
        with game_logger.get_connection() as conn:
            cursor = conn.cursor()
            
            # 获取游戏会话信息
            cursor.execute('''
                SELECT * FROM game_sessions 
                WHERE table_id = ?
                ORDER BY created_at DESC
                LIMIT 1
            ''', (table_id,))
            session = cursor.fetchone()
            
            # 获取手牌记录
            cursor.execute('''
                SELECT id, hand_number, started_at, ended_at, status, stage,
                       pot, winner_id, winner_nickname, winning_amount, community_cards
                FROM hands 
                WHERE table_id = ?
                ORDER BY hand_number DESC
                LIMIT ?
            ''', (table_id, limit))
            hands = cursor.fetchall()
            
            # 获取玩家动作记录
            cursor.execute('''
                SELECT pa.hand_id, pa.player_nickname, pa.action_type, 
                       pa.amount, pa.stage, pa.timestamp
                FROM player_actions pa
                JOIN hands h ON pa.hand_id = h.id
                WHERE h.table_id = ?
                ORDER BY pa.timestamp DESC
                LIMIT ?
            ''', (table_id, limit * 5))  # 获取更多动作记录
            actions = cursor.fetchall()
            
            # 格式化数据
            session_data = None
            if session:
                session_data = {
                    'id': session[0],
                    'table_id': session[1],
                    'table_title': session[2],
                    'created_at': session[3],
                    'ended_at': session[4],
                    'status': session[5],
                    'player_count': session[6],
                    'bot_count': session[7],
                    'total_hands': session[8]
                }
            
            hands_data = []
            for hand in hands:
                community_cards = json.loads(hand[10]) if hand[10] else []
                hands_data.append({
                    'id': hand[0],
                    'hand_number': hand[1],
                    'started_at': hand[2],
                    'ended_at': hand[3],
                    'status': hand[4],
                    'stage': hand[5],
                    'pot': hand[6],
                    'winner_id': hand[7],
                    'winner_nickname': hand[8],
                    'winning_amount': hand[9],
                    'community_cards': community_cards
                })
            
            actions_data = []
            for action in actions:
                actions_data.append({
                    'hand_id': action[0],
                    'player_nickname': action[1],
                    'action_type': action[2],
                    'amount': action[3],
                    'stage': action[4],
                    'timestamp': action[5]
                })
            
            return jsonify({
                'success': True,
                'session': session_data,
                'games': hands_data,  # 使用 'games' 键名与测试兼容
                'actions': actions_data,
                'total_records': len(hands_data)
            })
            
    except Exception as e:
        print(f"获取游戏历史失败: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({
            'success': False,
            'message': f'获取游戏历史失败: {str(e)}'
        }), 500


if __name__ == '__main__':
    import os
    # 只在主进程中执行初始化（避免debug模式重复加载）
    if os.environ.get('WERKZEUG_RUN_MAIN') != 'true':
        print("🃏 德州扑克游戏服务器启动中...")
        print("📊 数据库初始化完成")
        
        # 启动时清理空房间
        print("🧹 初始清理...")
        cleanup_empty_tables()
        
        # 启动定期维护任务
        import threading
        def periodic_maintenance():
            import time
            while True:
                time.sleep(180)  # 每3分钟维护一次（更频繁）
                try:
                    cleanup_empty_tables()
                except Exception as e:
                    print(f"❌ 定期维护出错: {e}")
                maybe_backup()   # daily copy of the SQLite files (POKER_BACKUP_INTERVAL_H, 0 = off); never raises
        
        # 启动维护线程
        maintenance_thread = threading.Thread(target=periodic_maintenance, daemon=True)
        maintenance_thread.start()
        
        print(f"🌐 本机访问: http://localhost:{POKER_PORT}")
        if POKER_HOST in ('0.0.0.0', '::'):
            lan_ips = get_lan_ips()
            for ip in lan_ips:
                print(f"📱 局域网访问: http://{ip}:{POKER_PORT}  （同一 Wi-Fi / 局域网下的手机、电脑）")
            if not lan_ips:
                print("📱 未检测到局域网 IP，其他设备可能无法连接")
            print(f"   （后面日志里的 0.0.0.0:{POKER_PORT} 表示监听所有网卡，不能直接在浏览器打开）")
        print("🎮 游戏已准备就绪！")
        from poker_engine import river_solver
        print("🤖 " + river_solver.status_line())
        print("⚙️ 自动维护已启动 (每3分钟清理空房间)")
    
    run_kwargs = {'allow_unsafe_werkzeug': True} if POKER_ALLOW_WERKZEUG and POKER_ASYNC_MODE == 'threading' else {}
    socketio.run(app, host=POKER_HOST, port=POKER_PORT, debug=POKER_DEBUG, **run_kwargs) 
