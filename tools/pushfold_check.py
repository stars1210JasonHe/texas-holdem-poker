"""Heads-up push/fold game: definition, closed-form toy game and an independent exact best response.

Pure Python, no numpy: this is the second code path that checks what tools/pushfold.py (the numpy solver) produces,
and the tests use it on the shipped poker_engine/data/pushfold_hu.json.

The game (SB-vs-BB jam/fold subgame, no ante). Effective stack S big blinds; SB has posted 0.5, BB 1.0.
SB either folds (SB net -0.5) or moves all in. Facing the shove the BB folds (SB net +1) or calls; a call puts S each
in the pot and the SB's net is S * (2 * E(A, B) - 1), where E(A, B) is the all-in equity of SB class A against BB
class B (ties count one half). Hand classes are dealt with probability p(A, B) proportional to the number of
card-disjoint combo pairs n(A, B) (card removal), and E(A, B) is the combo-weighted equity over exactly those pairs
and every board (tools/data/hu_allin_equity_169.json, exact enumeration).

Exploitability (NashConv) of a strategy pair (s, c), in bb per hand:
    max_s' u(s', c) - min_c' u(s, c')
where u is the SB's expected net. It is >= 0 and is 0 exactly at an equilibrium. Each best response is computed per
class: the SB shoves class A iff EV(shove | A) > EV(fold | A) against the fixed c; the BB calls class B iff
EV(call | B) > EV(fold | B) against the fixed s.
"""
import json
import os
from typing import Dict, List, Sequence, Tuple

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EQUITY_PATH = os.path.join(REPO, 'tools', 'data', 'hu_allin_equity_169.json')
PUSHFOLD_PATH = os.path.join(REPO, 'poker_engine', 'data', 'pushfold_hu.json')

RANKS = '23456789TJQKA'
BOARDS_PER_PAIR = 1712304   # C(48, 5): boards that miss both players' four hole cards


def class_names() -> List[str]:
    """The 169 classes in the fixed order: first rank from A down; within it the pair, then for each second rank
    from high to low the suited class before the offsuit one. AA, AKs, AKo, AQs, ..., A2o, KK, KQs, ..., 32o, 22."""
    out = []
    for hi in range(12, -1, -1):
        out.append(RANKS[hi] * 2)
        for lo in range(hi - 1, -1, -1):
            out.append(RANKS[hi] + RANKS[lo] + 's')
            out.append(RANKS[hi] + RANKS[lo] + 'o')
    return out


def load_equity(path: str = EQUITY_PATH) -> Tuple[List[List[float]], List[List[float]]]:
    """(p, E): p[a][b] the probability that SB holds class a and BB class b; E[a][b] SB's all-in equity."""
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    if d.get('classes') != class_names():
        raise ValueError('equity file: unexpected class order')
    n, num2 = d['pairs'], d['num2']
    total = sum(sum(row) for row in n)
    p = [[n[a][b] / total for b in range(169)] for a in range(169)]
    E = [[num2[a][b] / (2 * n[a][b] * d['boards_per_pair']) for b in range(169)] for a in range(169)]
    return p, E


def game_value(p, E, S: float, shove: Sequence[float], call: Sequence[float]) -> float:
    """SB's expected net (bb per hand) for SB shove probabilities `shove` and BB call probabilities `call`."""
    v = 0.0
    for a, pa in enumerate(p):
        s = shove[a]
        if s == 0:
            v += -0.5 * sum(pa)
            continue
        Ea = E[a]
        jam = 0.0
        for b, pab in enumerate(pa):
            c = call[b]
            jam += pab * ((1 - c) * 1.0 + c * S * (2 * Ea[b] - 1))
        v += (1 - s) * (-0.5 * sum(pa)) + s * jam
    return v


def best_response_sb(p, E, S: float, call: Sequence[float]) -> Tuple[float, List[float]]:
    """SB's best-response value against BB call probabilities, and the shove EV margin per class
    (EV(shove) - EV(fold), conditional on holding the class)."""
    value, margins = 0.0, []
    for a, pa in enumerate(p):
        w = sum(pa)
        ev_fold = -0.5
        ev_jam = sum(pab * ((1 - call[b]) + call[b] * S * (2 * E[a][b] - 1)) for b, pab in enumerate(pa)) / w
        margins.append(ev_jam - ev_fold)
        value += w * max(ev_jam, ev_fold)
    return value, margins


def best_response_bb(p, E, S: float, shove: Sequence[float]) -> Tuple[float, List[float]]:
    """SB's value when the BB best-responds to `shove`, and the BB's call EV margin per class
    (EV(call) - EV(fold) for the BB, over the hands where the SB shoved; 0 where the SB never shoves into it)."""
    value = sum(-0.5 * sum(p[a]) * (1 - shove[a]) for a in range(len(p)))
    margins = []
    for b in range(len(p)):
        reach = sum(p[a][b] * shove[a] for a in range(len(p)))
        # BB net: fold -1 per hand reached, call -S * (2E - 1)
        bb_fold = -reach
        bb_call = sum(p[a][b] * shove[a] * -S * (2 * E[a][b] - 1) for a in range(len(p)))
        margins.append((bb_call - bb_fold) / reach if reach > 0 else 0.0)
        value -= max(bb_call, bb_fold)      # SB value = - BB value on the shoved hands
    return value, margins


def exploitability(p, E, S: float, shove: Sequence[float], call: Sequence[float]) -> float:
    """NashConv in bb per hand (see module docstring)."""
    return best_response_sb(p, E, S, call)[0] - best_response_bb(p, E, S, shove)[0]


# ---------- the [0,1] jam-or-fold toy game (positive control) ----------

def toy_closed_form(S: float) -> Dict[str, float]:
    """Equilibrium of the continuous [0,1] jam-or-fold game with these blinds (SB 0.5, BB 1, stacks S):
    hands uniform on [0,1], the higher hand wins. Derivation (docs/bots_expert/PUSHFOLD.md):
      BB calls iff y >= b,  b = (S - 0.5) / (S + 1)       (SB hands below b are then indifferent)
      the SB's jam set has measure m = (1 - b) / (1 - k),  k = (S - 1) / (2 S)
      (every hand above b, plus bluffs below b of measure k * m, which make the BB indifferent at b)
      value to the SB  V = -0.5 (1 - m) - 0.5 k m + b (1 - b)."""
    b = (S - 0.5) / (S + 1)
    k = (S - 1) / (2 * S)
    m = (1 - b) / (1 - k)
    return {'call_threshold': b, 'jam_frequency': m, 'value': -0.5 * (1 - m) - 0.5 * k * m + b * (1 - b)}


def toy_game(n: int) -> Tuple[List[List[float]], List[List[float]]]:
    """The toy game discretised into n equally likely hand buckets (no card removal)."""
    p = [[1.0 / (n * n)] * n for _ in range(n)]
    E = [[1.0 if a > b else (0.5 if a == b else 0.0) for b in range(n)] for a in range(n)]
    return p, E


def load_pushfold(path: str = PUSHFOLD_PATH) -> Dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)
