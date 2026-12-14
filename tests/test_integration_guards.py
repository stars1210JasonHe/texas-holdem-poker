"""Combinations that are not defined are refused (integration of variants x tournament)."""
import pytest
from poker_engine.table import Table
from poker_engine.variant import Variant
from poker_engine.tournament import Tournament, default_schedule


def test_tournament_with_short_deck_refused():
    with pytest.raises(ValueError):
        Table('t', 't', 10, 20, max_players=6, initial_chips=1000, variant=Variant.SHORT_DECK,
              tournament=Tournament(1000, default_schedule(10, 20), 10))


def test_tournament_with_nlhe_allowed_control():
    t = Table('t', 't', 10, 20, max_players=6, initial_chips=1000,
              tournament=Tournament(1000, default_schedule(10, 20), 10))
    assert t.tournament is not None and t.variant.name == 'nlhe'


def test_tournament_with_plo_refused():
    with pytest.raises(ValueError):
        Table('t', 't', 10, 20, max_players=6, initial_chips=1000, variant=Variant.PLO,
              tournament=Tournament(1000, default_schedule(10, 20), 10))


def test_ante_mode_with_plo_refused():
    with pytest.raises(ValueError):
        Table('t', 't', 10, 20, max_players=6, initial_chips=1000, variant=Variant.PLO, game_mode='ante')
