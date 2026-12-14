import sys, io, contextlib, itertools, traceback
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')
import builtins
_real = sys.stdout
sys.stdout = io.StringIO()
def print(*a, **k):
    k["file"] = _real
    builtins.print(*a, **k)
repo = sys.argv[1]
sys.path.insert(0, repo)
from poker_engine.card import Card, Suit, Rank
from poker_engine.player import Player, PlayerAction, PlayerStatus
from poker_engine.table import Table, GameStage
from poker_engine.hand_evaluator import HandEvaluator as HE, HandRank

SU = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
RK = {str(n): r for n in range(2, 10) for r in Rank if r.numeric_value == n}
RK.update({'T': Rank.TEN, 'J': Rank.JACK, 'Q': Rank.QUEEN, 'K': Rank.KING, 'A': Rank.ACE})
def C(s): return Card(SU[s[1]], RK[s[0]])
def CS(s): return [C(x) for x in s.split()]

fails = 0
def check(name, got, exp):
    global fails
    ok = got == exp
    if not ok: fails += 1
    print(f"  [{'OK ' if ok else 'MISMATCH'}] {name}: got={got!r} expected={exp!r}")
    return ok

def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        return fn(*a, **k)

def cmp(h1, b1, h2, b2):
    return HE.compare_hands(HE.evaluate_hand(CS(h1), CS(b1)), HE.evaluate_hand(CS(h2), CS(b2)))

print(f"=== REPO {repo}")
print("--- 1. evaluator")
check("pair A vs pair 2", cmp("Ah Ad", "7c 8d 3s 4h 9c", "2h 2d", "7c 8d 3s 4h 9c"), 1)
check("same pair, kicker K vs Q", cmp("Ah Kd", "Ac 8d 3s 4h 9c", "As Qd", "Ac 8d 3s 4h 9c"), 1)
check("two pair high-then-low (AA22 vs KKQQ)", cmp("Ah 2d", "Ac 2s 9s 4h 7c", "Kh Qd", "Kc Qs 9s 4h 7c"), 1)
check("two pair same pairs, kicker J vs K (hand1 loses)", cmp("Jh Td", "Ac As 9s 9h 2c", "Kh Qd", "Ac As 9s 9h 2c"), -1)
check("full house trips first (333 22 vs 222 AA)", cmp("3h 3d", "3c 2s 2h 9d 5c", "Ah Ad", "2c 2s 2h 3d 5c"), 1)
check("straight flush > flush", cmp("9h 8h", "7h 6h 5h 2c 2d", "Ah Kh", "7h 6h 5h 2c 2d"), 1)
check("quads > full house", cmp("9h 9d", "9c 9s 2h 2c 2d", "Ah Ad", "9c 9s 2h 2c 2d"), 1)
check("wheel is a straight", HE.evaluate_hand(CS("Ah 2d"), CS("3c 4s 5h Kd 9c")), (HandRank.STRAIGHT, [5]))
check("6-high straight beats wheel", cmp("6h 2d", "3c 4s 5h Kd Ac", "Ah 9d", "2c 3s 4h 5d Kc"), 1)
check("A does not wrap (Q K A 2 3)", HE.evaluate_hand(CS("Qh Kd"), CS("Ac 2s 3h 9d 8c"))[0], HandRank.HIGH_CARD)
check("wheel straight flush", HE.evaluate_hand(CS("Ah 2h"), CS("3h 4h 5h Kd 9c")), (HandRank.STRAIGHT_FLUSH, [5]))
check("best 5 of 7 uses board (board straight, hole junk)", HE.evaluate_hand(CS("2h 2d"), CS("6c 7s 8h 9d Tc"))[0], HandRank.STRAIGHT)
check("exact tie (board plays) == 0", cmp("2h 3d", "Ah Kh Qh Jh Th", "4c 5d", "Ah Kh Qh Jh Th"), 0)
check("7 cards, 3 pairs picks best two + best kicker", HE.evaluate_hand(CS("Ah Ad"), CS("Kc Ks 5h 5d 9c")), (HandRank.TWO_PAIR, [14, 13, 9]))
check("flush uses top 5 of 6 suited", HE.evaluate_hand(CS("Ah 2h"), CS("Kh 9h 7h 4h Tc")), (HandRank.FLUSH, [14, 13, 9, 7, 4]))
# control: deliberately wrong expectation must report MISMATCH
print("  CONTROL (must say MISMATCH):")
before = fails
check("CONTROL pair 2 beats pair A (wrong)", cmp("Ah Ad", "7c 8d 3s 4h 9c", "2h 2d", "7c 8d 3s 4h 9c"), -1)
check("CONTROL wheel high is 14 (wrong)", HE.evaluate_hand(CS("Ah 2d"), CS("3c 4s 5h Kd 9c"))[1], [14])
print(f"  controls produced {fails-before} MISMATCH (expect 2)")
fails = before

# ---------------- table helpers
def mk(n, chips=1000, sb=10, bb=20, stacks=None, names=None):
    t = Table("t", "t", small_blind=sb, big_blind=bb, max_players=9, initial_chips=chips)
    ps = []
    for i in range(n):
        p = Player(f"p{i}", names[i] if names else f"P{i}", chips=(stacks[i] if stacks else chips))
        quiet(t.add_player, p); ps.append(p)
    return t, ps

def rig(t, holes, board):
    """holes: {nickname: 'Ah Ad'}; board: 'c1 .. c5'. deck pops from the end."""
    used = set()
    for p in t.players:
        if p.nickname in holes:
            p.hole_cards = CS(holes[p.nickname]); used |= {(c.suit, c.rank) for c in p.hole_cards}
    bd = CS(board); used |= {(c.suit, c.rank) for c in bd}
    rest = [c for c in t.deck.cards if (c.suit, c.rank) not in used]
    t.deck.cards = rest + list(reversed(bd))

def act(t, name, action, amt=0):
    cur = t.get_current_player()
    if cur is None or cur.nickname != name:
        return {'success': False, 'message': f'NOT-YOUR-TURN current={cur.nickname if cur else None}'}
    return quiet(t.process_player_action, cur.id, action, amt)

def settle(t):
    # as app would: keep nudging the flow until the hand ends (cap)
    for _ in range(12):
        if t.game_stage == GameStage.FINISHED: return True
        if t.get_current_player() is not None: return False
        r = quiet(t.process_game_flow)
        if t.game_stage == GameStage.FINISHED: return True
        if hasattr(t, '_force_advance_game_flow'):
            quiet(t._force_advance_game_flow)
    return t.game_stage == GameStage.FINISHED

print("--- 2/3. blinds, button, action order (hands 1..4, 4 players, 10/20)")
t, ps = mk(4, names=["A", "B", "C", "D"])
for h in range(1, 5):
    quiet(t.start_new_hand)
    bets = {p.nickname: p.current_bet for p in t.players}
    sb = [k for k, v in bets.items() if v == 10]; bb = [k for k, v in bets.items() if v == 20]
    btn = [p.nickname for p in t.players if p.is_dealer]
    first = t.get_current_player()
    print(f"  hand {h}: button={btn} SB={sb} BB={bb} first-to-act-preflop={first.nickname if first else None}")
    # everyone limps/calls to see flop order and BB option
    order = []
    for _ in range(12):
        cur = t.get_current_player()
        if cur is None or t.game_stage != GameStage.PRE_FLOP: break
        owe = t.current_bet - cur.current_bet
        order.append(cur.nickname)
        quiet(t.process_player_action, cur.id, PlayerAction.CALL if owe > 0 else PlayerAction.CHECK, 0)
    cur = t.get_current_player()
    print(f"     preflop act order={order} stage->{t.game_stage.value}; first postflop={cur.nickname if cur else None}")
    # fold everyone to finish quick
    for _ in range(10):
        cur = t.get_current_player()
        if cur is None: break
        quiet(t.process_player_action, cur.id, PlayerAction.FOLD, 0)
    settle(t)
    if t.game_stage != GameStage.FINISHED: t.game_stage = GameStage.FINISHED
    t.game_stage = GameStage.FINISHED
print("  expected (standard): hand1 btn=A SB=B BB=C UTG=D; hand2 btn=B SB=C BB=D UTG=A; etc; postflop first = SB (left of button)")

print("--- 2b. heads-up")
t, ps = mk(2, names=["A", "B"])
for h in range(1, 4):
    quiet(t.start_new_hand)
    bets = {p.nickname: p.current_bet for p in t.players}
    btn = [p.nickname for p in t.players if p.is_dealer]
    first = t.get_current_player()
    print(f"  hand {h}: button={btn} bets={bets} first-preflop={first.nickname if first else None}")
    quiet(t.process_player_action, first.id, PlayerAction.CALL, 0)
    cur = t.get_current_player()
    quiet(t.process_player_action, cur.id, PlayerAction.CHECK, 0)   # BB option
    print(f"     stage={t.game_stage.value} first-postflop={t.get_current_player().nickname if t.get_current_player() else None}")
    for _ in range(4):
        c = t.get_current_player()
        if c is None: break
        quiet(t.process_player_action, c.id, PlayerAction.FOLD, 0)
    t.game_stage = GameStage.FINISHED
print("  expected: button=SB acts first preflop and LAST postflop; button alternates")

print("--- 3b. BB option when limped (3 players)")
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand)
seq = []
for _ in range(8):
    cur = t.get_current_player()
    if cur is None or t.game_stage != GameStage.PRE_FLOP: break
    owe = t.current_bet - cur.current_bet
    seq.append((cur.nickname, 'owe=%d' % owe, 'bb' if cur.current_bet == 20 and owe == 0 else ''))
    quiet(t.process_player_action, cur.id, PlayerAction.CALL if owe > 0 else PlayerAction.CHECK, 0)
print("  sequence:", seq, "-> stage", t.game_stage.value)
bbopt = any(s[2] == 'bb' for s in seq)
check("BB gets an actionable option (acts with owe=0 while preflop)", bbopt, True)
check("CONTROL expect no BB option (wrong)", bbopt, False)
fails -= 1

print("--- 4. raise rules (3 players, 10/20)")
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand)
cur = t.get_current_player()
r = quiet(t.process_player_action, cur.id, PlayerAction.RAISE, 25)
print("  raise-to 25 over bb 20 (min raise-to is 40):", r.get('success'), r.get('message', ''))
check("under-min raise rejected", r.get('success'), False)
check("CONTROL: expecting acceptance of 25 (wrong)", r.get('success'), True); fails -= 1
if not r.get('success'):
    r = quiet(t.process_player_action, cur.id, PlayerAction.RAISE, 60)
else:
    cur = t.get_current_player()
print("  raise-to 60 ok?", r.get('success'), "current_bet", t.current_bet)
cur = t.get_current_player()
r2 = quiet(t.process_player_action, cur.id, PlayerAction.RAISE, 80)   # re-raise by only 20 (min raise-to 100)
check("re-raise to 80 after raise to 60 (size 40) rejected", r2.get('success'), False)
r3 = quiet(t.process_player_action, cur.id, PlayerAction.RAISE, 100)
check("re-raise to 100 accepted", r3.get('success'), True)

print("--- 4b. short all-in must not reopen betting")
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand)
for _ in range(8):
    cur = t.get_current_player()
    if cur is None or t.game_stage != GameStage.PRE_FLOP: break
    owe = t.current_bet - cur.current_bet
    quiet(t.process_player_action, cur.id, PlayerAction.CALL if owe > 0 else PlayerAction.CHECK, 0)
print("  flop reached:", t.game_stage.value)
first = t.get_current_player();
order = [first.nickname]
quiet(t.process_player_action, first.id, PlayerAction.BET, 100)
second = t.get_current_player(); order.append(second.nickname)
second.chips = 150   # short stack: shove = raise of only 50
quiet(t.process_player_action, second.id, PlayerAction.ALL_IN, 0)
third = t.get_current_player(); order.append(third.nickname)
quiet(t.process_player_action, third.id, PlayerAction.CALL, 0)
back = t.get_current_player()
print("  order", order, "now to act:", back.nickname if back else None, "owes", (t.current_bet - back.current_bet) if back else None)
if back:
    r = quiet(t.process_player_action, back.id, PlayerAction.RAISE, 400)
    print("  original bettor tries to RAISE to 400:", r.get('success'), r.get('message', ''))
    check("raise by player who already acted, facing short all-in, rejected", r.get('success'), False)
    check("CONTROL expect accepted (wrong)", r.get('success'), True); fails -= 1
else:
    print("  no actor returned")

print("--- 5. 3-way all-in side pots, stacks A=100 B=300 C=500, 10/20 blinds")
t, ps = mk(3, names=["A", "B", "C"], stacks=[100, 300, 500])
quiet(t.start_new_hand)
rig(t, {"A": "Ah Ad", "B": "Kh Kd", "C": "Qh Qd"}, "2c 7d 9s 4h Jc")
guard = 0
while t.get_current_player() is not None and guard < 10:
    cur = t.get_current_player(); guard += 1
    quiet(t.process_player_action, cur.id, PlayerAction.ALL_IN, 0)
fin = settle(t)
res = {p.nickname: p.chips for p in t.players}
print("  finished:", fin, "stage:", t.game_stage.value, "final chips:", res, "total:", sum(res.values()))
check("A (best) wins main pot only = 300", res["A"], 300)
check("B wins side pot = 400", res["B"], 400)
check("C gets uncalled 200 back", res["C"], 200)
check("CONTROL: A takes everything 900 (wrong)", res["A"], 900); fails -= 1

print("--- 5b. weaker short stack must not win the big side pot")
t, ps = mk(3, names=["A", "B", "C"], stacks=[500, 500, 100])
quiet(t.start_new_hand)
rig(t, {"A": "Kh Kd", "B": "Qh Qd", "C": "Ah Ad"}, "2c 7d 9s 4h Jc")
guard = 0
while t.get_current_player() is not None and guard < 10:
    cur = t.get_current_player(); guard += 1
    quiet(t.process_player_action, cur.id, PlayerAction.ALL_IN, 0)
settle(t)
res = {p.nickname: p.chips for p in t.players}
print("  final chips:", res)
check("C (best, 100 stack) wins 300; A wins side 800; B 0", (res["C"], res["A"], res["B"]), (300, 800, 0))

print("--- 5c. split pot + odd chip (blinds 1/3, A button calls, B folds, C checks, board plays)")
t, ps = mk(3, names=["A", "B", "C"], sb=1, bb=3)
quiet(t.start_new_hand)
btn = [p.nickname for p in t.players if p.is_dealer]
bets = {p.nickname: p.current_bet for p in t.players}
print("  button", btn, "blinds", bets)
rig(t, {"A": "2h 3d", "B": "4c 5d", "C": "2c 3s"}, "Ah Kh Qh Jh Th")
# fold the SB (current_bet == 1), everyone else calls/checks to showdown
for _ in range(40):
    cur = t.get_current_player()
    if cur is None: break
    owe = t.current_bet - cur.current_bet
    if cur.current_bet == 1 and t.game_stage == GameStage.PRE_FLOP:
        a = PlayerAction.FOLD
    else:
        a = PlayerAction.CALL if owe > 0 else PlayerAction.CHECK
    quiet(t.process_player_action, cur.id, a, 0)
settle(t)
res = {p.nickname: p.chips for p in t.players}
print("  stage", t.game_stage.value, "chips", res, "sum", sum(res.values()))
sbname = [k for k, v in bets.items() if v == 1][0]
print("  SB seat:", sbname)
nb = [k for k in res if k != sbname]
check("pot 7 split 4/3 between the two non-folders (no chip lost)", sorted(res[k] for k in nb), [1000, 1001])
check("CONTROL: expects winner takes 1004 (wrong)", max(res.values()), 1004); fails -= 1

print("--- 6. last player standing / folded hand never wins")
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand)
rig(t, {"A": "2h 3d", "B": "7c 8d", "C": "Ah Ad"}, "Ac Ad 9s 4h Jc")
c = t.get_current_player(); namec = c.nickname
quiet(t.process_player_action, c.id, PlayerAction.FOLD, 0)
c2 = t.get_current_player()
r = quiet(t.process_player_action, c2.id, PlayerAction.FOLD, 0)
print("  hand_complete:", r.get('hand_complete'), "stage", t.game_stage.value, "chips", {p.nickname: p.chips for p in t.players})
check("hand ended without showdown", r.get('hand_complete'), True)
# folded player holding the nuts must not win
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand)
rig(t, {"A": "Ah Ad", "B": "2c 7d", "C": "3c 8d"}, "As Ac 9s 4h Jc")
for _ in range(30):
    cur = t.get_current_player()
    if cur is None: break
    if cur.nickname == "A": a = PlayerAction.FOLD
    else:
        owe = t.current_bet - cur.current_bet
        a = PlayerAction.CALL if owe > 0 else PlayerAction.CHECK
    quiet(t.process_player_action, cur.id, a, 0)
settle(t)
res = {p.nickname: p.chips for p in t.players}
print("  A folded with quads; chips", res)
# A is the button and folds before posting anything, so A keeps exactly 1000 (the old proxy "A < 1000"
# was a wrong expectation). The pot goes to C: board As Ac 9s 4h Jc, C AAJ98 beats B AAJ97.
check("folded player with the nuts wins nothing; C wins B's blinds", (res["A"], res["B"], res["C"]), (1000, 980, 1020))
check("CONTROL: folded A takes the pot (wrong)", (res["A"], res["B"], res["C"]) == (1030, 980, 990), True); fails -= 1

print("--- 7. zero-chip players")
t, ps = mk(3, names=["A", "B", "Z"], stacks=[1000, 1000, 0])
ps[2].chips = 0   # add_player refills 0 -> initial; force it
ps[2].status = PlayerStatus.BROKE
ok = quiet(t.start_new_hand)
print("  3rd player Z has 0 chips: start ->", ok, "Z status", ps[2].status.value, "Z hole cards", len(ps[2].hole_cards),
      "bets", {p.nickname: p.current_bet for p in t.players})
check("busted player not dealt in", len(ps[2].hole_cards), 0)
t, ps = mk(2, names=["A", "Z"], stacks=[1000, 1000])
ps[1].chips = 0; ps[1].status = PlayerStatus.BROKE
ok = quiet(t.start_new_hand)
check("hand does NOT start with only one player holding chips", ok, False)
print("--- done; MISMATCH count (excluding controls):", fails)
