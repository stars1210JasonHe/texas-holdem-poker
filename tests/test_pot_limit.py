"""Pot-limit betting arithmetic (poker_engine/pot_limit.py), hand cases plus a differential against PokerKit."""
import random

import pytest

from poker_engine.pot_limit import (clamp_raise_to, max_bet, max_raise_to, min_raise_to, pot_limit_bounds,
                                    pot_limit_max_raise_to)


def test_plan_example_pot_100_facing_50_max_raise_to_250():
    assert max_raise_to(100, [50]) == 250
    assert pot_limit_max_raise_to(pot_total=150, current_bet=50, player_bet=0) == 250


def test_opening_bet_on_empty_street_max_is_pot():
    assert max_bet(100) == 100
    assert max_raise_to(100, []) == 100
    assert pot_limit_max_raise_to(pot_total=100, current_bet=0, player_bet=0) == 100


def test_preflop_blinds_1_2():
    # UTG: pot 3 (blinds), current bet 2 -> 2 + 3 + 2 = 7
    assert max_raise_to(0, [1, 2]) == 7
    # next player facing the raise to 7: 7 + (10 + 7) = 24
    assert max_raise_to(0, [1, 2, 7]) == 24
    # big blind (own bet 2 counted in the pot) facing 7 after the others fold: 7 + (10 + 5) = 22
    assert max_raise_to(0, [1, 7], player_bet=2) == 22
    assert pot_limit_max_raise_to(pot_total=10, current_bet=7, player_bet=2) == 22


def test_multiway_callers_in_front():
    # pot 100, bet 20, two calls: 20 + (160 + 20) = 200
    assert max_raise_to(100, [20, 20, 20]) == 200
    # pot 100, bet 20, raise to 60, call 60: 60 + (240 + 60) = 360
    assert max_raise_to(100, [20, 60, 60]) == 360
    # the bettor, re-raising after being raised: own 20 in, facing 60, one caller: 60 + (240 + 40) = 340
    assert max_raise_to(100, [60, 60], player_bet=20) == 340


def test_all_in_for_less_than_pot_limit_max():
    b = pot_limit_bounds(pot_total=150, current_bet=50, player_bet=0, player_stack=120, last_raise_size=50, min_bet=10)
    assert (b['min_to'], b['max_to'], b['all_in_to'], b['to_call']) == (100, 120, 120, 50)
    # deep stack: full pot-limit range
    b = pot_limit_bounds(pot_total=150, current_bet=50, player_bet=0, player_stack=1000, last_raise_size=50, min_bet=10)
    assert (b['min_to'], b['max_to']) == (100, 250)
    # stack short of a full min-raise: the only raise is all-in for less (an incomplete raise)
    b = pot_limit_bounds(pot_total=150, current_bet=50, player_bet=0, player_stack=80, last_raise_size=50, min_bet=10)
    assert (b['min_to'], b['max_to']) == (80, 80)


def test_min_raise_rule_unchanged():
    # same rule as Table.min_raise_to: current bet + max(last full raise, min bet)
    assert min_raise_to(current_bet=0, last_raise_size=10, min_bet=10) == 10
    assert min_raise_to(current_bet=50, last_raise_size=50, min_bet=10) == 100
    # after a raise from 50 to 150 (raise size 100) the next min raise is to 250
    assert min_raise_to(current_bet=150, last_raise_size=100, min_bet=10) == 250
    b = pot_limit_bounds(pot_total=300, current_bet=150, player_bet=0, player_stack=5000, last_raise_size=100,
                         min_bet=10)
    assert b['min_to'] == 250 and b['max_to'] == 150 + 300 + 150


def test_clamp_raise_to():
    b = pot_limit_bounds(pot_total=150, current_bet=50, player_bet=0, player_stack=1000, last_raise_size=50, min_bet=10)
    assert clamp_raise_to(10_000, b) == 250
    assert clamp_raise_to(60, b) == 100
    assert clamp_raise_to(180, b) == 180


# ---------- differential: PokerKit PotLimitOmahaHoldem ----------

def _pokerkit_state(stacks, rng):
    from pokerkit import Automation, Mode, PotLimitOmahaHoldem
    auto = (Automation.ANTE_POSTING, Automation.BET_COLLECTION, Automation.BLIND_OR_STRADDLE_POSTING,
            Automation.CARD_BURNING, Automation.HOLE_DEALING, Automation.BOARD_DEALING,
            Automation.HOLE_CARDS_SHOWING_OR_MUCKING, Automation.HAND_KILLING, Automation.CHIPS_PUSHING,
            Automation.CHIPS_PULLING)
    return PotLimitOmahaHoldem.create_state(auto, True, 0, (1, 2), 2, tuple(stacks), len(stacks),
                                            mode=Mode.CASH_GAME)


def run_pokerkit_differential(hands=400, seed=20261214):
    """
    Random hands with random stacks and random actions. At every decision where PokerKit allows a bet/raise, compare
    PokerKit's (min, max) raise-to with pot_limit_bounds fed from the same state. last_raise_size is tracked by the
    table's own rule (a raise updates it only when it is at least the previous full raise).
    Returns (compared, mismatches, kinds) where kinds counts the situations covered.
    """
    rng = random.Random(seed)
    compared = 0
    mismatches = []
    kinds = {'open': 0, 'raise': 0, 'stack_capped': 0, 'all_in_for_less_than_min': 0, 'preflop': 0}
    for _ in range(hands):
        n = rng.randint(2, 6)
        stacks = [rng.choice([rng.randint(3, 40), rng.randint(40, 400), rng.randint(400, 4000)]) for _ in range(n)]
        st = _pokerkit_state(stacks, rng)
        street = st.street_index
        last_raise = 2
        steps = 0
        while st.status and st.actor_index is not None and steps < 200:
            steps += 1
            if st.street_index != street:
                street = st.street_index
                last_raise = 2
            i = st.actor_index
            current_bet = max(st.bets)
            if st.can_complete_bet_or_raise_to():
                pk = (st.min_completion_betting_or_raising_to_amount, st.max_completion_betting_or_raising_to_amount)
                b = pot_limit_bounds(pot_total=st.total_pot_amount, current_bet=current_bet, player_bet=st.bets[i],
                                     player_stack=st.stacks[i], last_raise_size=last_raise, min_bet=2)
                ours = (b['min_to'], b['max_to'])
                compared += 1
                kinds['open' if current_bet == 0 else 'raise'] += 1
                kinds['preflop'] += st.street_index == 0
                kinds['stack_capped'] += b['max_to'] == b['all_in_to']
                kinds['all_in_for_less_than_min'] += b['min_to'] == b['max_to'] == b['all_in_to']
                if ours != pk:
                    mismatches.append((pk, ours, st.total_pot_amount, list(st.bets), list(st.stacks), i, last_raise))
            r = rng.random()
            if st.can_complete_bet_or_raise_to() and r < 0.35:
                lo = st.min_completion_betting_or_raising_to_amount
                hi = st.max_completion_betting_or_raising_to_amount
                to = rng.choice([lo, hi, rng.randint(lo, hi)])
                if to - current_bet >= last_raise:
                    last_raise = to - current_bet
                st.complete_bet_or_raise_to(to)
            elif st.checking_or_calling_amount and st.can_fold() and r < 0.5:  # never fold when a check is free
                st.fold()
            else:
                st.check_or_call()
    return compared, mismatches, kinds


def test_bounds_match_pokerkit_pot_limit_omaha():
    pytest.importorskip('pokerkit')
    compared, mismatches, kinds = run_pokerkit_differential()
    print(f'pot-limit vs PokerKit: {compared} decisions compared, {len(mismatches)} mismatches, {kinds}')
    assert compared >= 1000, compared
    assert kinds['stack_capped'] > 0 and kinds['all_in_for_less_than_min'] > 0 and kinds['open'] > 0
    assert not mismatches, mismatches[:5]
