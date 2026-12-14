# 🃏 德州扑克游戏 / Texas Hold'em Poker Game

一个功能完整、体验丰富的在线多人德州扑克游戏，集成了智能AI、实时交互、数据分析和沉浸式音效体验。

A full-featured, experience-rich online multiplayer Texas Hold'em poker game with intelligent AI, real-time interaction, data analysis, and immersive audio experience.

![GitHub stars](https://img.shields.io/github/stars/stars1210JasonHe/texas-holdem-poker?style=social)
![GitHub forks](https://img.shields.io/github/forks/stars1210JasonHe/texas-holdem-poker?style=social)
![GitHub license](https://img.shields.io/github/license/stars1210JasonHe/texas-holdem-poker)
![Python version](https://img.shields.io/badge/python-3.8%2B-blue)

> 🔱 本版本合并了 Fujun（[JFRedist/texas-holdem-poker](https://github.com/JFRedist/texas-holdem-poker)，MIT）的改进：按真实规则结算（主池 / 边池、平分底池、退还无人跟注的筹码、输光转观战）、盲注与庄家轮换（含单挑）、最小加注与不足额全下、按真实胜率决策的机器人、牌型分析面板、中英文界面、房间解散、断线重连、局域网访问。完整列表见 [CHANGELOG](CHANGELOG.md)。
>
> 🔱 This version merges improvements by Fujun ([JFRedist/texas-holdem-poker](https://github.com/JFRedist/texas-holdem-poker), MIT): real settlement rules (main/side pots, split pots, uncalled-bet refund, busted players sit out), blind and button rotation (heads-up included), min-raise and short all-ins, equity-based bots, a hand-analysis panel, a Chinese/English UI, room dissolve, reconnect and LAN access. Full list: [CHANGELOG](CHANGELOG.md).

**环境变量 / Environment** — `POKER_HOST` (默认 default `0.0.0.0`) · `POKER_PORT` (`8888`) · `POKER_DEBUG` (`false`; 只在本机开发时设为 `1` / set `1` only for local development) · `POKER_ASYNC_MODE` (`eventlet`; `threading` 用于无法安装 eventlet 的环境 / where eventlet cannot be installed) · `SECRET_KEY` (不设则每次启动随机生成 / random per run if unset)

[中文](#中文版) | [English](#english-version)

---

## 中文版

### 🎯 项目概述

这是一个基于Web的实时多人德州扑克游戏平台，支持人机对战、智能辅助、数据分析和沉浸式音效。无论您是德州扑克新手还是资深玩家，都能在这里找到适合的游戏体验。

#### 🎮 在线体验
- **快速开始**: 无需注册，输入昵称即可开始游戏
- **多人对战**: 支持最多9人同时在线游戏
- **智能AI**: 提供不同难度的机器人对手
- **实时互动**: WebSocket实现低延迟实时通信

### ✨ 核心特性

#### 🎲 游戏体验
- **🃏 标准德州扑克规则** - 完整实现Hold'em游戏逻辑
- **👥 多人在线对战** - 支持2-9人实时游戏
- **🤖 智能AI机器人** - 三种难度级别的AI对手
- **🎵 沉浸式音效** - 智能背景音乐系统，根据游戏状态自动切换
- **📱 响应式设计** - 适配桌面、平板和手机设备
- **🔄 断线重连** - 网络断线后自动恢复游戏状态

#### 🧠 智能辅助
- **📊 实时胜率计算** - 蒙特卡洛模拟计算当前手牌胜率
- **🃏 记牌助手** - 跟踪已出现牌面，显示剩余牌组信息
- **📈 数据分析** - 详细的游戏统计和历史记录
- **🎯 决策建议** - 基于概率的最优决策提示
- **👀 观察者模式** - 零筹码玩家可继续观察游戏

#### 🎵 音乐系统
- **🎶 智能音乐切换** - 根据游戏场景自动播放相应音乐
- **🎛️ 音乐控制面板** - 播放/暂停、音量调节、位置自定义
- **⌨️ 快捷键操作** - M键切换播放，Ctrl+M打开设置
- **💾 偏好记忆** - 自动保存音量、静音状态等用户设置
- **📱 响应式界面** - 适配不同设备的音乐控制体验

#### 💾 数据管理
- **🗃️ 完整数据持久化** - SQLite数据库存储所有游戏数据
- **📋 摊牌记录系统** - 详细记录每次摊牌的牌型和排名
- **📊 个人统计面板** - 胜率、奖金、手牌历史等数据分析
- **🔍 历史查询** - 支持摊牌历史的详细查询和回顾
- **⚡ 状态恢复** - 游戏意外中断后的状态自动恢复

### 🛠️ 技术架构

#### 后端技术栈
- **🐍 Python 3.8+** - 核心开发语言
- **🌶️ Flask** - Web应用框架
- **🔌 Flask-SocketIO** - 实时通信
- **🗄️ SQLite** - 数据存储
- **🎯 自研游戏引擎** - 德州扑克核心逻辑

#### 前端技术栈
- **🌐 HTML5 + CSS3** - 现代Web标准
- **⚡ JavaScript ES6+** - 交互逻辑
- **🎨 Tailwind CSS** - 现代化UI框架
- **🔌 Socket.IO** - 实时通信客户端
- **🎵 Web Audio API** - 音频播放控制

### 🚀 快速开始

#### 环境要求
- **Python 3.8+**
- **现代浏览器** (Chrome 80+, Firefox 75+, Edge 80+, Safari 13+)

#### 安装步骤

1. **克隆项目**
```bash
git clone https://github.com/stars1210JasonHe/texas-holdem-poker.git
cd texas-holdem-poker
```

2. **创建虚拟环境**
```bash
python -m venv poker_env

# Windows
poker_env\Scripts\activate

# macOS/Linux  
source poker_env/bin/activate
```

3. **安装依赖**
```bash
pip install -r requirements.txt
```

4. **启动服务**
```bash
python app.py
```

5. **开始游戏**
```
浏览器访问: http://localhost:8888
```

### 🎮 游戏指南

#### 基础操作
- **♠️ 过牌 (Check)** - 不下注，传递行动权
- **💰 跟注 (Call)** - 跟进当前下注额
- **📈 加注 (Raise/Bet)** - 增加下注金额
- **🗑️ 弃牌 (Fold)** - 放弃当前手牌
- **🎯 全下 (All-in)** - 投入所有筹码

#### 🎵 音乐体验
- **🏠 大厅音乐** - 轻松舒缓的背景音乐
- **🎲 游戏桌音乐** - 专注沉稳的游戏配乐
- **⚡ 紧张时刻** - 轮到行动或大额下注时的刺激音乐

#### AI机器人级别
- **🟢 简单 (Beginner)** - 保守型打法，适合新手练习
- **🟡 中等 (Intermediate)** - 平衡型打法，有一定技巧
- **🔴 困难 (Advanced)** - 激进型打法，善于虚张声势

#### 玩法（Variant）
创建房间时可选：
- **德州扑克（标准）**：52 张牌，大小盲，规则与原引擎一致。「按比例下注」(game_mode=ante) 只是德州扑克的一个选项。
- **短牌（6+）**：36 张牌（6~A）。A-6-7-8-9 是顺子（9 高，A 当 1 用）；没有 A-2-3-4-5。同花 > 葫芦。
  **三条 > 顺子**（默认，部分线上「6+」平台的规则；`Variant.SHORT_DECK.with_options(straight_beats_trips=True)` 一个开关切换为顺子 > 三条，即 Triton 系列赛和经典规则的顺序）。
  强制下注：**每人交前注 + 按钮位下一个按钮盲**。房间的「小盲」设置即前注额，「大盲」即按钮盲额。
  翻牌前从按钮左手第一位开始行动，按钮最后行动（有选择权）；翻牌后同样从按钮左手开始。最小下注/加注 = 按钮盲。
  牌型分析面板暂只支持德州扑克（短牌与奥马哈房间里关闭）。
- **底池限注奥马哈（PLO）**：52 张牌，每人 **4 张底牌**，成牌必须用**恰好 2 张底牌 + 3 张公共牌**
  （公共牌四张同花、自己只有一张同花色底牌时不算同花）。大小盲结构与德州扑克相同。
  **底池限注**：最多加注到 = 当前下注 + (底池 + 跟注额)，例如底池 100、面对 50 的下注，最多加注到 250；
  空街首注最多下底池。最小下注/加注规则不变。真人超过上限会被拒绝并提示上限；机器人超过上限按上限执行；
  筹码超过上限时「全下」按「加注到上限」执行（按钮显示为「下满底池 $X」），筹码不足上限时仍是真正的全下。
  下注滑块与输入框的上限由服务端给出（`max_raise_to`）。牌型分析面板在奥马哈房间里关闭。
- 机器人按房间玩法计算胜率（短牌：36 张牌、短牌牌型；奥马哈：`poker_engine/omaha.py` 的 2+3 规则胜率）；
  下注阈值与德州扑克相同（未按玩法重新标定）。
#### 🆚 单挑桌与 🏆 锦标赛（Sit & Go）
- **单挑桌**：创建房间时“最大玩家数”选 **单挑（2人桌）**，再加 1 个机器人即可一对一。单挑规则由引擎处理：庄家 = 小盲，翻牌前庄家先行动，翻牌后大盲先行动。
- **锦标赛**：创建房间时勾选 **🏆 锦标赛（单桌 Sit & Go）**。规则选择：
  - 所有参赛者起始筹码相同（= 初始筹码），发第一手牌时统一设置；开赛后不能再加人（含机器人）。
  - **按手数升盲，不按时间**：每 N 手升一级（“每级手数”，默认 10）。盲注表可在表单里填写（如 `10/20, 15/30, 20/40`），留空则用默认表：从房间的小盲/大盲开始，倍数 1、1.5、2、3、4、6、8、12、16、24、32、48、64、96、128；最后一级之后保持不变。
  - 锦标赛只用盲注结构，不能与“按比例下注”组合。
  - 输光即淘汰（不再发牌）；名次 = 淘汰顺序，最后剩下的人第 1 名。**同一手里多人出局：这手开始时筹码多的人名次靠前**；开始筹码相同则座位靠前者名次靠前（简化处理，正式比赛会并列）。
  - 人数减到 2 人时自动按单挑规则下盲注（引擎按在座人数判断）。
  - 中途离桌（仍有筹码）即淘汰，筹码随人离开：两手之间离桌立即记录，牌局进行中离桌则在这手结算时记录。离桌后只剩一名有筹码的玩家时，锦标赛立即结束，此人第 1 名。
  - 奖金只是名义奖池的百分比，不涉及真钱：2 人参赛 100%；3 人及以上 50/30/20。
  - 结束后弹出最终排名（第 1、2、3…名）；“重新开始”开始新一场锦标赛。
  - **服务器重启**：每手牌结算后，把各座位筹码和锦标赛状态写入数据库（检查点）。重启后房间仍是锦标赛，恢复到**最后一手结算完成时**的状态：
    - 恢复：起始筹码、盲注表、每级手数；已打手数（因此当前级别和下一手的盲注不变）；参赛者、淘汰顺序（含出局手数）、冠军（若已结束）；每个座位的筹码和位置（已出局的人仍在座观战，机器人保留等级）；庄家位置（下一手按正常顺序轮转）。
    - 不恢复：**重启时正在进行的那一手作废**——底牌、公共牌、底池、下注都丢弃，筹码回到上一手结束时，重新发的这一手手数和盲注与作废的那手相同。下一轮投票不恢复。真人玩家在重新进入房间前标记为断线，不发牌（不会被记为淘汰）。
    - 普通牌桌的座位筹码也按同样的检查点保存，重启后不再回到初始筹码。
    - 旧数据库自动迁移（`tables` 表增加 `tournament_state` 列），不需要删除。

### 🔧 高级配置

#### 游戏房间设置
```python
DEFAULT_SETTINGS = {
    'small_blind': 10,      # 小盲注
    'big_blind': 20,        # 大盲注  
    'initial_chips': 1000,  # 初始筹码
    'max_players': 9,       # 最大玩家数
    'auto_start_delay': 3   # 自动开始延迟(秒)
}
```

#### 音乐文件配置
```bash
# 音乐文件路径 (static/audio/)
lobby-music.mp3    # 大厅背景音乐
table-music.mp3    # 游戏桌音乐  
action-music.mp3   # 紧张时刻音乐
```

### ⚠️ 已知限制

- **身份只靠昵称**：没有账号密码。用一个在线玩家的昵称登录会接管他的会话。适合朋友之间或局域网里玩，不适合公开部署后让陌生人进。
- **重启后长时间不回来的真人**：服务器重启后真人以「断线」状态恢复，不发牌也不淘汰，但没有超时移除。如果他和另一名玩家是最后两个有筹码的人，锦标赛会停住。
- **多线程模式**（`POKER_ASYNC_MODE=threading`）下，同一玩家同时发出两个行动可能都通过轮次检查。默认的 eventlet 模式在检查和改动之间不切换任务，按代码推断不受影响（未实测）。
- **换房间时筹码跟着人走**：离开一个房间再进另一个房间时，筹码不重置为新房间的初始筹码（只有筹码为 0 时才重置）。
- **断线的全下玩家**：会等这手牌结算完再移除，但最多等 10 分钟。
- **结算时出错**：如果一手牌结算过程中抛出异常，牌桌可能停在当前阶段，投票和重新开始都无法恢复，需要重启服务器（按代码推断，未复现）。

### 📞 联系方式

- **项目主页**: [GitHub Repository](https://github.com/stars1210JasonHe/texas-holdem-poker)
- **问题反馈**: [GitHub Issues](https://github.com/stars1210JasonHe/texas-holdem-poker/issues)

---

## English Version

### 🎯 Project Overview

This is a web-based real-time multiplayer Texas Hold'em poker game platform that supports human-AI battles, intelligent assistance, data analysis, and immersive audio effects. Whether you're a Texas Hold'em beginner or veteran player, you can find a suitable gaming experience here.

#### 🎮 Online Experience
- **Quick Start**: No registration required, just enter a nickname to start playing
- **Multiplayer Battles**: Support up to 9 players online simultaneously
- **Smart AI**: Provides robot opponents of different difficulty levels
- **Real-time Interaction**: WebSocket enables low-latency real-time communication

### ✨ Core Features

#### 🎲 Gaming Experience
- **🃏 Standard Texas Hold'em Rules** - Complete implementation of Hold'em game logic
- **👥 Multiplayer Online Battles** - Support 2-9 players real-time gaming
- **🤖 Smart AI Robots** - Three difficulty levels of AI opponents
- **🎵 Immersive Audio** - Smart background music system that automatically switches based on game state
- **📱 Responsive Design** - Compatible with desktop, tablet, and mobile devices
- **🔄 Disconnect Reconnection** - Automatic game state recovery after network disconnection

#### 🧠 Intelligent Assistance
- **📊 Real-time Win Rate Calculation** - Monte Carlo simulation for current hand win probability
- **🃏 Card Tracking Assistant** - Track revealed cards and display remaining deck information
- **📈 Data Analysis** - Detailed game statistics and historical records
- **🎯 Decision Suggestions** - Optimal decision tips based on probability
- **👀 Observer Mode** - Zero-chip players can continue observing the game

#### 🎵 Music System
- **🎶 Smart Music Switching** - Automatically play appropriate music based on game scenarios
- **🎛️ Music Control Panel** - Play/pause, volume adjustment, position customization
- **⌨️ Keyboard Shortcuts** - M key for play/pause, Ctrl+M for settings
- **💾 Preference Memory** - Automatically save volume, mute state, and other user settings
- **📱 Responsive Interface** - Music control experience adapted for different devices

#### 💾 Data Management
- **🗃️ Complete Data Persistence** - SQLite database stores all game data
- **📋 Showdown Recording System** - Detailed recording of hand types and rankings for each showdown
- **📊 Personal Statistics Panel** - Win rate, prize money, hand history data analysis
- **🔍 Historical Query** - Support detailed query and review of showdown history
- **⚡ State Recovery** - Automatic state recovery after unexpected game interruption

### 🛠️ Technical Architecture

#### Backend Technology Stack
- **🐍 Python 3.8+** - Core development language
- **🌶️ Flask** - Web application framework
- **🔌 Flask-SocketIO** - Real-time communication
- **🗄️ SQLite** - Data storage
- **🎯 Self-developed Game Engine** - Texas Hold'em core logic

#### Frontend Technology Stack
- **🌐 HTML5 + CSS3** - Modern web standards
- **⚡ JavaScript ES6+** - Interactive logic
- **🎨 Tailwind CSS** - Modern UI framework
- **🔌 Socket.IO** - Real-time communication client
- **🎵 Web Audio API** - Audio playback control

### 🚀 Quick Start

#### Requirements
- **Python 3.8+**
- **Modern Browser** (Chrome 80+, Firefox 75+, Edge 80+, Safari 13+)

#### Installation Steps

1. **Clone the project**
```bash
git clone https://github.com/stars1210JasonHe/texas-holdem-poker.git
cd texas-holdem-poker
```

2. **Create virtual environment**
```bash
python -m venv poker_env

# Windows
poker_env\Scripts\activate

# macOS/Linux  
source poker_env/bin/activate
```

3. **Install dependencies**
```bash
pip install -r requirements.txt
```

4. **Start service**
```bash
python app.py
```

5. **Start gaming**
```
Visit in browser: http://localhost:8888
```

### 🎮 Game Guide

#### Basic Operations
- **♠️ Check** - No bet, pass action to next player
- **💰 Call** - Match the current bet amount
- **📈 Raise/Bet** - Increase the bet amount
- **🗑️ Fold** - Give up current hand
- **🎯 All-in** - Bet all remaining chips

#### 🎵 Music Experience
- **🏠 Lobby Music** - Relaxing and soothing background music
- **🎲 Game Table Music** - Focused and calm game soundtrack
- **⚡ Tense Moments** - Exciting music when it's your turn or during big bets

#### AI Robot Levels
- **🟢 Beginner** - Conservative playstyle, suitable for beginners
- **🟡 Intermediate** - Balanced playstyle with some skills
- **🔴 Advanced** - Aggressive playstyle, good at bluffing

#### Variants
Chosen when creating a room:
- **Texas Hold'em**: 52 cards, small + big blind; unchanged from the original engine. The proportional-betting
  option (game_mode=ante) is a Hold'em-only option, not a variant.
- **Short Deck (6+)**: 36 cards (6 to A). A-6-7-8-9 is a straight (9-high, ace low); there is no A-2-3-4-5.
  Flush beats full house. **Trips beat a straight** (the default, as on some online "6+" sites; one switch,
  `Variant.SHORT_DECK.with_options(straight_beats_trips=True)`, gives straight over trips, the order used by
  the Triton series and the classic one).
  Forced bets: **every player antes and the button posts a button blind**. The room's
  "small blind" field is the ante and its "big blind" field the button blind. Pre-flop action starts left of the
  button and the button acts last (it has the option); post-flop also starts left of the button.
  Minimum bet/raise = the button blind. The hand-analysis panel is Hold'em only (off in Short Deck and PLO rooms).
- **Pot-Limit Omaha (PLO)**: 52 cards, **4 hole cards** each; a hand is **exactly 2 hole cards + exactly 3 board
  cards** (four hearts on the board and one heart in your hand is not a flush). Small + big blind as in Hold'em.
  **Pot limit**: the largest raise is to current bet + (pot + amount to call), e.g. pot 100 facing a bet of 50 ->
  raise to at most 250; an opening bet is at most the pot. Minimum bet/raise rules are unchanged. A human
  over-limit bet is rejected with the limit in the message; a bot's is executed at the limit. With a stack above the
  limit, ALL-IN means a raise to the limit (the button reads "Pot $X"); below it, it is a real all-in. The bet
  slider/input max comes from the server (`max_raise_to`). The hand-analysis panel is off in PLO rooms.
- Bots compute equity with the room's variant (Short Deck: 36-card deck, Short Deck ranking; PLO: the 2 + 3 equity
  in `poker_engine/omaha.py`). Their betting thresholds are the Hold'em ones (not re-tuned per variant).
#### 🆚 Heads-up tables and 🏆 tournaments (sit-and-go)
- **Heads-up**: in the create-room form pick **Heads-up (2 players)** as max players and add one bot. The engine applies heads-up rules: the button posts the small blind and acts first preflop, the big blind acts first after the flop.
- **Tournament**: tick **🏆 Tournament (single-table Sit & Go)** in the create-room form. Rule choices:
  - Everyone starts with the same stack (= initial chips), set when the first hand is dealt; no new entries (bots included) once it has started.
  - **Blind levels rise by hand count, not wall-clock time**: every N hands ("Hands per level", default 10). The blind schedule can be typed in the form (e.g. `10/20, 15/30, 20/40`); left empty, the default starts at the room's small/big blind with multipliers 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128; after the last level the last level stays.
  - Tournaments use the blinds structure only; they cannot be combined with the proportional ("ante") mode.
  - A player with 0 chips is eliminated (no longer dealt in); finishing order = bust order, the last player left is 1st. **Several players busting in the same hand: whoever started that hand with more chips finishes higher**; equal starting stacks: the earlier seat finishes higher (a simplification; real tournaments would tie them).
  - When two players remain, heads-up blind rules apply automatically (the engine decides by the number of seated players).
  - A player who leaves the table while holding chips is eliminated (the chips leave with them): at once if they leave between hands, when the hand is settled if they leave during a hand. If that leaves one player with chips, the tournament ends at once with that player 1st.
  - Payouts are percentages of a notional prize pool, no money moves: 2 entrants 100%; 3 or more 50/30/20.
  - Final standings (1st, 2nd, 3rd, ...) are shown when it ends; "Play Again" starts a new tournament.
  - **Server restarts**: after every settled hand the seats' chips and the tournament state are written to the database (a checkpoint). After a restart the room is still a tournament, restored to the state **at the end of the last settled hand**:
    - Restored: starting stack, blind schedule, hands per level; hands played (so the current level and the next hand's blinds are unchanged); entrants, finishing order (with the hand each player busted), the winner if it had finished; every seat's chips and position (busted players stay seated as observers, bots keep their level); the dealer button (the next hand moves it on as usual).
    - Not restored: **the hand in progress at the restart is void** — hole cards, board, pot and bets are dropped, chips go back to the end of the previous hand, and the re-dealt hand has the same hand number and blinds. Next-round votes are not restored. Human players count as disconnected until they rejoin the room: not dealt in, and not eliminated.
    - Cash tables' seat chips are checkpointed the same way, so they no longer reset to the initial stack after a restart.
    - An existing database is migrated in place (a `tournament_state` column is added to `tables`); there is no need to delete it.

### 🔧 Advanced Configuration

#### Game Room Settings
```python
DEFAULT_SETTINGS = {
    'small_blind': 10,      # Small blind
    'big_blind': 20,        # Big blind
    'initial_chips': 1000,  # Initial chips
    'max_players': 9,       # Maximum players
    'auto_start_delay': 3   # Auto start delay (seconds)
}
```

#### Music File Configuration
```bash
# Music file paths (static/audio/)
lobby-music.mp3    # Lobby background music
table-music.mp3    # Game table music
action-music.mp3   # Tense moment music
```

### 🚀 Deployment Guide

#### Development Environment
```bash
# Start development server
python app.py

# Enable debug mode
export FLASK_ENV=development
python app.py
```

#### Production Environment

##### Using Gunicorn + Nginx
```bash
# Install Gunicorn
pip install gunicorn

# Start service
gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:5000 app:app
```

##### Nginx Configuration Example
```nginx
server {
    listen 80;
    server_name your-domain.com;
    
    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
    
    location /socket.io/ {
        proxy_pass http://127.0.0.1:5000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

### ⚠️ Known limitations

- **Identity is the nickname only**: there are no accounts or passwords. Logging in with an online player's
  nickname takes over their session. Fine among friends or on a LAN; not for a public server open to strangers.
- **Humans who never return after a restart**: after a server restart humans come back as disconnected (not dealt
  in, not eliminated) with no timeout. If such a player and one other are the last two with chips, a tournament
  stalls.
- **Threading mode** (`POKER_ASYNC_MODE=threading`): two simultaneous actions from the same player can both pass
  the turn check. The default eventlet mode does not switch tasks between the check and the change, so by reading
  the code it is not affected (not tested).
- **Chips follow the player between rooms**: leaving one room and joining another keeps the chip count; it is
  reset to the new room's starting stack only when it is 0.
- **Disconnected all-in players** are removed only after the hand is settled, but the wait is capped at 10 minutes.
- **An error during settlement** can leave a table stuck in its current stage; voting and restart cannot recover
  it, a server restart is needed (by reading the code, not reproduced).

### 🤝 Contributing

#### How to Contribute
1. **Fork the project** to your GitHub account
2. **Create branch** `git checkout -b feature/your-feature`
3. **Commit changes** `git commit -m 'Add some feature'`
4. **Push branch** `git push origin feature/your-feature`
5. **Submit Pull Request**

#### Code Standards
- **Python**: Follow PEP 8 code standards
- **JavaScript**: Use ESLint code checking
- **Commit Messages**: Use conventional commit format
- **Documentation**: Update related documentation and comments

### 📄 License

This project is based on the [MIT License](LICENSE) open source license.

### 📞 Contact

- **Project Homepage**: [GitHub Repository](https://github.com/stars1210JasonHe/texas-holdem-poker)
- **Issue Feedback**: [GitHub Issues](https://github.com/stars1210JasonHe/texas-holdem-poker/issues)
- **Feature Suggestions**: [GitHub Discussions](https://github.com/stars1210JasonHe/texas-holdem-poker/discussions)

---

## 🌟 Star History

如果这个项目对您有帮助，请考虑给我们一个 ⭐ Star！

If this project helps you, please consider giving us a ⭐ Star!

[![Star History Chart](https://api.star-history.com/svg?repos=stars1210JasonHe/texas-holdem-poker&type=Date)](https://star-history.com/#stars1210JasonHe/texas-holdem-poker&Date)

---

<div align="center">

**🃏 享受德州扑克的乐趣，体验智能游戏的魅力！ 🃏**

**🃏 Enjoy the fun of Texas Hold'em and experience the charm of intelligent gaming! 🃏**

Made with ❤️ by [Jason He](https://github.com/stars1210JasonHe)

</div>
