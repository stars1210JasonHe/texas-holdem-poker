"""
Pot-limit betting arithmetic (PLO). Pure functions, no table state.

Rule: the largest raise is to call first and then raise by the size of the pot after the call:
    max raise-to = current bet + (pot before this street + all bets in front + amount to call)
               = current bet + (pot_total + amount to call)
where pot_total is every chip in the middle INCLUDING this street's bets and the actor's own bet (Table.pot already
counts it that way: _commit_chips adds each bet to self.pot as it is made).

Example (a test): pot 100 before this street, facing a bet of 50, nothing in yet -> 50 + (100 + 50 + 50) = 250.
Opening bet on an empty street: max bet = pot.
The minimum is unchanged from no-limit: a bet is at least min_bet (big blind), a raise is to at least
current bet + last full raise size. A player whose stack is short of the minimum may still go all-in for less.
"""

from typing import Dict, Sequence


def pot_limit_max_raise_to(pot_total: int, current_bet: int, player_bet: int = 0) -> int:
    """
    Largest legal total ("raise to") this street, ignoring the player's stack.
    pot_total: all chips in the middle including every bet on this street (Table.pot).
    current_bet: the highest bet on this street (Table.current_bet). player_bet: the actor's bet this street.
    With current_bet == 0 this is the max opening bet, i.e. the pot.
    """
    to_call = max(0, current_bet - player_bet)
    return current_bet + pot_total + to_call


def max_raise_to(pot_before_street: int, bets_in_front: Sequence[int], player_bet: int = 0) -> int:
    """
    The plan's form of the same rule. bets_in_front: the OTHER players' bets on this street (the actor's own bet goes
    in player_bet, e.g. the big blind). Equals pot_limit_max_raise_to(pot_before_street + sum(bets) + player_bet, ...).
    """
    current_bet = max(list(bets_in_front) + [player_bet])
    pot_total = pot_before_street + sum(bets_in_front) + player_bet
    return pot_limit_max_raise_to(pot_total, current_bet, player_bet)


def max_bet(pot: int) -> int:
    """Largest opening bet on a street nobody has bet yet: the pot."""
    return pot


def min_raise_to(current_bet: int, last_raise_size: int, min_bet: int) -> int:
    """Smallest legal total, the same rule as Table.min_raise_to (opening bet: min_bet)."""
    if current_bet == 0:
        return min_bet
    return current_bet + max(last_raise_size, min_bet)


def pot_limit_bounds(pot_total: int, current_bet: int, player_bet: int, player_stack: int,
                     last_raise_size: int, min_bet: int) -> Dict[str, int]:
    """
    Legal bet/raise totals for the actor under pot limit, stack included:
      {'min_to', 'max_to', 'all_in_to', 'to_call'}
    - all_in_to = player_bet + player_stack.
    - If the stack cannot reach min_to, the only bet/raise is all-in for less: min_to = max_to = all_in_to.
    - If the stack is below the pot-limit max, max_to = all_in_to (all-in for less than the pot is legal).
    - min_to is never above max_to (a pot smaller than min_bet still allows a min bet).
    Whether the actor may raise at all (e.g. already acted and only facing an incomplete all-in raise) stays the
    table's call, exactly as in no-limit; this function only gives the amounts.
    Also callable with min_to <= amount <= max_to as the legality check for a human bet.
    """
    all_in_to = player_bet + max(0, player_stack)
    to_call = max(0, current_bet - player_bet)
    lo = min_raise_to(current_bet, last_raise_size, min_bet)
    hi = max(lo, pot_limit_max_raise_to(pot_total, current_bet, player_bet))
    if all_in_to <= lo:
        lo = hi = all_in_to
    elif all_in_to < hi:
        hi = all_in_to
    return {'min_to': lo, 'max_to': hi, 'all_in_to': all_in_to, 'to_call': to_call}


def clamp_raise_to(amount: int, bounds: Dict[str, int]) -> int:
    """Bot helper: move a desired raise-to into [min_to, max_to] (the strict=False path of Table._execute_action)."""
    return max(bounds['min_to'], min(int(amount), bounds['max_to']))
