"""Instrument: what equity do the bots compute, and what do they decide with it, per variant and street.

    python tests/instrument_bot_decisions.py OUT_DIR [--hands 400] [--seed 20261214] [--variants nlhe,short_deck,plo]

Runs tests/golden/variant_bot_recorder.py (seeded 6-bot tables, random levels incl. GOD, random stacks) once per
variant, in this process, with read-only probes on the bots:
  - poker_engine.bot.equity_vs_random / preflop_equity are wrapped so the values a strategy computed are captured
    (the wrappers return the original result and draw no random numbers, so play is unchanged);
  - preflop values are recomputed from the same cached, own-RNG functions (deterministic, no global RNG draw);
  - beginner postflop strength is recomputed with the variant's settlement evaluator (deterministic).
Per decision it writes one JSON line: variant, level, street, facing a bet, opponents, 'strength' (the number the
level compares with its bet/raise thresholds), 'equity' (the number it compares with pot odds), pot odds, action.
Then prints, per variant: strength percentiles per street and level, action shares (facing a bet / not), and the
hand-level stats VPIP (share of dealt player-hands that put chips in voluntarily preflop), WTSD (share of
player-hands that saw the flop and reached showdown) and hand showdown rate.

Probes only observe; tests/test_instrument_probe.py checks a probed run deals and acts exactly like an unprobed one.
"""
import argparse
import contextlib
import io
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(HERE, 'golden'))

import variant_bot_recorder as rec  # noqa: E402  (sets time.sleep to a no-op)
from poker_engine import bot as bot_mod  # noqa: E402
from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.player import PlayerAction  # noqa: E402

STREETS = ('pre_flop', 'flop', 'turn', 'river')
_current = {'calls': None}
_decisions = []


def _install_probes():
    orig_evr = bot_mod.equity_vs_random
    orig_decide = Bot.decide_action

    def evr(*a, **k):
        r = orig_evr(*a, **k)
        if _current['calls'] is not None:
            _current['calls'].append(r['equity'])
        return r

    def decide(self, game_state):
        _current['calls'] = []
        try:
            action, amount = orig_decide(self, game_state)
        finally:
            calls, _current['calls'] = _current['calls'], None
        try:
            _decisions.append(_describe(self, game_state, action, calls))
        except Exception as e:  # a probe must never change play; record the failure instead
            _decisions.append({'probe_error': repr(e)})
        return action, amount

    bot_mod.equity_vs_random = evr
    Bot.decide_action = decide
    return lambda: (setattr(bot_mod, 'equity_vs_random', orig_evr), setattr(Bot, 'decide_action', orig_decide))


def _describe(bot, gs, action, calls):
    v = gs.get('variant') or bot.variant
    board = gs.get('community_cards', [])
    street = {0: 'pre_flop', 3: 'flop', 4: 'turn', 5: 'river'}.get(len(board), str(len(board)))
    n_opp = gs.get('num_opponents', 1)
    to_call = gs.get('to_call', 0)
    pot = gs.get('pot_size', 0)
    level = bot.bot_level.value
    strength = equity = None
    if len(bot.hole_cards) == v.hole_cards and level != 'god':
        if street == 'pre_flop':
            pe1 = bot_mod.preflop_equity(bot.hole_cards, 1, v)
            pen = bot_mod.preflop_equity(bot.hole_cards, n_opp, v)
            if level == 'beginner':
                strength = max(0.0, min(1.0, (pe1 - 0.30) / 0.55))
                equity = pen
            else:
                strength, equity = pe1, pen
        else:
            if level == 'beginner':
                rank, _ = v.evaluator.evaluate_hand(bot.hole_cards, board)
                strength = v.evaluator.strength(rank) / 10.0
                equity = calls[-1] if calls else None
            else:
                equity = calls[-1] if calls else None
                strength = equity
    return {
        'variant': v.name, 'level': level, 'street': street, 'facing': to_call > 0, 'opp': n_opp,
        'strength': strength, 'equity': equity,
        'pot_odds': (to_call / (pot + to_call)) if to_call > 0 and pot + to_call > 0 else 0.0,
        'action': action.value,
    }


def _pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return float('nan')
    i = min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))
    return xs[i]


def summarize_hands(records):
    """VPIP, WTSD, hand showdown rate from recorder records (blinds/antes never pass through _execute_action)."""
    dealt = vpip = saw_flop = wtsd = 0
    by_level_vpip = defaultdict(lambda: [0, 0])
    showdown_hands = 0
    for r in records:
        if r.get('freeze'):
            continue
        sd = bool(r.get('is_showdown'))
        showdown_hands += sd
        stages_by_player = defaultdict(set)
        voluntary = set()
        folded_pre = set()
        for a in r['actions']:
            stage, pid, executed = a[0], a[1], a[4]
            stages_by_player[pid].add(stage)
            if stage == 'pre_flop' and executed in ('call', 'bet', 'raise', 'all_in'):
                voluntary.add(pid)
            if stage == 'pre_flop' and executed == 'fold':
                folded_pre.add(pid)
        flop_seen = len(r['board']) >= 3
        showdown_players = set(r.get('payouts', {}).keys()) if sd else set()
        for pid in r['holes']:
            dealt += 1
            vpip += pid in voluntary
            if flop_seen and pid not in folded_pre:
                saw_flop += 1
                wtsd += pid in showdown_players
    n = sum(1 for r in records if not r.get('freeze'))
    return {'hands': n, 'player_hands': dealt, 'vpip': vpip / max(1, dealt),
            'wtsd': wtsd / max(1, saw_flop), 'showdown_rate': showdown_hands / max(1, n),
            'aggr_hand_rate': sum(any(a[4] in ('bet', 'raise', 'all_in') for a in r['actions'])
                                  for r in records if not r.get('freeze')) / max(1, n)}


def summarize_decisions(decs):
    lines = []
    errors = [d for d in decs if 'probe_error' in d]
    decs = [d for d in decs if 'probe_error' not in d]
    lines.append(f'  decisions {len(decs)}, probe errors {len(errors)}')
    lines.append('  strength percentiles (p10 p25 p50 p75 p90) and actions (not facing: check/bet ; facing: fold/call/raise)')
    for level in ('beginner', 'intermediate', 'advanced'):
        for street in STREETS:
            ds = [d for d in decs if d['level'] == level and d['street'] == street and d['strength'] is not None]
            if not ds:
                continue
            s = [d['strength'] for d in ds]
            nf = [d for d in ds if not d['facing']]
            f = [d for d in ds if d['facing']]
            cnf = Counter(d['action'] for d in nf)
            cf = Counter(d['action'] for d in f)
            aggr = ('bet', 'raise', 'all_in')
            nf_bet = sum(cnf[a] for a in aggr) / max(1, len(nf))
            f_fold = cf['fold'] / max(1, len(f))
            f_call = cf['call'] / max(1, len(f))
            f_raise = sum(cf[a] for a in aggr) / max(1, len(f))
            lines.append(
                f'  {level:12} {street:8} n={len(ds):5}  str {_pct(s, .1):.2f} {_pct(s, .25):.2f} {_pct(s, .5):.2f} '
                f'{_pct(s, .75):.2f} {_pct(s, .9):.2f}  | open n={len(nf):4} bet {nf_bet:5.1%}'
                f'  | facing n={len(f):4} fold {f_fold:5.1%} call {f_call:5.1%} raise {f_raise:5.1%}')
    return lines


def run_variant(variant, hands, seed, out_dir):
    _decisions.clear()
    out = os.path.join(out_dir, f'{variant}_hands.jsonl')
    with contextlib.redirect_stdout(io.StringIO()):
        rec.run(out, hands, seed, variant)
    with open(out, encoding='utf-8') as f:
        records = [json.loads(line) for line in f if line.strip()]
    with open(os.path.join(out_dir, f'{variant}_decisions.jsonl'), 'w', encoding='utf-8', newline='\n') as f:
        for d in _decisions:
            f.write(json.dumps(d, sort_keys=True) + '\n')
    return records, list(_decisions)


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('out_dir')
    ap.add_argument('--hands', type=int, default=400)
    ap.add_argument('--seed', type=int, default=20261214)
    ap.add_argument('--variants', default='nlhe,short_deck,plo')
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    _install_probes()
    rec.install_hooks()
    rec.install_hooks = lambda: None  # rec.run() would wrap the hooks a second time per variant
    report = []
    for v in a.variants.split(','):
        records, decs = run_variant(v, a.hands, a.seed, a.out_dir)
        hs = summarize_hands(records)
        report.append(f'== {v}: {hs["hands"]} hands, {hs["player_hands"]} player-hands | VPIP {hs["vpip"]:.1%}'
                      f' | WTSD {hs["wtsd"]:.1%} | hand showdown rate {hs["showdown_rate"]:.1%}'
                      f' | hands with a bet/raise {hs["aggr_hand_rate"]:.1%}')
        report.extend(summarize_decisions(decs))
    text = '\n'.join(report)
    print(text)
    with open(os.path.join(a.out_dir, 'summary.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(text + '\n')


if __name__ == '__main__':
    main()
