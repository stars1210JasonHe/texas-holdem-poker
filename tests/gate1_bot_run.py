"""Gate 1: seeded bot-only run with an INDEPENDENT payout recompute (PokerKit decides who has the best hand).

    python tests/gate1_bot_run.py [--hands 500]

Per hand:
- freeze  = more than MAX_ACTIONS actions or MAX_SECONDS wall time without finishing -> fail
- chips conserved (necessary, not sufficient)
- payouts: rebuilt from each player's total contribution (player.total_bet), who folded, the hole cards and
  the board. Pots are layered by contribution; each layer goes to the best eligible hand(s) per PokerKit's
  StandardHighHand; ties split, odd chips one each to winners in seat order starting left of the button.
  The engine's net result per player must equal the recompute.
- coverage counters, each must be >= 1: multi-pot hands, odd-chip splits, short all-ins (an all-in that
  raises by less than a full raise), busts, heads-up hands.
Exit 1 on any failure. Prints a JSON summary on the last line.
"""
import contextlib, io, json, os, random, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
MAX_ACTIONS, MAX_SECONDS = 200, 5.0
SUIT = {'HEARTS': 'h', 'DIAMONDS': 'd', 'CLUBS': 'c', 'SPADES': 's'}
RANK = {10: 'T', 11: 'J', 12: 'Q', 13: 'K', 14: 'A'}


def pk(cards):
    return ''.join(RANK.get(c.rank.numeric_value, str(c.rank.numeric_value)) + SUIT[c.suit.name] for c in cards)


def recompute(seat_order, dealer, contrib, folded, holes, board):
    """Independent settlement. seat_order: ids in seat order of this hand's participants."""
    from pokerkit import StandardHighHand
    contenders = [p for p in seat_order if p not in folded]
    gain = {p: -contrib[p] for p in seat_order}
    if len(contenders) == 1:
        gain[contenders[0]] += sum(contrib.values())
        return gain, 1, False
    strength = {p: StandardHighHand.from_game(holes[p], board) for p in contenders}
    d = seat_order.index(dealer) if dealer in seat_order else -1
    n = len(seat_order)
    clockwise = lambda ps: sorted(ps, key=lambda p: (seat_order.index(p) - d - 1) % n)
    levels = sorted({contrib[p] for p in contenders})
    prev, pots, odd = 0, 0, False
    for i, lv in enumerate(levels):
        top = (i == len(levels) - 1)
        amount = sum(max(0, min(contrib[p], lv) - prev) for p in seat_order)
        if top:  # anything above the highest contender level (folded money) goes to the last layer
            amount += sum(max(0, contrib[p] - lv) for p in seat_order)
        prev = lv
        if amount == 0:
            continue
        eligible = [p for p in contenders if contrib[p] >= lv]
        pots += 1
        best = max(strength[p] for p in eligible)
        winners = clockwise([p for p in eligible if strength[p] == best])
        share, rem = divmod(amount, len(winners))
        odd = odd or (rem > 0)
        for k, p in enumerate(winners):
            gain[p] += share + (1 if k < rem else 0)
    return gain, pots, odd


def run(total_hands=500, base_seed=91214, max_hands=3000, game_mode='blinds'):
    """Plays at least total_hands; keeps going (up to max_hands) until every coverage counter is >= 1."""
    time.sleep = lambda s: None
    from poker_engine.table import Table, GameStage
    from poker_engine.bot import Bot, BotLevel
    from poker_engine.player import PlayerStatus, PlayerAction as A

    state = {'actions': 0, 'short_allin': 0}
    orig = Table._execute_action

    def wrapped(self, player, action, amount=0, strict=True):
        cur, mr = self.current_bet, self.min_raise_to()
        r = orig(self, player, action, amount, strict)
        state['actions'] += 1
        if r.get('success') and player.status == PlayerStatus.ALL_IN and cur < player.current_bet < mr:
            state['short_allin'] += 1
        if state['actions'] > MAX_ACTIONS:
            raise RuntimeError('freeze: action limit')
        return r

    Table._execute_action = wrapped
    levels = [BotLevel.BEGINNER, BotLevel.INTERMEDIATE, BotLevel.ADVANCED, BotLevel.GOD]
    cov = {'multi_pot': 0, 'odd_chip': 0, 'short_allin': 0, 'bust': 0, 'heads_up': 0}
    errors, hands, g = [], 0, 0
    try:
        while (hands < total_hands or (hands < max_hands and not all(cov.values()))) and len(errors) < 5:
            random.seed(base_seed + g)
            g += 1
            sb = random.choice([1, 5, 10])
            t = Table('t', 't', sb, sb * 2, 9, 1000, game_mode=game_mode)
            bots = [Bot(f'b{i}', f'B{i}', 1000, random.choice(levels)) for i in range(random.randint(2, 6))]
            with contextlib.redirect_stdout(io.StringIO()):
                for b in bots:
                    t.add_player(b)
                for b in bots:
                    b.chips = random.choice([7, 13, 40, 61, 150, 333, 1000, 2500])
            for _ in range(12):
                if hands >= max_hands or (hands >= total_hands and all(cov.values())):
                    break
                before = {b.id: b.chips for b in bots}
                state['actions'] = 0
                t0 = time.time()
                with contextlib.redirect_stdout(io.StringIO()):
                    if not t.start_new_hand():
                        break
                    seat_order = [p.id for p in t.hand_players]
                    holes = {p.id: pk(p.hole_cards) for p in t.hand_players}
                    try:
                        t.process_bot_actions()
                        while t.game_stage != GameStage.FINISHED and time.time() - t0 < MAX_SECONDS:
                            t.process_bot_actions()
                    except RuntimeError as e:
                        errors.append({'game': g, 'error': str(e)})
                        break
                hands += 1
                if t.game_stage != GameStage.FINISHED:
                    errors.append({'game': g, 'error': f'freeze: not finished in {MAX_SECONDS}s', 'stage': t.game_stage.value})
                    break
                after = {b.id: b.chips for b in bots}
                if sum(after.values()) != sum(before.values()):
                    errors.append({'game': g, 'error': 'chips not conserved'})
                    break
                contrib = {p.id: p.total_bet for p in t.hand_players}
                folded = {p.id for p in t.hand_players if p.status == PlayerStatus.FOLDED}
                board = pk(t.community_cards)
                gain, pots, odd = recompute(seat_order, t.dealer_id, contrib, folded, holes, board)
                engine = {pid: after[pid] - before[pid] for pid in seat_order}
                if gain != engine:
                    errors.append({'game': g, 'error': 'payout mismatch', 'engine': engine, 'recompute': gain,
                                   'contrib': contrib, 'folded': sorted(folded), 'holes': holes, 'board': board,
                                   'dealer': t.dealer_id})
                cov['multi_pot'] += pots >= 2
                cov['odd_chip'] += odd
                cov['bust'] += sum(1 for pid in seat_order if before[pid] > 0 and after[pid] == 0)
                cov['heads_up'] += len(seat_order) == 2
                cov['short_allin'] = state['short_allin']
                t.game_stage = GameStage.WAITING
    finally:
        Table._execute_action = orig
    return {'hands': hands, 'games': g, 'errors': errors, 'coverage': cov}


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    n = int(sys.argv[sys.argv.index('--hands') + 1]) if '--hands' in sys.argv else 500
    res = run(n, game_mode=sys.argv[sys.argv.index('--game-mode') + 1] if '--game-mode' in sys.argv else 'blinds')
    ok = not res['errors'] and res['hands'] >= n and all(v >= 1 for v in res['coverage'].values())
    print(json.dumps(res, ensure_ascii=False)[:4000])
    print('GATE1', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)
