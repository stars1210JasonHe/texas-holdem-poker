"""
机器人AI
Bot AI for poker game
"""

import random
from typing import List, Tuple, Dict, Optional
from enum import Enum
from .player import Player, PlayerAction, PlayerStatus
from .card import Card, Suit, Rank
from .hand_evaluator import HandEvaluator, HandRank
from .equity import equity_vs_random, equity_vs_known, preflop_equity
from .variant import Variant
from . import bot_thresholds
from . import expert_tables
from . import river_solver
from . import freq_ranges
import itertools
import math
import os


class BotLevel(Enum):
    """机器人等级"""
    BEGINNER = "beginner"  # 初级
    INTERMEDIATE = "intermediate"  # 中级
    ADVANCED = "advanced"  # 高级
    GOD = "god"  # 德州扑克之神 (能看到所有手牌)
    EXPERT = "expert"  # 专家：德州扑克用均衡推弃表 (+ 可选翻牌前表)，其余同高级


class Bot(Player):
    """机器人玩家类"""
    
    def __init__(self, player_id: str, nickname: str, chips: int = 1000, level: BotLevel = BotLevel.BEGINNER):
        """
        初始化机器人
        
        Args:
            player_id: 机器人ID
            nickname: 机器人昵称
            chips: 初始筹码
            level: 机器人等级
        """
        super().__init__(player_id, nickname, chips, is_bot=True)
        self.bot_level = level
        self.opponent_patterns = {}  # 对手行为统计（由牌桌在每次行动后更新，高级机器人据此建模）
        self.session_stats = {'hands_played': 0}
        self.variant = Variant.NLHE  # 由牌桌在每次决策时传入（game_state['variant']）
        # EXPERT only: tables (None = expert_tables.default()), push/fold switch depth in bb (None = the
        # POKER_EXPERT_SWITCH_BB setting), decision counters, and this hand's own preflop raises
        self.expert_tables = None
        self.expert_switch_bb = None
        # live river solve (poker_engine/river_solver.py): 'on', 'off' or 'scrambled' (negative control: a wrong
        # board is fed to the solver); None = the POKER_EXPERT_RIVER setting (default on since 2026-12-17,
        # docs/bots_expert/RESULTS_RIVER_DEFAULT.md; without the POKER_PFSOLVE binary it plays ADVANCED's river)
        self.expert_river = None
        # the ranges given to the river solve: 'chart', 'narrow' (narrowed by the flop and turn actions,
        # poker_engine/river_ranges.py) or 'scrambled' (negative control); None = the POKER_EXPERT_RIVER_RANGES
        # setting (default chart); also 'freq' (the opponent's range on the "called one open" line from its observed
        # preflop frequencies) and 'oracle' (that range from INTERMEDIATE's own preflop rule, a diagnostic only),
        # docs/bots_expert/EXPECTED_FREQ_RANGE.md
        self.expert_river_ranges = None
        # count opponents' preflop actions at 6-max chart nodes vs one open (poker_engine/freq_ranges.py); None = on
        # exactly when the river ranges are 'freq'
        self.expert_preflop_counts = None
        # who decides a river decision with nothing to call when the live solve is on: 'solver' (as every other river
        # decision) or 'advanced' (ADVANCED's bet/check rule and size; the solve only when facing a bet,
        # docs/bots_expert/EXPECTED_RIVER_FIRST_BET.md); None = the POKER_EXPERT_RIVER_BET setting (default advanced
        # since 2026-12-17)
        self.expert_river_bet = None
        # 6-max: read the shipped 6-max preflop charts and solve 6-max rivers with two live players
        # (docs/bots_expert/EXPECTED_MULTIWAY.md); None = the POKER_EXPERT_6MAX setting (default on since 2026-12-17)
        self.expert_sixmax = None
        self.river_solve_times: List[float] = []
        self.river_range_times: List[float] = []
        self.expert_stats = {'pushfold_sb': 0, 'pushfold_bb': 0, 'preflop_table': 0, 'advanced': 0,
                             'river_solver': 0, 'river_solver_fail': 0, 'river_no_line': 0, 'river_unmapped': 0,
                             'river_capped': 0, 'river_solves': 0, 'river_narrowed': 0, 'river_narrow_empty': 0,
                             'river_narrow_skip': 0, 'river_6max_hu': 0, 'river_multiway': 0,
                             'river_range_line': 0, 'river_range_gate_in': 0, 'river_range_replaced': 0,
                             'river_bet_advanced': 0}
        self._expert_raises: List[str] = []
    
    def decide_action(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        根据游戏状态决定下一步动作
        
        Args:
            game_state: 游戏状态字典，包含公共牌、底池、当前下注等信息
            
        Returns:
            Tuple[PlayerAction, int]: (动作类型, 下注金额)
        """
        # 按牌桌的玩法评估手牌（牌堆、底牌张数、牌型顺序）
        self.variant = game_state.get('variant') or self.variant

        # 检查基本状态
        if self.chips <= 0:
            return PlayerAction.FOLD, 0
        
        if self.status not in [PlayerStatus.PLAYING, PlayerStatus.ALL_IN]:
            return PlayerAction.FOLD, 0
        
        try:
            if self.bot_level == BotLevel.BEGINNER:
                result = self._beginner_strategy(game_state)
            elif self.bot_level == BotLevel.INTERMEDIATE:
                result = self._intermediate_strategy(game_state)
            elif self.bot_level == BotLevel.ADVANCED:
                result = self._advanced_strategy(game_state)
            elif self.bot_level == BotLevel.GOD:
                result = self._god_strategy(game_state)
            elif self.bot_level == BotLevel.EXPERT:
                result = self._expert_strategy(game_state)
            else:
                result = self._advanced_strategy(game_state)
            
            # 验证返回结果
            if result and len(result) == 2:
                action_type, amount = result
                # 确保动作类型有效
                if isinstance(action_type, PlayerAction) and isinstance(amount, (int, float)):
                    return action_type, int(amount)
            
            # 如果策略返回无效结果，使用兜底策略
            print(f"🤖 {self.nickname} 策略返回无效结果: {result}，使用兜底策略")
            return self._fallback_strategy(game_state)
            
        except Exception as e:
            print(f"🤖 {self.nickname} 决策异常: {e}，使用兜底策略")
            return self._fallback_strategy(game_state)
    
    def _bet(self, game_state: Dict, amount: int) -> Tuple[PlayerAction, int]:
        """无需跟注时主动下注 amount（不低于最小下注，超过筹码则全下）"""
        if game_state.get('current_bet', 0) > 0:
            # 桌上已有下注但自己已跟平（如翻牌前大盲的选择权）：主动下注即加注
            return self._raise(game_state, amount)
        amount = max(int(amount), game_state.get('min_bet', game_state.get('big_blind', 20)))
        if amount >= self.chips:
            return PlayerAction.ALL_IN, self.chips
        return PlayerAction.BET, amount

    def _raise(self, game_state: Dict, raise_by: int) -> Tuple[PlayerAction, int]:
        """
        在当前下注基础上加注 raise_by。返回的金额是「加注到」的总额（牌桌的约定），
        不低于最小加注，筹码不够时全下
        """
        current_bet = game_state.get('current_bet', 0)
        raise_to = max(current_bet + int(raise_by), game_state.get('min_raise_to', current_bet * 2))
        if raise_to - self.current_bet >= self.chips:
            return PlayerAction.ALL_IN, self.chips
        return PlayerAction.RAISE, raise_to

    def _fallback_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """兜底策略：确保总是返回有效动作"""
        current_bet = game_state.get('current_bet', 0)
        call_amount = current_bet - self.current_bet
        pot_size = game_state.get('pot_size', 0)
        
        # 如果无需跟注，就过牌
        if call_amount <= 0:
            return PlayerAction.CHECK, 0
        
        # 如果跟注金额超过筹码，就弃牌
        if call_amount >= self.chips:
            return PlayerAction.FOLD, 0
        
        # 计算底池赔率
        pot_odds = call_amount / (pot_size + call_amount) if (pot_size + call_amount) > 0 else 1
        
        # 如果是合理的跟注（考虑底池赔率和筹码比例），就跟注
        if call_amount <= self.chips * 0.25 or pot_odds < 0.33:  # 增加跟注阈值到25%，或底池赔率好
            return PlayerAction.CALL, call_amount
        
        # 否则弃牌
        return PlayerAction.FOLD, 0
    
    def _beginner_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        初级机器人策略：保守型，较少诈唬
        """
        if self.chips <= 0:
            return PlayerAction.FOLD, 0
            
        community_cards = game_state.get('community_cards', [])
        current_bet = game_state.get('current_bet', 0)
        big_blind = game_state.get('big_blind', 20)
        pot_size = game_state.get('pot_size', 0)
        
        # 评估手牌强度
        if len(community_cards) >= 3:
            evaluator = self.variant.evaluator
            hand_rank, _ = evaluator.evaluate_hand(self.hole_cards, community_cards)
            hand_strength = evaluator.strength(hand_rank) / 10.0
        else:
            hand_strength = self._evaluate_preflop_hand()
        # 阈值按玩法与街取（poker_engine/bot_thresholds.json；德州扑克即原来的常数）
        t = self._thresholds('beginner', community_cards, game_state)
        
        call_amount = current_bet - self.current_bet
        
        # 无需跟注的情况
        if call_amount == 0:
            if hand_strength > t['bet_strength']:  # 强牌才下注（新手下注尺度小：最小下注）
                return self._bet(game_state, big_blind)
            else:
                return PlayerAction.CHECK, 0
        
        # 需要跟注的情况
        if call_amount > self.chips:
            if hand_strength > t['allin_strength']:  # 只有非常强的牌才全下
                return PlayerAction.ALL_IN, self.chips
            else:
                return PlayerAction.FOLD, 0
        
        # 根据手牌强度决定 - 调整为更合理的阈值
        
        # 计算底池赔率
        pot_odds = call_amount / (pot_size + call_amount) if (pot_size + call_amount) > 0 else 1
        
        # 更宽松的弃牌阈值，避免过度弃牌
        if hand_strength < t['fold_below']:  # 只有最垃圾的牌才弃牌
            return PlayerAction.FOLD, 0
        elif hand_strength < t['marginal_below']:
            # 边际牌：考虑底池赔率和随机性
            if pot_odds > t['marginal_fold_pot_odds']:  # 底池赔率好的时候弃牌
                return PlayerAction.FOLD, 0
            elif random.random() < t['marginal_call_prob']:  # 70% 跟注
                return PlayerAction.CALL, call_amount
            else:
                return PlayerAction.FOLD, 0
        elif hand_strength < t['medium_below']:
            # 中等牌：基本跟注
            if random.random() < t['medium_call_prob']:  # 85% 跟注
                return PlayerAction.CALL, call_amount
            else:
                return PlayerAction.FOLD, 0
        else:
            # 强牌：跟注或加注
            if random.random() < t['strong_raise_prob']:  # 40% 最小加注
                return self._raise(game_state, 0)
            else:
                return PlayerAction.CALL, call_amount
    
    def _intermediate_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        中级机器人策略：真实胜率 + 底池赔率。
        equity：对当前对手人数的真实胜率，用于和底池赔率比较（是否值得跟注）；
        strength：牌力，用于决定是否主动下注/加注——翻牌前取单挑胜率（否则多人局里连 AA 都不加注），
        翻牌后取蒙特卡洛胜率。
        """
        if self.chips <= 0:
            return PlayerAction.FOLD, 0

        community_cards = game_state.get('community_cards', [])
        pot_size = game_state.get('pot_size', 0)
        num_opponents = game_state.get('num_opponents', max(1, game_state.get('active_players', 2) - 1))
        position = game_state.get('position', 'middle')
        call_amount = game_state.get('to_call', max(0, game_state.get('current_bet', 0) - self.current_bet))

        t = self._thresholds('intermediate', community_cards, game_state)
        if len(community_cards) >= 3:
            equity = self._improved_monte_carlo(community_cards, num_opponents, t['mc_iterations'])
            strength = equity
        else:
            equity = self._preflop_win_rate(num_opponents)
            strength = preflop_equity(self.hole_cards, 1, self.variant)

        # 位置调整：后位信息更多，可以打得更宽一些
        position_bonus = {'early': t['position_bonus_early'], 'middle': 0,
                          'late': t['position_bonus_late']}.get(position, 0)
        strength = max(0.0, min(1.0, strength + position_bonus))

        # 无需跟注
        if call_amount == 0:
            if strength > t['value_bet']:
                # 价值下注
                return self._bet(game_state, self._calculate_bet_size(pot_size, strength, 'value', t))
            elif strength > t['semibluff_min'] and len(community_cards) >= 3 and random.random() < t['semibluff_prob']:
                # 小概率半诈唬
                return self._bet(game_state, self._calculate_bet_size(pot_size, strength, 'bluff', t))
            return PlayerAction.CHECK, 0

        pot_odds = call_amount / (pot_size + call_amount) if (pot_size + call_amount) > 0 else 1

        # 跟注即全下
        if call_amount >= self.chips:
            return ((PlayerAction.ALL_IN, self.chips) if equity > pot_odds * t['allin_odds_factor']
                    else (PlayerAction.FOLD, 0))

        if equity > pot_odds + t['call_margin']:
            if strength > t['big_raise']:
                # 强牌大幅加注：加注幅度按跟注后的底池计算
                return self._raise(game_state, self._calculate_bet_size(pot_size + call_amount, strength, 'value', t))
            if strength > t['min_raise'] and random.random() < t['min_raise_prob']:
                # 较强的牌有时最小加注
                return self._raise(game_state, 0)
            return PlayerAction.CALL, call_amount
        if equity > pot_odds - t['loose_call_margin'] and random.random() < t['loose_call_prob']:
            # 边际情况偶尔跟注，避免过于好读
            return PlayerAction.CALL, call_amount
        return PlayerAction.FOLD, 0

    def _advanced_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        高级机器人策略：真实胜率 + 对手建模 + 位置 + 筹码深度。
        - 面对下注时，按下注者的风格修正胜率（紧的玩家下注时范围更强，激进的玩家诈唬更多）
        - 翻牌前按位置决定开池范围，强牌再加注
        - 翻牌后价值下注按胜率定尺度；听牌半诈唬；河牌诈唬频率按下注尺度与对手弃牌倾向计算
        - 筹码越深，边缘牌跟注要求的胜率余量越大
        """
        if self.chips <= 0:
            return PlayerAction.FOLD, 0

        board = game_state.get('community_cards', [])
        pot = game_state.get('pot_size', 0)
        big_blind = game_state.get('big_blind', 20)
        num_opponents = game_state.get('num_opponents', max(1, game_state.get('active_players', 2) - 1))
        position = game_state.get('position', 'middle')
        call_amount = game_state.get('to_call', max(0, game_state.get('current_bet', 0) - self.current_bet))
        preflop = len(board) < 3

        opponents = [p for p in game_state.get('all_players', []) if p.id != self.id
                     and p.status in (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)]
        profiles = [self._opponent_profile(p.id) for p in opponents] or [self._opponent_profile(None)]
        avg_tightness = sum(pr['tightness'] for pr in profiles) / len(profiles)

        t = self._thresholds('advanced', board, game_state)
        if preflop:
            strength = preflop_equity(self.hole_cards, 1, self.variant)
            equity = preflop_equity(self.hole_cards, num_opponents, self.variant)
        else:
            equity = equity_vs_random(self.hole_cards, board, num_opponents, t['mc_iterations'],
                                      variant=self.variant)['equity']
            strength = equity

        # 面对下注：下注者的范围比随机手牌强，按其风格折算胜率
        if call_amount > 0 and opponents:
            aggressor = max(opponents, key=lambda p: p.current_bet)
            profile = self._opponent_profile(aggressor.id)
            factor = 0.85 - 0.3 * (profile['tightness'] - 0.5) + 0.2 * (profile['aggression'] - 0.5)
            equity *= max(0.6, min(1.0, factor))

        spr = self.chips / max(pot, big_blind)
        margin = t['margin_base'] + t['margin_depth'] * min(spr, 10) / 10  # 筹码越深，边缘跟注越谨慎

        # ---------- 无需跟注 ----------
        if call_amount == 0:
            if preflop:
                # 翻牌前（大盲选择权或平跟的底池）：按位置的开池标准加注
                open_threshold = {'early': t['open_check_early'], 'middle': t['open_check_middle'],
                                  'late': t['open_check_late']}.get(position, t['open_check_middle'])
                if strength >= open_threshold:
                    return self._bet(game_state, max(pot, 2 * big_blind))
                return PlayerAction.CHECK, 0
            # 对跟注站可以更薄地价值下注
            value_threshold = t['value_loose'] if avg_tightness < t['loose_table_tightness'] else t['value']
            if equity >= t['big_value']:
                return self._bet(game_state, pot * 0.9)
            if equity >= value_threshold:
                return self._bet(game_state, pot * (0.5 + (equity - value_threshold)))
            if len(board) < 5 and t['semibluff_min'] <= equity < value_threshold and num_opponents <= 2:
                # 听牌/中等牌半诈唬：后位更积极
                if random.random() < (t['semibluff_prob_late'] if position == 'late' else t['semibluff_prob']):
                    return self._bet(game_state, pot * 0.5)
            if len(board) == 5 and equity < t['river_bluff_max'] and num_opponents <= 2:
                # 河牌诈唬：诈唬占下注范围的比例 b/(p+2b)，再乘以对手弃牌倾向
                bet = pot * 0.66
                if random.random() < avg_tightness * bet / (pot + 2 * bet):
                    return self._bet(game_state, bet)
            return PlayerAction.CHECK, 0

        # ---------- 面对下注 ----------
        pot_odds = call_amount / (pot + call_amount)
        if call_amount >= self.chips:
            # 跟注即全下：只看胜率是否够，不做「诈唬跟注」
            return (PlayerAction.ALL_IN, self.chips) if equity > pot_odds else (PlayerAction.FOLD, 0)

        if preflop:
            if strength >= t['threebet']:
                # QQ+、AK 等强牌再加注（约 3 倍）
                return self._raise(game_state, pot + call_amount)
            open_threshold = {'early': t['open_facing_early'], 'middle': t['open_facing_middle'],
                              'late': t['open_facing_late']}.get(position, t['open_facing_middle'])
            if call_amount <= big_blind and strength >= open_threshold:
                # 无人加注的底池：按位置开池加注
                return self._raise(game_state, pot + call_amount)
            if equity > pot_odds + margin:
                return PlayerAction.CALL, call_amount
            return PlayerAction.FOLD, 0

        if equity >= t['raise_equity']:
            return self._raise(game_state, (pot + call_amount) * 0.75)
        if equity > pot_odds + margin:
            return PlayerAction.CALL, call_amount
        if (len(board) >= 4 and num_opponents == 1 and position == 'late' and equity < t['bluffraise_max']
                and self._opponent_profile(opponents[0].id if opponents else None)['aggression']
                > t['bluffraise_aggression']
                and random.random() < t['bluffraise_prob']):
            # 对激进对手偶尔用空气牌加注反诈唬
            return self._raise(game_state, (pot + call_amount) * 0.75)
        return PlayerAction.FOLD, 0

    # ---------- 专家（EXPERT）：德州扑克的推弃均衡表 + 可选翻牌前表，其余节点同高级 ----------

    def _expert_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        EXPERT (NLHE only; every other variant plays exactly ADVANCED):
        - SB-vs-BB push/fold subgame (heads-up, or folded to the SB), effective stack <= switch depth: the SB shoves
          or folds from pushfold_hu.json; a BB facing the SB's first-action shove calls or folds from it up to 25 bb;
        - other preflop nodes: an optional preflop table (poker_engine/data/preflop_<game>_<depth>bb.json);
        - the river of a heads-up hand, when the live river solve is on and the solver is installed
          (poker_engine/river_solver.py, docs/bots_expert/EXPECTED_RIVER.md): the solved strategy; any failure of it
          plays ADVANCED for that decision; with the 6-max setting on, also the river of a hand dealt to 6 players
          with exactly two live players (docs/bots_expert/EXPECTED_MULTIWAY.md); three or more live players on the
          river always play ADVANCED (the solver is two-player only);
        - everything else (no table, a node the tables do not have, flop, turn): ADVANCED.
        Mixed strategies are drawn with the global random, so seeded runs stay reproducible (the river solve itself
        is multi-threaded and time-capped, so its strategy is not guaranteed bit-identical between runs).
        """
        if self.variant.name != 'nlhe':
            return self._advanced_strategy(game_state)
        node = self._expert_preflop_context(game_state)
        if node is not None:
            tables = self._expert_tables_in_use()
            result = self._expert_pushfold(node, tables)
            if result is None:
                result = self._expert_preflop_table(node, tables)
            if result is not None:
                return result
        if len(game_state.get('community_cards') or []) == 5:
            mode = self._expert_river_mode()
            if (mode != 'off' and river_solver.available() and self._expert_river_bet() == 'advanced'
                    and game_state.get('to_call', 0) <= 0):
                # EXPECTED_RIVER_FIRST_BET.md: the hero can bet -> ADVANCED decides (bet/check and size), no solve
                self.expert_stats['river_bet_advanced'] += 1
                mode = 'off'
            if mode != 'off' and river_solver.available():
                result = river_solver.decide(self, game_state, scrambled=(mode == 'scrambled'),
                                             ranges=self._expert_river_ranges(), sixmax=self._expert_sixmax())
                if result is not None:
                    return result
        self.expert_stats['advanced'] += 1
        return self._advanced_strategy(game_state)

    def _expert_river_mode(self) -> str:
        mode = self.expert_river
        if mode is None:
            mode = {'1': 'on', 'on': 'on', 'scrambled': 'scrambled'}.get(
                os.environ.get('POKER_EXPERT_RIVER', '1').strip().lower(), 'off')
        return mode

    def _expert_river_bet(self) -> str:
        setting = self.expert_river_bet
        if setting is None:
            setting = os.environ.get('POKER_EXPERT_RIVER_BET', 'advanced').strip().lower()
        return 'solver' if setting == 'solver' else 'advanced'

    def _expert_sixmax(self) -> bool:
        return expert_tables.sixmax_on() if self.expert_sixmax is None else bool(self.expert_sixmax)

    def _expert_tables_in_use(self):
        """This bot's tables: an explicit set (tests, the permuted control), else the shipped ones; the 6-max charts
        only with the 6-max setting on."""
        if self.expert_tables is not None:
            return self.expert_tables
        return expert_tables.default_6max() if self._expert_sixmax() else expert_tables.default()

    def _expert_river_ranges(self) -> str:
        ranges = self.expert_river_ranges
        if ranges is None:
            setting = os.environ.get('POKER_EXPERT_RIVER_RANGES', 'chart').strip().lower()
            ranges = setting if setting in ('narrow', 'freq') else 'chart'
        return ranges

    def _expert_counts_on(self) -> bool:
        if self.bot_level != BotLevel.EXPERT:
            return False
        on = self.expert_preflop_counts
        return self._expert_river_ranges() == 'freq' if on is None else bool(on)

    def _count_preflop_node(self, player_id: str, context: Dict):
        """Record an opponent's action taken at a 6-max chart node vs one open (EXPECTED_FREQ_RANGE.md): the table's
        context carries this hand's log (the action is its last entry), the players dealt in and the big blind."""
        log, dealt, bb = context.get('hand_actions'), context.get('hand_players'), context.get('big_blind')
        if not log or not dealt or not bb or log[-1].get('player') != player_id:
            return
        obs = freq_ranges.vs_open_observation(log[-1], log[:-1], dealt, bb, self._expert_tables_in_use())
        if obs is None:
            return
        counts = self._pattern(player_id).setdefault(freq_ranges.COUNT_KEY, freq_ranges.new_counts())
        freq_ranges.record(counts, *obs)

    def _expert_preflop_context(self, game_state: Dict) -> Optional[Dict]:
        """The preflop situation, or None when it is not a blinds-structure NLHE preflop decision."""
        if game_state.get('community_cards') or game_state.get('stage', 'pre_flop') != 'pre_flop':
            return None
        if game_state.get('game_mode', 'blinds') != 'blinds' or len(self.hole_cards) != self.variant.hole_cards:
            return None
        bb, sb = game_state.get('big_blind', 0), game_state.get('small_blind')
        if not bb or sb is None or 2 * sb != bb:
            return None
        players = game_state.get('hand_players') or [p for p in game_state.get('all_players', [])
                                                     if len(p.hole_cards) == self.variant.hole_cards]
        players = [p for p in players if p.status in (PlayerStatus.PLAYING, PlayerStatus.ALL_IN, PlayerStatus.FOLDED)]
        if self not in players:
            return None
        return {'bb': bb, 'sb': sb, 'players': players, 'to_call': game_state.get('to_call', 0),
                'pot': game_state.get('pot_size', 0), 'current_bet': game_state.get('current_bet', 0),
                'min_raise_to': game_state.get('min_raise_to', 0),
                'idx': expert_tables.class_index(self.hole_cards)}

    def _expert_pushfold(self, node: Dict, tables) -> Optional[Tuple[PlayerAction, int]]:
        bb, sb, players = node['bb'], node['sb'], node['players']
        others = [p for p in players if p is not self]
        if self.has_acted or node['to_call'] <= 0:
            return None
        if self.is_small_blind and self.current_bet == sb:
            # SB first in: everyone but the BB has folded, nobody has put in more than a blind
            big = [p for p in others if p.is_big_blind]
            if len(big) != 1:
                return None
            big = big[0]
            if (big.status != PlayerStatus.PLAYING or big.chips <= 0 or big.current_bet != bb
                    or node['current_bet'] != bb
                    or any(p.status != PlayerStatus.FOLDED or p.current_bet > 0 for p in others if p is not big)):
                return None
            stack = min(self.chips + self.current_bet, big.chips + big.current_bet) / bb
            switch = self.expert_switch_bb if self.expert_switch_bb is not None else expert_tables.switch_bb()
            if stack > switch:
                return None
            p = tables.sb_shove(stack, node['idx'])
            if p is None:
                return None
            self.expert_stats['pushfold_sb'] += 1
            if p >= 1.0 or (p > 0.0 and random.random() < p):
                return PlayerAction.ALL_IN, self.chips
            return PlayerAction.FOLD, 0
        if self.is_big_blind and self.current_bet == bb:
            # BB facing the SB's shove (its first action): everyone else folded, no other money in the pot
            small = [p for p in others if p.is_small_blind]
            if len(small) != 1:
                return None
            small = small[0]
            if (small.status != PlayerStatus.ALL_IN or small.current_bet <= bb
                    or any(p.status != PlayerStatus.FOLDED or p.current_bet > 0 for p in others if p is not small)
                    or node['pot'] != small.current_bet + self.current_bet):
                return None
            stack = min(small.current_bet, self.chips + self.current_bet) / bb
            if stack > 25.0:
                return None
            q = tables.bb_call(stack, node['idx'])
            if q is None:
                return None
            self.expert_stats['pushfold_bb'] += 1
            if q >= 1.0 or (q > 0.0 and random.random() < q):
                if node['to_call'] >= self.chips:
                    return PlayerAction.ALL_IN, self.chips
                return PlayerAction.CALL, node['to_call']
            return PlayerAction.FOLD, 0
        return None

    def _expert_positions(self, players: List[Player]) -> Optional[Dict[str, str]]:
        """Position names by player id: heads-up SB (the dealer) / BB; 6 players BTN, SB, BB, UTG, HJ, CO."""
        names = {2: ('SB', 'BB'), 6: ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')}.get(len(players))
        dealer = [i for i, p in enumerate(players) if p.is_dealer]
        if names is None or len(dealer) != 1:
            return None
        return {players[(dealer[0] + k) % len(players)].id: name for k, name in enumerate(names)}

    def _expert_preflop_table(self, node: Dict, tables) -> Optional[Tuple[PlayerAction, int]]:
        bb, players = node['bb'], node['players']
        game = {2: 'hu', 6: '6max'}.get(len(players))
        pos = self._expert_positions(players) if game else None
        if pos is None:
            return None
        others = [p for p in players if p is not self]
        live = [p for p in others if p.status != PlayerStatus.FOLDED]
        if not live:
            return None
        stack = min(self.chips + self.current_bet, max(p.chips + p.current_bet for p in live)) / bb
        table = tables.preflop(game, stack)
        if table is None:
            return None
        blind = lambda p: node['sb'] if p.is_small_blind else (bb if p.is_big_blind else 0)
        # folded players put in no more than their blind (no dead raise in the pot)
        if any(p.status == PlayerStatus.FOLDED and p.current_bet > blind(p) for p in others):
            return None
        raisers = [p for p in live if p.current_bet > max(bb, self.current_bet)]
        # every live player other than the one raiser has folded or has not acted yet
        rest_ok = all(not p.has_acted for p in live if p not in raisers)
        if not rest_ok or len(raisers) > 1:
            return None
        hero = pos[self.id]
        if not raisers:
            if self._expert_raises or self.has_acted or node['current_bet'] != bb:
                return None
            kind, villain, size, allin = 'first_in', None, None, False
        else:
            v = raisers[0]
            history = tuple(self._expert_raises)
            kind = {(): 'open', ('open',): '3bet', ('3bet',): '4bet'}.get(history)
            if kind is None or (kind == 'open' and self.has_acted):
                return None
            villain, size, allin = pos[v.id], v.current_bet / bb, v.status == PlayerStatus.ALL_IN
        entry = tables.preflop_node(table, hero, kind, villain, size, allin)
        if entry is None:
            return None
        label = tables.sample(entry, node['idx'])
        self.expert_stats['preflop_table'] += 1
        return self._expert_apply(label, kind, node)

    def _expert_apply(self, label: str, kind: str, node: Dict) -> Tuple[PlayerAction, int]:
        """Turn a table action label into a legal engine action."""
        to_call, bb = node['to_call'], node['bb']
        if label == 'fold':
            return (PlayerAction.CHECK, 0) if to_call <= 0 else (PlayerAction.FOLD, 0)
        if label in ('check', 'call'):
            if to_call <= 0:
                return PlayerAction.CHECK, 0
            return (PlayerAction.ALL_IN, self.chips) if to_call >= self.chips else (PlayerAction.CALL, to_call)
        raised = {'first_in': 'open', 'open': '3bet', '3bet': '4bet'}.get(kind, 'other')
        last_raise = node['min_raise_to'] - node['current_bet']
        can_raise = (not (self.has_acted and 0 < to_call < last_raise)
                     and self.chips + self.current_bet > node['current_bet'])
        if label != 'allin' and not can_raise:
            # the raise is not open to this player: call instead
            return self._expert_apply('call', kind, node)
        if label == 'allin':
            self._expert_raises.append(raised)
            return PlayerAction.ALL_IN, self.chips
        target = int(round(float(label[len('raise_'):]) * bb))
        target = max(target, node.get('min_raise_to', 0) or 0, node['current_bet'] + bb)
        self._expert_raises.append(raised)
        if target - self.current_bet >= self.chips:
            return PlayerAction.ALL_IN, self.chips
        return PlayerAction.RAISE, target

    def _evaluate_preflop_hand(self) -> float:
        """
        翻牌前牌力（0~1）：由对 1 名随机对手的真实胜率线性换算，
        72o（约 35%）≈ 0.09，22（约 50%）≈ 0.36，AKs（约 67%）≈ 0.67，AA（约 85%）= 1
        """
        if len(self.hole_cards) != self.variant.hole_cards:
            return 0.0
        t = bot_thresholds.View(self.variant.name, 'beginner', 'pre_flop', 1)
        return max(0.0, min(1.0, (preflop_equity(self.hole_cards, 1, self.variant) - t['preflop_scale_lo'])
                            / t['preflop_scale_span']))

    def _thresholds(self, level: str, board: List[Card], game_state: Dict) -> 'bot_thresholds.View':
        """本次决策的阈值：按玩法、街（由公共牌张数定）与对手人数从 poker_engine/bot_thresholds 取"""
        street = {0: 'pre_flop', 3: 'flop', 4: 'turn', 5: 'river'}.get(len(board), 'pre_flop')
        num_opponents = game_state.get('num_opponents', max(1, game_state.get('active_players', 2) - 1))
        return bot_thresholds.View(self.variant.name, level, street, num_opponents)

    def _preflop_win_rate(self, num_opponents: int) -> float:
        """翻牌前对 num_opponents 名随机对手的真实胜率"""
        if len(self.hole_cards) != self.variant.hole_cards:
            return 0.0
        return preflop_equity(self.hole_cards, num_opponents, self.variant)

    def _improved_monte_carlo(self, community_cards: List[Card], num_opponents: int, simulations: int = 1000) -> float:
        """蒙特卡洛胜率：完整比较牌型、点数与踢脚，平局按人数分摊"""
        if len(self.hole_cards) != self.variant.hole_cards:
            return 0.0
        return equity_vs_random(self.hole_cards, community_cards, num_opponents, simulations,
                                variant=self.variant)['equity']

    def _calculate_bet_size(self, pot_size: int, win_prob: float, bet_type: str, t=None) -> int:
        """计算下注大小（中级机器人使用）；t：本次决策的阈值（见 _thresholds），缺省为德州扑克的数值"""
        size_big = t['size_big'] if t is not None else 0.8
        size_mid = t['size_mid'] if t is not None else 0.65
        if bet_type == 'value':
            # 价值下注：根据胜率调整大小
            if win_prob > size_big:
                return int(pot_size * 0.8)  # 强牌大注
            elif win_prob > size_mid:
                return int(pot_size * 0.6)  # 中等牌中注
            else:
                return int(pot_size * 0.4)  # 弱牌小注
        elif bet_type == 'bluff':
            # 诈唬下注：通常较大
            return int(pot_size * 0.7)
        else:
            return int(pot_size * 0.5)

    # ---------- 对手建模 ----------

    def observe_new_hand(self, opponent_ids: List[str]):
        """新一手牌开始：记录本手牌参与的对手，用于统计入池率等"""
        self.session_stats['hands_played'] += 1
        self._expert_raises = []
        # the bot also keeps the same counts on itself (the table reports its own actions to it): what its opponents
        # count about it, read by the EXPERT river range narrowing; no strategy reads its own entry
        for pid in list(opponent_ids) + [self.id]:
            pattern = self._pattern(pid)
            pattern['hands'] += 1
            pattern['vpip_this_hand'] = False
            pattern['pfr_this_hand'] = False

    def update_opponent_pattern(self, player_id: str, action: PlayerAction, amount: int, context: Dict):
        """
        记录对手的一次行动（由牌桌在每次行动后调用）。
        统计：主动入池（翻牌前跟注/下注/加注）、翻牌前加注、激进行动（下注/加注/全下）与被动行动（跟注）
        """
        pattern = self._pattern(player_id)
        preflop = context.get('stage') == 'pre_flop'
        if action in (PlayerAction.CALL, PlayerAction.BET, PlayerAction.RAISE, PlayerAction.ALL_IN):
            if preflop and not pattern['vpip_this_hand']:
                pattern['vpip'] += 1
                pattern['vpip_this_hand'] = True
        if action in (PlayerAction.BET, PlayerAction.RAISE, PlayerAction.ALL_IN):
            pattern['aggressive'] += 1
            if preflop and not pattern['pfr_this_hand']:
                pattern['pfr'] += 1
                pattern['pfr_this_hand'] = True
        elif action == PlayerAction.CALL:
            pattern['passive'] += 1
        elif action == PlayerAction.FOLD:
            pattern['folds'] += 1
        if preflop and player_id != self.id and self._expert_counts_on():
            self._count_preflop_node(player_id, context)

    def _pattern(self, player_id: str) -> Dict:
        if player_id not in self.opponent_patterns:
            self.opponent_patterns[player_id] = {
                'hands': 0, 'vpip': 0, 'pfr': 0, 'aggressive': 0, 'passive': 0, 'folds': 0,
                'vpip_this_hand': False, 'pfr_this_hand': False
            }
        return self.opponent_patterns[player_id]

    def _opponent_profile(self, player_id: Optional[str]) -> Dict[str, float]:
        """
        对手画像（带先验，样本少时接近平均玩家）：
        tightness = 1 - 入池率（先验入池率 30%），aggression = 激进行动占比（先验 50%）
        """
        pattern = self.opponent_patterns.get(player_id) if player_id else None
        if not pattern:
            return {'tightness': 0.7, 'aggression': 0.5}
        vpip_rate = (pattern['vpip'] + 1.5) / (pattern['hands'] + 5)
        aggression = (pattern['aggressive'] + 1) / (pattern['aggressive'] + pattern['passive'] + 2)
        return {'tightness': 1 - vpip_rate, 'aggression': aggression}

    def _god_strategy(self, game_state: Dict) -> Tuple[PlayerAction, int]:
        """
        德州扑克之神：能看到所有玩家的底牌。
        对所有仍在牌局中的对手（含已全下者）计算精确胜率（翻牌后穷举剩余公共牌，翻牌前抽样），
        弃牌玩家的底牌作为死牌排除，再按胜率与底池赔率决策。
        """
        if self.chips <= 0:
            return PlayerAction.FOLD, 0

        community_cards = game_state.get('community_cards', [])
        pot_size = game_state.get('pot_size', 0)
        big_blind = game_state.get('big_blind', 20)
        call_amount = game_state.get('to_call', max(0, game_state.get('current_bet', 0) - self.current_bet))
        all_players = game_state.get('all_players', [])

        opponents = [p for p in all_players if p.id != self.id and len(p.hole_cards) == self.variant.hole_cards
                     and p.status in (PlayerStatus.PLAYING, PlayerStatus.ALL_IN)]
        folded = [c for p in all_players if p.id != self.id and p.status == PlayerStatus.FOLDED for c in p.hole_cards]
        if not opponents:
            return (PlayerAction.CHECK, 0) if call_amount == 0 else (PlayerAction.CALL, call_amount)

        equity = equity_vs_known(self.hole_cards, [p.hole_cards for p in opponents], community_cards,
                                 dead_cards=folded, variant=self.variant)
        # 还能继续下注的对手（已全下的对手不会再跟注，对他们下注没有意义）
        can_respond = [p for p in opponents if p.status == PlayerStatus.PLAYING and p.chips > 0]
        print(f"🔮 德州扑克之神 {self.nickname}: 对 {len(opponents)} 名对手的真实胜率 {equity:.1%}")

        if call_amount == 0:
            if not can_respond:
                return PlayerAction.CHECK, 0
            if equity >= 0.8:
                return self._bet(game_state, pot_size)              # 大幅领先：满池下注榨取价值
            if equity >= 0.6:
                return self._bet(game_state, pot_size * 0.6)        # 领先：中等下注
            if len(community_cards) >= 4 and equity < 0.25 and random.random() < 0.2:
                # 转牌/河牌落后时偶尔诈唬，让对手无法通过「下注=领先」读牌
                return self._bet(game_state, pot_size * 0.6)
            return PlayerAction.CHECK, 0

        pot_odds = call_amount / (pot_size + call_amount)
        if call_amount >= self.chips:
            # 跟注即全下：胜率高于赔率就跟
            return (PlayerAction.ALL_IN, self.chips) if equity > pot_odds else (PlayerAction.FOLD, 0)
        if equity >= 0.75 and can_respond:
            return self._raise(game_state, pot_size + call_amount)  # 大幅领先：加注一个底池
        if equity > pot_odds:
            return PlayerAction.CALL, call_amount                    # 赔率合适：跟注
        return PlayerAction.FOLD, 0

    def to_dict(self, include_hole_cards: bool = False) -> dict:
        """扩展父类方法，增加机器人特有信息"""
        data = super().to_dict(include_hole_cards)
        data['bot_level'] = self.bot_level.value
        return data 