# 更新日志 / Changelog

本文件记录 Fork 仓库 [JFRedist/texas-holdem-poker](https://github.com/JFRedist/texas-holdem-poker) 相对上游 [stars1210JasonHe/texas-holdem-poker](https://github.com/stars1210JasonHe/texas-holdem-poker) 的改动。

This file records the changes made in this fork relative to the upstream repository.

---

## 2026-12-22 — 手机牌桌重排；公网服务器设置 / Phone table layout; settings for a public server

- 手机浏览器的页面比屏幕矮（393x671 左右），座位曾盖住公共牌。座位牌改为两行、标题栏省一行、提示条移到标题处、“下一轮”投票条放到底部；下注金额行改在操作栏里，不再挡住自己的手牌。 A phone browser's page is shorter than the screen (about 393x671) and seats covered the board. Seat plates are two lines, the title bar is one line shorter, notices use the title's place, the next-round vote sits at the bottom, and the bet amount row opens inside the action bar instead of over the player's own cards.
- `tests/test_browser_layout.py`：新增 `test_phone_sweep`（9 种页面大小 x 2-9 个座位 x 打牌/投票）。 New `test_phone_sweep` (9 page sizes x 2-9 seats x play/vote).
- 修复：服务端拒绝一个动作（例如加注低于最小值）时没有任何回应，而页面已收起按钮，牌桌从此停住。现在会还回行动权并说明原因；页面也会先检查金额。 Fix: a refused action (a raise below the minimum, say) got no answer while the page had already hidden its buttons, so the table stopped for good. The turn is now given back with the reason, and the page checks the amount first. Test: `tests/test_refused_action.py`.
- 修复：第二个人坐下时，已在桌上的人的页面会丢掉牌桌状态、看不到新来的人（从第一版起就有）；有人离开时其他人的页面不再整页刷新。 Fix: when a second person sat down, the pages of those already seated lost their table state and never showed the newcomer (since the first version); when someone leaves, the others' pages no longer reload. Test: `tests/test_browser_people.py` (three people, each in their own browser).
- 选座窗口重做（居中、大按钮、已占座位写上名字）；创建房间时选中的玩法会高亮，iPhone 上的下拉框不再是白底白字。 The seat window is a proper dialog (large buttons, taken seats show the name); in the create-room form the chosen game is highlighted and drop-downs are readable on an iPhone.
- 修复断线重连：连接断开或服务器重启后，页面会自动回到牌桌（以前重新注册后没有重新入桌，页面停住不动），并一直重试而不是三次后放弃；行牌中途掉线的人在宽限期内（`POKER_RECONNECT_GRACE`，默认 30 秒）仍在这一手里，牌桌等他，座位显示「断线」，以前会立刻判对手赢或谁都没法行动。 Fix reconnecting: after a lost connection or a server restart the page rejoins its table by itself (it used to register again but never rejoin, so it stood still) and keeps retrying instead of giving up after three attempts; a player who drops out mid-hand stays in the hand during the grace period and is shown as disconnected, where before the opponent won at once or nobody was to act.
- 手机横屏和小屏手机（375x553）有自己的布局：自己的牌、公共牌、所有座位和按钮都在一屏内。 Phones held sideways and small phones (375x553) have their own layout: my cards, the board, every seat and the buttons on one screen.
- 新设置 `POKER_MAX_TABLES`、`POKER_TRUSTED_PROXIES`（默认 0，行为不变）。 New settings `POKER_MAX_TABLES` and `POKER_TRUSTED_PROXIES` (default 0, behaviour unchanged).

## 2026-12-16 — 专家机器人河牌求解：按对手翻前观察频率构建范围（默认关闭） / EXPERT river solve: opponent ranges from observed preflop frequencies (off by default)

按 `docs/bots_expert/EXPECTED_FREQ_RANGE.md` 的预注册实现。默认值不变；不使用新选项时行为不变（golden master 与设置关闭时的对局摘要不变）。 Implements the pre-registration in `docs/bots_expert/EXPECTED_FREQ_RANGE.md`. No default changes; with the new options unused, behaviour is unchanged (golden master and setting-off hand digests unchanged).

### 新增 / Added
- `poker_engine/freq_ranges.py`：主角统计每个对手在 6 人桌图表“面对一次开池”节点上的翻前行动（弃牌/跟注/加注，以及该节点图表的跟注、加注比例）；z 检验门槛（n >= 8 且 |z| > 2）通过时，对手在“跟注了主角的一次开池”路线上的范围改为按观察频率构建的区间范围（按对一手随机牌的翻前胜率排序，下限 0.02），否则保持图表范围。 `poker_engine/freq_ranges.py`: the hero counts each opponent's preflop actions at 6-max chart nodes facing one open (fold / call / raise, with the chart's call and raise shares at that node); when the z gate passes (n >= 8 and |z| > 2), the opponent's range on the "called the hero's open" line becomes a band built from the observed frequencies (classes ranked by preflop equity against one random hand, floor 0.02); otherwise the chart range is kept.
- 设置 / setting: `POKER_EXPERT_RIVER_RANGES=freq`（默认仍为 chart / default still chart）；测试台选项 / bench options `expert/ranges=freq`、`expert/ranges=oracle`（诊断用：对手范围取中级机器人自身的翻前跟注规则，仅限中级机器人对手场 / a diagnostic: the opponent's range from INTERMEDIATE's own preflop call rule, intermediate field only），`--sample-check`；`--range-fit` 记录 freq / oracle 范围的吻合度与触底率 / also records the fit and floor hit of the freq and oracle ranges.
- 牌桌在通知机器人对手行动时附带本手行动记录、参与者与大盲（只读）。 The table's opponent-action report to bots also carries this hand's log, the players dealt in and the big blind (read only).

### 结果 / Results
- 结果见 `docs/bots_expert/RESULTS_FREQ_RANGE.md`：按预注册规则为结论 4，“正确的翻前范围也挽回不了损失”。freq 在专家对手场通过门槛 1，在中级机器人对手场未通过门槛 2（50 bb -9.08 [-12.91, -5.26]，100 bb -3.49 [-10.27, +3.29]）；相对图表范围的改进（F-M）与 oracle 上限（O-M）在两种筹码深度均未达到（O-M 50 bb -2.00 [-3.78, -0.23]）。新范围对对手实际手牌的吻合度明显更好（m：图表 0.77，freq 0.58，oracle 0.50），但没有转化为收益。全部对照成立。不改默认值；范围方向的工作停止，下一步是求解策略本身。 Results in `docs/bots_expert/RESULTS_FREQ_RANGE.md`: as written, outcome 4, "a correct preflop range does not recover the loss". T-freq passes bar 1 against the EXPERT field and fails bar 2 against the INTERMEDIATE field (50 bb -9.08 [-12.91, -5.26], 100 bb -3.49 [-10.27, +3.29]); neither the improvement over the chart range (F-M) nor the oracle ceiling (O-M) is met at either depth (O-M at 50 bb -2.00 [-3.78, -0.23]). The new ranges fit the opponent's actual hand much better (m: chart 0.77, freq 0.58, oracle 0.50), and the better fit did not turn into money. All controls hold. No default changes; range work stops, and the next step is the solve's strategy.

## 2026-12-16 — 诊断：河牌求解假设的对手范围与对手实际手牌的吻合度 / Diagnosis: how well the river solve's assumed opponent range fits the opponent's actual hand

按 `docs/bots_expert/EXPECTED_RANGE_FIT.md` 的预注册测量，结果见 `docs/bots_expert/RESULTS_RANGE_FIT.md`。只读测量，不改变任何打法与默认值（golden master 与设置关闭时的对局摘要不变）。 Measures the pre-registration in `docs/bots_expert/EXPECTED_RANGE_FIT.md`; results in `docs/bots_expert/RESULTS_RANGE_FIT.md`. Read-only: no play and no default changes (golden master and setting-off hand digests unchanged).

### 新增 / Added
- `river_solver.observers`：求解成功后通知的只读观察者（默认为空；其异常只计数，不影响打法）。 Read-only observers notified after a solved river decision (empty by default; their exceptions are counted and never reach play).
- `tests/range_fit.py` 与测试台选项 `--range-fit`（6 人桌）：记录对手实际手牌在求解所用范围中的位置（miss、尾部质量 m、信息量）。 `tests/range_fit.py` and the bench option `--range-fit` (6 seats): where the opponent's actual hand sits in the range the solve used (miss, tail mass m, information).

### 结果 / Results
- 专家对手场中范围校准良好（miss 0，m ≈ 0.50）；中级机器人场中 24-26% 的实际手牌不在范围内，其余位置偏低（图表 m 0.75，收窄 0.79-0.81）。失配几乎全部出现在中级机器人跟注主角开池的底池中。 Against EXPERT opponents the ranges are calibrated (miss 0, m ≈ 0.50); against INTERMEDIATE opponents 24-26% of actual hands are outside the range and the rest sit low in it (chart m 0.75, narrowed 0.79-0.81). Nearly all of the misfit is in pots where the intermediate called the hero's open.
- 按预注册规则两种范围的结论均为“范围失配解释门槛 2 的失败”，但需注意两点：图表的收益关联只在合并两种筹码深度后成立（50 bb 单独无关联）；收窄范围在专家场（范围吻合）中也出现类似关联。不改默认值，不开始修复，修复设计交由项目负责人决定。 As written, both range types give "range mismatch explains bar 2", with two caveats: the chart gain link holds only with both depths pooled (none at 50 bb alone), and narrow shows a similar link in the expert field, where its ranges fit. No default changes and no fix; the fix design goes to the project owner.

## 2026-12-16 — 专家机器人：6 人桌河牌只剩两人时的河牌求解（默认关闭） / EXPERT: river solve in 6-max hands that are heads-up on the river (off by default)

按 `docs/bots_expert/EXPECTED_MULTIWAY.md` 的预注册实现并验收，结果见 `docs/bots_expert/RESULTS_MULTIWAY.md`。 Implements and tests the pre-registration in `docs/bots_expert/EXPECTED_MULTIWAY.md`; results in `docs/bots_expert/RESULTS_MULTIWAY.md`.

### 新增 / Added
- 6 人桌翻前图表（25/50/100 bb）放在 `poker_engine/data/6max/`，仅在 `POKER_EXPERT_6MAX=1` 时读取（默认 0）；测试台选项 `expert/sixmax=1`。 6-max preflop charts (25/50/100 bb) in `poker_engine/data/6max/`, read only with `POKER_EXPERT_6MAX=1` (default 0); bench option `expert/sixmax=1`.
- 设置开启且河牌求解开启时，6 人桌发牌、河牌恰好两名玩家在局的手牌也做河牌求解：范围取自双方座位与实际翻前路线的 6 人桌图表，底池含弃牌玩家的死钱。求解器只支持两人：河牌三人及以上在局时从不求解（计入 `river_multiway`，由高级机器人决策）。 With the setting and the river solve on, hands dealt to six players with exactly two live players on the river are also solved: ranges from the 6-max chart for each player's seat and preflop line, pot including the folded players' dead money. The solver is two-player only: a river with three or more live players is never solved (counted as `river_multiway`, played by ADVANCED).
- 收窄（`POKER_EXPERT_RIVER_RANGES=narrow`，默认 chart）支持 6 人桌座位与死钱。测试台新增 `--seats 6` 配对重放模式（含配对检查 `pairing_mismatches`）。 Narrowing (`POKER_EXPERT_RIVER_RANGES=narrow`, default chart) handles 6-max seats and dead money. The bench gains a `--seats 6` paired-replay mode with a pairing check (`pairing_mismatches`).
- 设置关闭时行为不变（golden master 不变；带专家机器人的定种子对局与预注册提交逐手相同）。 With the setting off, behaviour is unchanged (golden master unchanged; seeded EXPERT hands identical to the pre-registration commit).

### 验收 / Acceptance
- 两种处理都通过门槛 1（专家对手场），都未通过门槛 2（中级机器人场）：图表范围 M-50i -9.5 [-13.2, -5.9]、M-100i -10.1 [-16.7, -3.4]；收窄范围 N-50i -2.6 [-7.2, +2.0]、N-100i +4.0 [-4.5, +12.5]。按预注册两者都不推荐，默认值不变。 Both treatments pass bar 1 (field of EXPERT bots) and fail bar 2 (field of INTERMEDIATE bots): chart ranges M-50i -9.5 [-13.2, -5.9], M-100i -10.1 [-16.7, -3.4]; narrowed ranges N-50i -2.6 [-7.2, +2.0], N-100i +4.0 [-4.5, +12.5]. As pre-registered, neither is recommended; no default changes.
- 对照有效：C-board -23.4 [-28.2, -18.7]（低于 0），四次运行的配对不一致数均为 0。 Controls held: C-board -23.4 [-28.2, -18.7] (below 0); 0 pairing mismatches in all four runs.

## 2026-12-15 — 专家机器人河牌求解：按翻牌/转牌行动收窄范围（默认关闭） / EXPERT river solve: ranges narrowed by the flop and turn actions (off by default)

按 `docs/bots_expert/EXPECTED_RANGE.md` 的预注册实现并验收，结果见 `docs/bots_expert/RESULTS_RANGE.md`。 Implements and tests the pre-registration in `docs/bots_expert/EXPECTED_RANGE.md`; results in `docs/bots_expert/RESULTS_RANGE.md`.

### 新增 / Added
- `poker_engine/river_ranges.py`：河牌求解前，用双方翻牌、转牌的实际行动（按高级机器人的翻牌/转牌规则与 `bot_thresholds.json` 的阈值计算似然）逐手组合调整范围权重。 Before the river solve, every combo's weight is multiplied by the likelihood of its owner's flop and turn actions under ADVANCED's flop/turn rule (thresholds from `bot_thresholds.json`).
- 设置 / settings: `POKER_EXPERT_RIVER_RANGES=chart|narrow`（默认 chart / default chart），`POKER_RANGE_FLOOR`（默认 0.02）；测试台选项 / bench option `expert/ranges=chart|narrow|scrambled`。
- 机器人也统计自己的行动（与对手统计相同），供收窄使用；不改变任何策略（golden master 不变）。 A bot also keeps its own opponent-style counts (used by the narrowing; no strategy change, golden master unchanged).

### 验收 / Acceptance
- 两条预注册门槛均通过（N-50 +25.3 [+18.6, +32.1]，N-100 +59.6 [+48.7, +70.6]，O-50 +31.3 [+24.5, +38.2]，O-100 +96.4 [+84.0, +108.7]），但这些都是专家对专家：对手的翻牌/转牌打法正是模型假设的打法。对中级机器人（探索性、非门槛）收窄相对图表范围的收益为 +2.8 [-10.3, +15.8]，与 0 无法区分。 Both pre-registered bars pass, but every arm is expert vs expert, i.e. the opponent plays exactly the model the narrowing assumes. Against intermediate (exploratory, outside the bars) the gain over the chart ranges was +2.8 [-10.3, +15.8], not distinguishable from 0.
- 因此默认值不变（河牌求解默认关闭，范围默认 chart），是否默认开启交由项目负责人决定。 The defaults are therefore unchanged (river solve off, ranges chart); whether to turn it on by default is left to the project owner.
- 负对照 C-range（在错误的翻牌/转牌上收窄）未低于 0：+4.6 [-1.8, +11.1]。 The C-range negative control (narrowing on a wrong flop/turn) did not come out below 0: +4.6 [-1.8, +11.1].

## 2026-12-15 — 牌型分析面板：精确摊牌胜率与 outs / Exact showdown equity and outs on the analysis panel

按 `docs/EXPECTED_EQUITY.md` 的预注册实现（只改面板，机器人不变）。 Implements the pre-registration in `docs/EXPECTED_EQUITY.md` (panel only; bots unchanged).

### 新增 / Added
- **精确摊牌胜率**（德州、短牌；翻牌/转牌/河牌）：枚举对手所有可能底牌 × 所有剩余公共牌，显示胜率与赢/平/输。在 Web Worker 里计算（`static/js/hand_analysis.js` 自身作为 Worker 运行），不阻塞界面。
  **Exact showdown equity** (Hold'em and Short Deck; flop, turn, river): every opponent hole hand x every remaining board, shown as equity plus win / tie / lose. Computed in a Web Worker (`static/js/hand_analysis.js` runs itself as one), off the main thread.
- **Outs**（翻牌、转牌）：对当前领先我的每一手对手牌，数下一张牌里让我追平或反超的张数，显示平均张数与下一张命中概率（"N outs, X% next card"）。
  **Outs** (flop, turn): over the opponent hands that beat me now, the next cards that put me ahead or tied, shown as the average count and the next-card probability ("N outs, X% next card").
- **翻牌前**（德州）：169 类手牌对一手随机牌的精确胜率，查表 `static/js/preflop_equity_nlhe.js`，由 `tools/gen_preflop_equity.js` 一次性穷举生成（全部 2,598,960 种公共牌）。
  **Preflop** (Hold'em): the exact equity of each of the 169 hand classes vs one random hand, from `static/js/preflop_equity_nlhe.js`, generated once by exhaustive enumeration with `tools/gen_preflop_equity.js` (all 2,598,960 boards).
- 奥马哈：面板保持原样，并注明不计算精确摊牌胜率（枚举量过大）。 Omaha: the panel is unchanged, with a note that exact showdown equity is not computed (too large to enumerate).
- 面板原有的"当前公共牌下对手枚举"改用同一个快速评估器（德州、短牌），结果不变。 The panel's existing current-board opponent enumeration uses the same fast evaluator (Hold'em, Short Deck); results unchanged.

### 测试 / Tests
- `tests/test_equity_panel.py`（+ `tests/equity_ref.py`）：300 个固定种子局面（翻牌/转牌/河牌各 100；德州 200、短牌 100）与引擎评估器的 Python 穷举逐一比对赢/平/输与 outs；河牌另与结算评估器比对；两个故意改错牌型顺序的对照必须变红；已知答案（手数的河牌、9 张干净 outs 对超对 = 9/44）；翻牌前表与 `tools/data/hu_allin_equity_169.json` 精确相等。
  300 seeded spots against a Python exact enumeration with the engine's evaluators (win / tie / lose and outs); river spots also against the settlement evaluators; two broken-order controls must fail; known answers; the preflop table equals the exact 169 x 169 matrix.
- 预注册的"每项与 `preflop_equity`（6000 次蒙特卡洛）相差不超过 1 个百分点"未通过：169 项中 20 项超出（最大 1.86 pp），原因是参照值本身的抽样误差。 The pre-registered "each entry within 1 pp of `preflop_equity`" check fails: 20 of 169 entries are further off (max 1.86 pp); that reference is a 6,000-sample Monte Carlo.
- `tests/test_equity_speed.py`：无头 Chromium 中的耗时与主线程长任务。 Timing and main-thread long tasks in headless Chromium.
- `tests/test_browser_analysis_panel.py`：真实牌桌（短牌、奥马哈、德州）上核对显示的胜率与 outs。 Real tables (Short Deck, PLO, Hold'em): the shown equity and outs are checked.

## 2026-12-14 — 锦标赛重启恢复 / Tournaments survive a server restart

### 新增 / Added
- **锦标赛在服务器重启后仍是锦标赛**：每手牌结算后，把各座位筹码与锦标赛状态（`Tournament.to_state()` + 庄家位置）在同一个事务里写入数据库；重启后从大厅列表或进入房间重新加载时恢复盲注表、每级手数、已打手数（当前级别）、参赛者、淘汰顺序、冠军、座位筹码与庄家。重启时正在进行的那一手作废（筹码回到上一手结束时）。详见 README「服务器重启」。
  **Tournaments survive a server restart**: after every settled hand the seats' chips and the tournament state (`Tournament.to_state()` + the dealer) are written in one transaction; a reloaded room (lobby list or joining) gets back its schedule, hands per level, hands played (current level), entrants, finishing order, winner, seat chips and dealer. The hand in progress at the restart is void (chips go back to the end of the previous hand). See README "Server restarts".
- 数据库迁移：`tables` 表增加 `tournament_state` 列，旧库在启动时自动加列，不需要删除。 Database migration: a `tournament_state` column is added to `tables` in place.
- 普通牌桌的座位筹码也按同一检查点保存（此前 `table_players.chips` 从不更新，重启后筹码回到初始值）。 Cash tables' seat chips are checkpointed too (`table_players.chips` used to be written only on join, so a restart reset every stack).

### 修复 / Fixed
- **离桌后只剩一名玩家时锦标赛不结束**：两手之间有人离桌（离开按钮或断线超时移除），立即记为淘汰；只剩一名有筹码的玩家时锦标赛结束（此人第 1 名）并发出 `game_over`。
  **A tournament left with one player never finished**: a departure between hands (Leave button or the delayed removal after a disconnect) is now recorded at once; if one player with chips is left, the tournament ends with that player 1st and `game_over` is sent.
- **牌局进行中有人离桌，牌局可能卡住**：离桌后不推进流程，只剩一人时这手牌是否结算取决于后台机器人处理是否碰巧再跑一次。现在离桌后立即推进流程（普通牌桌同样受益）。
  **A hand could freeze when a player left mid-hand**: nothing drove the game flow after the departure, so whether a hand left with one player got settled depended on a background bot pass happening to run again. The flow is now driven right after the departure (cash tables too).

### 测试 / Tests
- `tests/test_tournament_restart.py`（+ `socket_restart.py`）：三个进程共用一个 SQLite 文件——打到升级且有人出局后在下一手中途退出，再分别经大厅列表和进入房间两条路径重新加载，核对锦标赛状态，并在重载后再打一手（盲注级别、发牌对象、庄家轮转、筹码守恒）。
- `tests/test_tournament_leave.py`（+ `socket_leave.py`）：两名真人、一人离开/断线 → 结束；有机器人时只剩两人 → 不结束；牌局中离开 → 结算并结束。
- `tests/test_db_migration.py`：旧结构数据库（无 `variant`、以及 3b3cc50 的有 `variant` 无 `tournament_state`）原地迁移，数据不变。
- `tests/test_tournament_state.py`：`to_state`/`from_state` 往返，以及损坏状态被拒绝。
- `tests/test_game_over.py` 固定随机种子（此前偶尔 30 手内分不出胜负）。 Seeded (it occasionally hit its 30-hand limit).

## 2026-12-14 (stars1210JasonHe, merged back from the fork)

The fork's changes above are merged into the original repository (a real merge; every commit keeps its author).

### 修复 / Fixed
- **加注后的行动顺序**：有人下注或加注后，行动权按顺时针交给下注者之后第一位仍需行动的玩家（此前每次从本街首位重新扫描，会把行动权交给更早的座位）。
  **Action order after a bet or raise**: action now moves clockwise from the player who acted last (it used to restart from the street's first seat, giving the turn to an earlier seat).
- `POKER_DEBUG` 默认关闭；`SECRET_KEY` 从环境变量读取，不再写死在代码里。
  `POKER_DEBUG` defaults to off; `SECRET_KEY` comes from the environment instead of a hard-coded string.

### 规则说明 / Rule choices
- 平分底池的零头：从庄家左手第一位赢家开始，每人一枚。 Odd chips: one each, to the winners starting left of the button.
- 庄家位：简化的移动庄家。庄家移到下一位有筹码的座位，其后两位有筹码的玩家交盲注。 Dead button: simplified moving button; the button moves to the next seat with chips and the next two live seats post the blinds.

### 测试 / Tests
- 测试失败时退出码非 0（此前只打印 FAIL），`pytest` 在独立进程中运行各测试脚本。 Failing checks now fail the run; `pytest` runs each check script in its own process.
- 新增安全回归、行动顺序、机器人胜率（以 PokerKit 为参照）、NLHE 金样本（`tests/golden/`）以及带独立派彩复算的机器人对局门槛（`tests/gate1_bot_run.py`）。
  Added security regressions, action-order tests, bot-equity tests against PokerKit, an NLHE golden master (`tests/golden/`) and a bot-run gate that recomputes every payout independently (`tests/gate1_bot_run.py`).

## 2026-10-27

### 修复 / Fixed
- **全下被跟注后页面卡死**：只剩一名玩家有筹码时，服务端发出 `game_over` 后就停止，但前端没有处理该事件，也不再出现「下一轮」投票，页面没有任何可点的操作。一对一全下被跟注必然有一方输光，所以每次都会触发。
  - 现在弹出「游戏结束」窗口，显示最终排名，可选择「重新开始」（所有玩家筹码重置为初始值并立即开始新的一手）或「返回大厅」；刷新页面后弹窗仍会出现。
- 开始下一轮时不再把玩家状态写成字符串 `'playing'`（会把断线玩家拉回牌局，开局失败时还会导致状态读取报错）。

  **Freeze after an all-in is called**: when only one player had chips left the client ignored `game_over` and showed no action at all. A game-over dialog now shows the standings with Play Again / Back to Lobby.

### 测试 / Tests
- 新增 `tests/test_game_over.py`：一对一全下直到一方输光，验证 game_over 与重新开始。

## 2026-09-30

### 修复 / Fixed
- **按真实德州扑克规则结算**：
  - 筹码输光的玩家转为观战，不再发牌、不交盲注，也不能再赢得底池（此前 0 筹码玩家照常参与并可能赢下整个底池）。
  - 新增主池 / 边池：每名玩家只能赢取自己投入所对应的部分，短码全下不再赢走深码的全部投入；超出所有对手承受范围、无人跟注的筹码退还本人。
  - 牌力相同时平分底池，零头按庄家左手第一位开始分配（此前由一人独得）。
  - 其他人全下后，剩下的玩家仍需对欠注做出跟注或弃牌（此前会被直接跳过）；无人能再下注时自动发完公共牌摊牌。
  - 最小下注为一个大盲，最小加注为「当前下注 + 上一次加注幅度」；不足额的全下加注不重新开放加注。
  - 单挑局翻牌后改为大盲先行动；庄家按座位轮换到下一位有筹码的玩家。
  - 机器人的加注金额不再可能把全桌当前下注改小。
- **机器人重复行动**：同一牌桌同时只允许一个机器人处理流程，避免两个任务替同一个机器人行动（曾导致已全下的机器人被判弃牌）；手牌结束消息不再重复发送。
- 结算提示显示每位赢家的实际赢得金额。

  **Real Texas Hold'em settlement**: busted players sit out; side pots, split pots with odd-chip rule and uncalled-bet returns; the last active player must still respond to an all-in; minimum bet/raise rules; heads-up post-flop order. Bot processing is now serialized per table.

### AI / Bots
- **比牌与胜率**：新增快速 7 张牌评估器（`poker_engine/equity.py`），完整比较点数与踢脚（此前只比牌型大类，一对 2 与一对 A 算平局）；高级机器人一次决策由约 2 秒降到约 0.05 秒。胜率计算接口改为真实模拟。
- **加注金额**：机器人统一按「加注到」的总额下注，不低于最小加注；机器人拿到真实位置、需跟注额、含全下者的对手数等信息（此前位置恒为 middle）。
- **德州扑克之神**：用看到的全部底牌（含已全下的对手，弃牌者的牌作死牌）精确计算胜率后决策，不再在同牌型时误判领先、不再扔掉胜率足够的听牌；日志不再打印他人底牌。
- **翻牌前评分**：改用真实胜率（此前 AKs 高于 AA、QJs 与 KK 同分）；中级改为「胜率比底池赔率决定跟注，牌力决定加注」。
- **高级机器人**：接通对手建模（入池率、翻牌前加注率、激进程度），面对下注按对手风格修正胜率；按位置开池；诈唬频率按下注尺度与对手弃牌倾向计算，不再把跟注全下当诈唬；筹码越深边缘跟注越谨慎。

  **Bots**: fast and correct hand evaluation, raise-to amounts and real position info, a Poker God that uses exact equity against the hands it sees, equity-based pre-flop ranking, and an advanced bot with working opponent modelling and sensible bluffing.

### 其他 / Chore
- 移除启动时和每小时对 `fix_database_issues.py` 的调用：该脚本已在上游删除，调用每次都失败并输出警告。

### 测试 / Tests
- 新增 `tests/test_table_rules.py`（规则场景 + 两千多手随机牌局的筹码守恒测试）、`tests/test_bot_games.py`（纯机器人对局）、`tests/test_equity.py`（评估器与胜率）、`tests/test_bot_strategy.py`（固定牌面决策），以及强度基准 `tests/bench_bot_strength.py`。

## 2026-09-29

### 新增 / Added
- **大厅可添加「德州扑克之神」**：创建房间时可直接添加能看到所有手牌的神级机器人（此前只能在牌桌内通过数字选择添加）。
  **Poker God bots in the lobby**: the create-room dialog can now add God-level bots.
- **内置合成音乐**：`static/audio/` 没有 mp3 时用 Web Audio API 实时生成大厅 / 牌桌 / 紧张三种背景音乐；自动播放被拦截时，首次点击页面即开始播放。
  **Built-in synthesized music**: plays when no mp3 files are present; starts on first click if autoplay is blocked.
- **运行模式可配置**：通过 `POKER_HOST` / `POKER_PORT` / `POKER_DEBUG` / `POKER_ASYNC_MODE` 环境变量设置监听地址、端口、debug 与异步模式；`threading` 模式不依赖 eventlet。
  **Configurable runtime**: host, port, debug and async mode via environment variables; `threading` mode works without eventlet.

### 变更 / Changed
- **牌型分析仅限人机练习**：牌桌上有 2 名及以上真人时，牌型分析面板关闭并显示提示；服务端胜率计算与记牌接口同样拒绝请求（此前胜率接口无任何权限校验）。
  **Hand analysis in bot practice only**: disabled with 2+ humans at the table, enforced server-side for the win-probability and card-tracking APIs as well.

### 修复 / Fixed
- **启动时打印的地址错误**：此前写死为上游作者的 `http://192.168.178.39:5000`；现在打印本机访问地址和自动检测到的局域网地址（排除 VPN 网段），并说明日志中的 `0.0.0.0` 不是访问地址。
  **Wrong startup address**: the hard-coded upstream address is replaced by the real localhost and detected LAN URLs.
- **音乐无法切换曲目**：`window.musicPlayer` 在播放器实例创建前就被赋值为 undefined，导致牌桌页所有切歌逻辑（轮到你行动、手牌结束、离开牌桌）从未生效。
  **Music never switched tracks**: `window.musicPlayer` was exported before the player existed.

### 文档 / Docs
- 重写 README（中英文对齐、补充项目结构与配置说明、修正与代码不符的内容），新增本 CHANGELOG。
  Rewrote the README and added this changelog.

## 2026-09-01

### 新增 / Added
- **中英文界面**：大厅右上角 🌐 按钮一键切换，主页 / 大厅 / 牌桌全局生效，语言偏好保存在 localStorage。
  **Bilingual UI**: one-click Chinese/English switch in the lobby, applied to home/lobby/table, preference saved in localStorage.

### 修复 / Fixed
- **游戏卡死**：补充处理阶段的机器人不再改变下注额（仅跟注补齐），避免已行动玩家突然欠注导致对局永久卡住；欠注时禁止过牌。
  **Game deadlock**: supplementary bot actions now only call to match instead of changing the bet; checking while owing chips is rejected.
- **机器人等级**：从数据库重建机器人时优先使用已保存的等级，昵称推断补全「至尊 / 无敌」等高级名字。
  **Bot level**: rebuilt bots use the stored level first; nickname fallback now recognises all advanced names.

## 2026-08-31

### 新增 / Added
- **牌型分析面板**：公共牌最佳牌型、我的当前牌型与单挑胜率、对手可能牌型分布（枚举全部组合）。
  **Hand analysis panel**: best board hand, your hand and heads-up equity, opponent hand distribution (full enumeration).
- **玩家信息增强**：每名玩家显示当前下注、本手累计投入，以及庄家 / 小盲 / 大盲徽章。
  **Player info**: current bet, total contribution this hand, and D / SB / BB badges.
- **房间解散**：创建者可在大厅一键解散房间，房间内玩家自动返回大厅。
  **Room dissolution**: the creator can dissolve a room; everyone is returned to the lobby.
- **投票状态恢复**：一局结束后刷新页面可恢复「开始下一轮」投票及自己的投票状态。
  **Vote recovery**: the "next round" vote survives a page refresh.
- **机器人思考节奏**：每个机器人决策间隔 1 秒并逐步广播行动。
  **Bot pacing**: each bot waits 1 s before acting, with per-step table updates.
- **下注金额滑块**：下注 / 加注输入框旁新增滑块，范围自动适配，与输入框双向联动。
  **Bet slider**: auto-ranged slider next to the bet/raise input, synced both ways.

### 修复 / Fixed
- **盲注轮换**：小盲 / 大盲随庄家轮换（单挑局庄家即小盲），行动顺序同步；修复第一局庄家与小盲重叠。
  **Blind rotation**: SB/BB follow the button (heads-up: dealer is SB) with matching action order.
- **徽章不显示**：修复庄家 / 小盲 / 大盲标记被重置或从未设置的问题。
  **Badges**: D / SB / BB flags are now set correctly.
- **断线重连**：断线后保留座位 30 秒；刷新 / 跳转页面不再被移出房间；满员房间的成员可直接重新进入。
  **Reconnect**: seats are kept for 30 s after a disconnect; members can re-enter full rooms.
- **服务器阻塞**：在启动时正确执行 `eventlet.monkey_patch()`，避免 `time.sleep` 阻塞所有连接。
  **Server blocking**: `eventlet.monkey_patch()` now runs before other imports.
- **音乐提示**：音乐文件缺失时静默运行，提示弹窗去重并支持「不再提示」。
  **Music prompt**: silent when audio files are missing; deduplicated prompt with "don't ask again".

### 其他 / Chore
- 将 `poker_env/` 虚拟环境、`node_modules/`、`test-results/` 移出版本控制。
  Removed the virtualenv, `node_modules/` and test artifacts from version control.
