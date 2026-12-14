"""The bot reads the threshold table of the variant it is playing, not the NLHE ("base") numbers.

test_bot_thresholds.py checks the table itself; nothing checked that Bot actually asks for its own variant.
Control (2026-12-14): with Bot._thresholds hard-wired to 'NLHE', test_bot_thresholds, test_bot_sanity_variants and
test_plo_bots still passed 41/41. This file must go red under that change.
"""
import pytest

from poker_engine import bot_thresholds as bt
from poker_engine.bot import Bot, BotLevel
from poker_engine.variant import Variant

BOARD_BY_STREET = {'pre_flop': [], 'flop': [None] * 3, 'turn': [None] * 4, 'river': [None] * 5}
LEVELS = ('beginner', 'intermediate', 'advanced')


@pytest.fixture(autouse=True)
def _fresh_table():
    bt.reset()
    yield
    bt.reset()


def _names(level):
    return sorted(bt.table()['base'][level])


@pytest.mark.parametrize('variant', [Variant.SHORT_DECK, Variant.PLO])
def test_bot_uses_its_own_variant_thresholds(variant):
    bot = Bot('b1', 'bot', level=BotLevel.ADVANCED)
    bot.variant = variant
    differs = 0
    for level in LEVELS:
        for street, board in BOARD_BY_STREET.items():
            for n in (1, 3):
                view = bot._thresholds(level, board, {'num_opponents': n})
                for name in _names(level):
                    want = bt.get(variant.name, level, name, street, n)
                    assert view[name] == want, (variant.name, level, street, n, name, view[name], want)
                    if want != bt.get('nlhe', level, name, street, n):
                        differs += 1
    # the check above only discriminates if the variant's numbers differ from NLHE somewhere
    assert differs > 0, f'{variant.name}: table identical to NLHE, this test cannot tell the two apart'


def test_nlhe_bot_still_uses_base():
    bot = Bot('b1', 'bot', level=BotLevel.ADVANCED)
    bot.variant = Variant.NLHE
    for level in LEVELS:
        view = bot._thresholds(level, [], {'num_opponents': 1})
        for name in _names(level):
            assert view[name] == bt.table()['base'][level][name], (level, name)
