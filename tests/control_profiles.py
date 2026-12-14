"""Override files for the acceptance controls (used with POKER_BOT_THRESHOLDS=<file>).

    python tests/control_profiles.py OUT_DIR

Writes:
  before.json    {"variants": {"short_deck": null, "plo": null}}: every variant plays the NLHE numbers, which is
                 what the bots did before the per-variant table (the "before" arm).
  inverted.json  the ADVANCED level's hand-strength thresholds replaced by 1 - t in base and in every variant
                 (it opens/value-bets/raises with weak hands and checks/folds strong ones relative to before); pot-odds
                 margins and probabilities untouched. A level-ordering check that stays green under this is not
                 measuring level strength.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from derive_bot_thresholds import MAPPED, TABLE  # noqa: E402


def _invert(v):
    if isinstance(v, dict):
        return {k: _invert(x) for k, x in v.items()}
    return round(1 - v, 4)


def inverted_profile():
    with open(TABLE, encoding='utf-8') as f:
        table = json.load(f)
    names = MAPPED['advanced']
    out = {'base': {'advanced': {n: _invert(table['base']['advanced'][n]) for n in names}}, 'variants': {}}
    for variant, levels in table['variants'].items():
        out['variants'][variant] = {'advanced': {n: _invert(levels['advanced'][n]) for n in names}}
    return out


def main():
    out_dir = sys.argv[1]
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, 'before.json'), 'w', encoding='utf-8') as f:
        json.dump({'variants': {'short_deck': None, 'plo': None}}, f, indent=1)
    with open(os.path.join(out_dir, 'inverted.json'), 'w', encoding='utf-8') as f:
        json.dump(inverted_profile(), f, indent=1)
    print('written', out_dir)


if __name__ == '__main__':
    main()
