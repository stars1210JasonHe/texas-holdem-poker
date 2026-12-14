"""Seeded bot-only golden master: records every hand's deal, actions and payouts.

    python tests/golden_master.py record OUT.jsonl [--games 100 --hands 5]
    python tests/golden_master.py diff OLD.jsonl NEW.jsonl

Games are independent (each re-seeds the global random, which both the deck and the bots use), so a
change inside one game cannot shift the others. A record is one hand: seed, game/hand index, players
(id, level, chips before), hole cards, board, every action through Table._execute_action (street,
player, action, requested amount, success, chips added), chips after.

`diff` reports, per game, the first hand that differs and what differs first: the ACTOR (who acts next)
or something else (the same actor did something different, a different deal, different payouts).
"""
import contextlib, io, json, os, random, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def record(games=100, hands=5, base_seed=20261214):
    time.sleep = lambda s: None
    from poker_engine.table import Table, GameStage
    from poker_engine.bot import Bot, BotLevel

    log = []
    orig = Table._execute_action

    def wrapped(self, player, action, amount=0, strict=True):
        r = orig(self, player, action, amount, strict)
        log.append([self.game_stage.value, player.id, getattr(action, 'value', str(action)), amount,
                    bool(r.get('success')), r.get('amount')])
        return r

    Table._execute_action = wrapped
    levels = [BotLevel.BEGINNER, BotLevel.INTERMEDIATE, BotLevel.ADVANCED, BotLevel.GOD]
    out = []
    try:
        for g in range(games):
            seed = base_seed + g
            random.seed(seed)
            t = Table('t', 't', 10, 20, 9, 1000)
            n = random.randint(2, 6)
            bots = [Bot(f'b{i}', f'B{i}', 1000, random.choice(levels)) for i in range(n)]
            with contextlib.redirect_stdout(io.StringIO()):
                for b in bots:
                    t.add_player(b)
                for b in bots:
                    b.chips = random.choice([60, 300, 1000, 2500])
            for h in range(hands):
                before = {b.id: b.chips for b in bots}
                log.clear()
                with contextlib.redirect_stdout(io.StringIO()):
                    if not t.start_new_hand():
                        break
                    holes = {p.id: [str(c) for c in p.hole_cards] for p in t.hand_players}
                    guard = 0
                    t.process_bot_actions()
                    while t.game_stage != GameStage.FINISHED and guard < 40:
                        guard += 1
                        t.process_bot_actions()
                out.append({
                    'seed': seed, 'game': g, 'hand': h,
                    'players': [[b.id, b.bot_level.value, before[b.id]] for b in bots],
                    'dealer': t.dealer_id, 'holes': holes,
                    'board': [str(c) for c in t.community_cards],
                    'actions': [list(a) for a in log],
                    'finished': t.game_stage == GameStage.FINISHED,
                    'after': {b.id: b.chips for b in bots},
                })
                if t.game_stage != GameStage.FINISHED:
                    break
                t.game_stage = GameStage.WAITING
    finally:
        Table._execute_action = orig
    return out


def diff(old, new):
    by = lambda recs: {(r['game'], r['hand']): r for r in recs}
    o, n = by(old), by(new)
    games = sorted({k[0] for k in o} | {k[0] for k in n})
    report = {'games': len(games), 'identical_games': 0, 'first_diff_actor': 0, 'first_diff_other': [],
              'hands_identical': sum(1 for k in o if k in n and o[k] == n[k]), 'hands_total': len(o)}
    for g in games:
        keys = sorted(k for k in set(o) | set(n) if k[0] == g)
        first = next((k for k in keys if o.get(k) != n.get(k)), None)
        if first is None:
            report['identical_games'] += 1
            continue
        a, b = o.get(first), n.get(first)
        if a is None or b is None:
            report['first_diff_other'].append([g, first[1], 'hand missing on one side'])
            continue
        for f in ('players', 'dealer', 'holes'):
            if a[f] != b[f]:
                report['first_diff_other'].append([g, first[1], f'{f} differs before any action'])
                break
        else:
            acts_a, acts_b = a['actions'], b['actions']
            i = next((i for i in range(min(len(acts_a), len(acts_b))) if acts_a[i] != acts_b[i]), None)
            if i is None:
                what = 'action count' if len(acts_a) != len(acts_b) else 'board/payout only'
                report['first_diff_other'].append([g, first[1], what])
            elif acts_a[i][1] != acts_b[i][1]:
                report['first_diff_actor'] += 1
            else:
                report['first_diff_other'].append([g, first[1], f'same actor, different action at #{i}: {acts_a[i]} vs {acts_b[i]}'])
    return report


def _load(p):
    with open(p, encoding='utf-8') as f:
        return [json.loads(l) for l in f if l.strip()]


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    cmd = sys.argv[1]
    if cmd == 'record':
        games = int(sys.argv[sys.argv.index('--games') + 1]) if '--games' in sys.argv else 100
        hands = int(sys.argv[sys.argv.index('--hands') + 1]) if '--hands' in sys.argv else 5
        recs = record(games, hands)
        with open(sys.argv[2], 'w', encoding='utf-8', newline='\n') as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + '\n')
        print(f'recorded {len(recs)} hands, {sum(len(r["actions"]) for r in recs)} actions, '
              f'unfinished {sum(1 for r in recs if not r["finished"])}')
    elif cmd == 'diff':
        print(json.dumps(diff(_load(sys.argv[2]), _load(sys.argv[3])), ensure_ascii=False, indent=1))
