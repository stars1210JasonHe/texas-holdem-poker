"""Seeded bot-run recorder for any variant (used by tests/test_bot_sanity_variants.py).

NOT the NLHE golden master: that is tests/golden_master.py + tests/golden/nlhe_baseline.jsonl (Euler, Phase 1).
This recorder was used once as gate (b) before Phase 1 existed: a 500-hand NLHE run recorded on ffdf949 replayed
byte-identically on the variant refactor (sha256 c1783dd1..., commit 51819cb); that baseline was retired when
merge-fork brought the official one.

Plays N hands of bots-only poker with the global `random` seeded and writes one JSON line per hand: deck order
after the shuffle, hole cards, every action (requested and executed), board, pots, payouts, stacks.

Usage:
  python tests/golden/variant_bot_recorder.py OUT.jsonl [--hands 500] [--seed 20261214] [--variant nlhe|short_deck]

--variant is passed to Table only when it is not 'nlhe'. Freeze = a hand not finished within MAX_ACTIONS actions;
recorded as {"freeze": true}. Run in a fresh process with PYTHONHASHSEED=0.
"""
import argparse
import contextlib
import json
import os
import random
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
time.sleep = lambda s: None  # bots "think" for 1 s per action

from poker_engine.table import Table, GameStage  # noqa: E402
from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.card import Deck  # noqa: E402

MAX_ACTIONS = 200
LEVELS = [BotLevel.BEGINNER, BotLevel.INTERMEDIATE, BotLevel.ADVANCED, BotLevel.GOD]
STACKS = [150, 400, 1000, 2500]

_log = {'actions': [], 'deck': None}


def _card(c):
    return f"{c.rank.symbol}{c.suit.name[0]}"


def install_hooks():
    orig_execute = Table._execute_action
    orig_shuffle = Deck.shuffle

    def execute(self, player, action, amount=0, strict=True):
        before = player.chips
        res = orig_execute(self, player, action, amount, strict)
        _log['actions'].append([
            self.game_stage.value, player.id, action.value, int(amount),
            res['action'].value if res.get('success') else 'REJECT',
            int(res.get('amount', 0)) if res.get('success') else 0,
            before - player.chips, self.pot, self.current_bet,
        ])
        return res

    def shuffle(self):
        orig_shuffle(self)
        _log['deck'] = [_card(c) for c in self.cards]

    Table._execute_action = execute
    Deck.shuffle = shuffle


def make_table(variant, gid):
    kwargs = {}
    if variant != 'nlhe':
        from poker_engine.variant import Variant
        kwargs['variant'] = Variant.by_name(variant)
    return Table(f't{gid}', f't{gid}', 10, 20, 9, 1000, **kwargs)


def run(out_path, hands, seed, variant):
    random.seed(seed)
    install_hooks()
    played = freezes = 0
    gid = 0
    devnull = open(os.devnull, 'w', encoding='utf-8')
    with open(out_path, 'w', encoding='utf-8', newline='\n') as out:
        while played < hands:
            gid += 1
            t = make_table(variant, gid)
            bots = [Bot(f'g{gid}b{i}', f'B{i}', 1000, random.choice(LEVELS)) for i in range(6)]
            with contextlib.redirect_stdout(devnull):
                for b in bots:
                    t.add_player(b)
                for b in bots:
                    b.chips = random.choice(STACKS)
            for _ in range(60):
                if played >= hands:
                    break
                _log['actions'] = []
                _log['deck'] = None
                stacks_before = {b.id: b.chips for b in bots}
                with contextlib.redirect_stdout(devnull):
                    if not t.start_new_hand():
                        break
                    holes = {p.id: [_card(c) for c in p.hole_cards] for p in t.hand_players}
                    deck_after_deal = list(_log['deck'] or [])
                    result = t.process_bot_actions()
                    guard = 0
                    while (t.game_stage != GameStage.FINISHED and guard < 40
                           and len(_log['actions']) < MAX_ACTIONS):
                        guard += 1
                        result = t.process_bot_actions()
                played += 1
                rec = {
                    'hand': played, 'game': gid, 'hand_in_game': t.hand_number,
                    'dealer': t.dealer_id,
                    'deck': deck_after_deal, 'holes': holes,
                    'stacks_before': stacks_before,
                    'actions': _log['actions'],
                    'board': [_card(c) for c in t.community_cards],
                    'stage': t.game_stage.value,
                }
                if t.game_stage != GameStage.FINISHED:
                    freezes += 1
                    rec['freeze'] = True
                    out.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + '\n')
                    break
                info = (result or {}).get('showdown_info') or {}
                rec['pots'] = info.get('pots', [])
                rec['is_showdown'] = bool(info.get('is_showdown'))
                rec['payouts'] = {sp['player_id']: [sp['winnings'], sp['returned']]
                                  for sp in info.get('showdown_players', [])}
                rec['stacks_after'] = {b.id: b.chips for b in bots}
                rec['chips_conserved'] = sum(rec['stacks_after'].values()) == sum(stacks_before.values())
                out.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + '\n')
                t.game_stage = GameStage.WAITING
                if sum(1 for b in bots if b.chips > 0) < 2:
                    break
    devnull.close()
    print(f"recorded hands={played} games={gid} freezes={freezes} -> {out_path}")
    return freezes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--hands', type=int, default=500)
    ap.add_argument('--seed', type=int, default=20261214)
    ap.add_argument('--variant', default='nlhe')
    a = ap.parse_args()
    run(a.out, a.hands, a.seed, a.variant)


if __name__ == '__main__':
    main()
