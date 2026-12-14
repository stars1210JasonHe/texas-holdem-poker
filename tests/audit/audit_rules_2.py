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


def to_flop(t):
    for _ in range(12):
        cur = t.get_current_player()
        if cur is None or t.game_stage != GameStage.PRE_FLOP: break
        owe = t.current_bet - cur.current_bet
        quiet(t.process_player_action, cur.id, PlayerAction.CALL if owe > 0 else PlayerAction.CHECK, 0)

print("--- 4c. clockwise order after a bet (3 players, flop)")
t, ps = mk(3, names=["A", "B", "C"])
quiet(t.start_new_hand); to_flop(t)
f = t.get_current_player(); quiet(t.process_player_action, f.id, PlayerAction.CHECK, 0)
s2 = t.get_current_player(); quiet(t.process_player_action, s2.id, PlayerAction.BET, 100)
nxt = t.get_current_player()
print("  first", f.nickname, "checked; second", s2.nickname, "bet; next to act:", nxt.nickname)
third = [p for p in t.players if p not in (f, s2)][0]
check("next actor is the third player (clockwise), not the first checker", nxt.nickname, third.nickname)
check("CONTROL expects first checker (wrong)", nxt.nickname, f.nickname); fails -= 1

print("--- 4d. heads-up: short all-in must not reopen for the bettor")
t, ps = mk(2, names=["A", "B"])
quiet(t.start_new_hand); to_flop(t)
f = t.get_current_player(); quiet(t.process_player_action, f.id, PlayerAction.BET, 100)
s2 = t.get_current_player(); s2.chips = 150
quiet(t.process_player_action, s2.id, PlayerAction.ALL_IN, 0)
b = t.get_current_player()
print("  to act:", b.nickname if b else None, "(bettor is", f.nickname, ") owes", t.current_bet - b.current_bet if b else None)
r = quiet(t.process_player_action, b.id, PlayerAction.RAISE, 400)
print("  RAISE 400 by bettor:", r.get("success"), r.get("message", ""))
check("bettor cannot re-raise a short all-in (raise of 50 < 100)", r.get("success"), False)
check("CONTROL expects accepted (wrong)", r.get("success"), True); fails -= 1

print("--- 4e. full all-in raise (all-in 250 = +150 >= 100) DOES reopen")
t, ps = mk(2, names=["A", "B"])
quiet(t.start_new_hand); to_flop(t)
f = t.get_current_player(); quiet(t.process_player_action, f.id, PlayerAction.BET, 100)
s2 = t.get_current_player(); s2.chips = 250
quiet(t.process_player_action, s2.id, PlayerAction.ALL_IN, 0)
b = t.get_current_player()
r = quiet(t.process_player_action, b.id, PlayerAction.RAISE, 500)
check("bettor may re-raise after a full all-in raise", r.get("success"), True)

print("--- 5d. heads-up all-in unequal stacks (A=100 vs B=500), A best")
t, ps = mk(2, names=["A", "B"], stacks=[100, 500])
quiet(t.start_new_hand)
rig(t, {"A": "Ah Ad", "B": "Kh Kd"}, "2c 7d 9s 4h Jc")
g = 0
while t.get_current_player() is not None and g < 6:
    c = t.get_current_player(); g += 1
    quiet(t.process_player_action, c.id, PlayerAction.ALL_IN, 0)
settle(t)
res = {p.nickname: p.chips for p in t.players}
print("  chips", res)
check("A wins 200, B keeps 400", (res["A"], res["B"]), (200, 400))

print("--- 5e. heads-up all-in, identical hands (board plays)")
t, ps = mk(2, names=["A", "B"], stacks=[1000, 1000])
quiet(t.start_new_hand)
rig(t, {"A": "2h 3d", "B": "2c 3s"}, "Ah Kh Qh Jh Th")
g = 0
while t.get_current_player() is not None and g < 6:
    c = t.get_current_player(); g += 1
    quiet(t.process_player_action, c.id, PlayerAction.ALL_IN, 0)
settle(t)
res = {p.nickname: p.chips for p in t.players}
check("tie returns each their stack", res, {"A": 1000, "B": 1000})
print("--- done; MISMATCH count (excluding controls):", fails)
