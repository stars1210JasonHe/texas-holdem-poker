"""Heads-up push/fold equilibrium for effective stacks 1-25 bb (our own code, MIT; no third-party chart data).

    uv run --no-project --with numpy python tools/pushfold.py equity [--workers 6]   # ~10 CPU-min, writes the cache
    uv run --no-project --with numpy python tools/pushfold.py toy [--buckets 200]    # positive control
    uv run --no-project --with numpy python tools/pushfold.py solve [--workers 6]    # writes pushfold_hu.json

numpy is needed by this generator only; the app and its tests do not import it.

1. `equity`: the 169 x 169 all-in equity matrix, exact and combo-weighted with card removal. For every class pair
   (A, B) it sums, over every ordered pair of card-disjoint combos (a in A, b in B) and every 5-card board that
   misses all four hole cards, 2 for a win of a, 1 for a tie. Boards are enumerated once per suit-isomorphism class
   (134,459 classes of the 2,598,960 boards, each weighted by its class size): the class-level sums are invariant
   under a suit permutation because every hand class is a union of suit orbits. Hands are ranked by a vectorised
   7-card evaluator (`rank7`), checked against the engine's own evaluator (poker_engine.equity.eval7) by `selftest`.
   Output: tools/data/hu_allin_equity_169.json with integer counts `pairs` n(A, B) and `num2`, so
   E(A, B) = num2 / (2 * n * C(48, 5)) exactly. Check built in: num2(A, B) + num2(B, A) = 2 n C(48, 5) for every pair.
2. `solve`: CFR+ (regret matching+, alternating updates, linearly weighted average strategy) on the SB-vs-BB jam/fold
   game of tools/pushfold_check.py, per stack 1.0, 1.5, ..., 25.0, until the solver's own exploitability is below
   --tol; the probabilities are then rounded to 6 decimals and the exploitability that goes into the file is
   recomputed on the ROUNDED strategy by tools/pushfold_check.py (pure Python, separate code path).
3. `toy`: the same solver on the discretised [0,1] jam-or-fold game, compared with its closed form.
"""
import argparse
import itertools
import json
import os
import subprocess
import sys
import time
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
from tools import pushfold_check as chk  # noqa: E402

CLASSES = chk.class_names()
CLASS_INDEX = {c: i for i, c in enumerate(CLASSES)}
STACKS = [x / 2 for x in range(2, 51)]          # 1.0 .. 25.0 step 0.5


# ---------- cards and combos ----------
# card = rank * 4 + suit, rank 0..12 for 2..A

def combos():
    return [(c1, c2) for c1 in range(52) for c2 in range(c1 + 1, 52)]


def combo_class(c1: int, c2: int) -> int:
    r1, r2 = c1 >> 2, c2 >> 2
    hi, lo = max(r1, r2), min(r1, r2)
    if hi == lo:
        name = chk.RANKS[hi] * 2
    else:
        name = chk.RANKS[hi] + chk.RANKS[lo] + ('s' if (c1 & 3) == (c2 & 3) else 'o')
    return CLASS_INDEX[name]


# ---------- vectorised 7-card evaluator ----------

def _tables():
    m = np.arange(8192)
    bits = ((m[:, None] >> np.arange(13)[None, :]) & 1).astype(bool)          # (8192, 13)
    # i-th highest set bit (0..4), -1 when fewer bits
    top = np.full((5, 8192), -1, dtype=np.int64)
    for v in range(8192):
        hs = [r for r in range(12, -1, -1) if v >> r & 1][:5]
        for i, r in enumerate(hs):
            top[i, v] = r
    straight = np.full(8192, -1, dtype=np.int64)
    for hi in range(12, 3, -1):
        need = 0b11111 << (hi - 4)
        hit = (m & need) == need
        straight[(straight < 0) & hit] = hi
    wheel = (1 << 12) | 0b1111
    straight[(straight < 0) & ((m & wheel) == wheel)] = 3
    return top, straight, bits


TOP, STRAIGHT, _BITS = _tables()
POW = 1 << np.arange(13)


def _enc(cat, d0, d1, d2, d3, d4):
    return (((((cat * 16 + d0 + 1) * 16 + d1 + 1) * 16 + d2 + 1) * 16 + d3 + 1) * 16 + d4 + 1)


def rank7(hands: np.ndarray) -> np.ndarray:
    """hands (N, 7) card ints -> (N,) int64, larger is better, equal for equal hands."""
    r = hands >> 2
    s = hands & 3
    onehot = r[:, :, None] == np.arange(13)[None, None, :]                       # (N, 7, 13)
    cnt = onehot.sum(1)                                                          # (N, 13)
    rmask = (cnt > 0) @ POW
    m4 = (cnt == 4) @ POW
    m3 = (cnt == 3) @ POW
    m2 = (cnt == 2) @ POW
    scnt = (s[:, :, None] == np.arange(4)[None, None, :]).sum(1)                 # (N, 4)
    fsuit = scnt.argmax(1)
    has_flush = scnt.max(1) >= 5
    fmask = ((onehot & (s == fsuit[:, None])[:, :, None]).any(1)) @ POW
    fmask = np.where(has_flush, fmask, 0)

    n = len(hands)
    val = np.zeros(n, dtype=np.int64)
    # high card
    t = TOP[:, rmask]
    val = _enc(0, t[0], t[1], t[2], t[3], t[4])
    # one pair
    p = TOP[0, m2]
    rest = rmask & ~np.where(p >= 0, 1 << np.maximum(p, 0), 0)
    k = TOP[:, rest]
    val = np.where(m2 > 0, _enc(1, p, p, k[0], k[1], k[2]), val)
    # two pair (best two pairs; kicker may be a third pair's rank)
    p2 = TOP[1, m2]
    two = p2 >= 0
    rest2 = rmask & ~(1 << np.maximum(p, 0)) & ~np.where(two, 1 << np.maximum(p2, 0), 0)
    k2 = TOP[0, rest2]
    val = np.where(two, _enc(2, p, p, p2, p2, k2), val)
    # trips
    tr = TOP[0, m3]
    rest3 = rmask & ~np.where(tr >= 0, 1 << np.maximum(tr, 0), 0)
    k3 = TOP[:, rest3]
    val = np.where(m3 > 0, _enc(3, tr, tr, tr, k3[0], k3[1]), val)
    # straight
    st = STRAIGHT[rmask]
    val = np.where(st >= 0, _enc(4, st, -1, -1, -1, -1), val)
    # flush
    ft = TOP[:, fmask]
    val = np.where(has_flush, _enc(5, ft[0], ft[1], ft[2], ft[3], ft[4]), val)
    # full house: best trips + best other pair-or-trips
    tr2 = TOP[1, m3]
    pair_for_fh = np.maximum(np.where(tr2 >= 0, tr2, -1), TOP[0, m2])
    fh = (m3 > 0) & (pair_for_fh >= 0)
    val = np.where(fh, _enc(6, tr, tr, tr, pair_for_fh, pair_for_fh), val)
    # quads
    q = TOP[0, m4]
    restq = rmask & ~np.where(q >= 0, 1 << np.maximum(q, 0), 0)
    val = np.where(m4 > 0, _enc(7, q, q, q, q, TOP[0, restq]), val)
    # straight flush
    sf = STRAIGHT[fmask]
    val = np.where(has_flush & (sf >= 0), _enc(8, sf, -1, -1, -1, -1), val)
    return val


def selftest(samples: int = 200_000, seed: int = 7) -> dict:
    """Compare rank7 with the engine's eval7 on random 7-card hands: every pairwise order must agree."""
    from poker_engine.equity import eval7
    rng = np.random.default_rng(seed)
    hands = np.array([rng.permutation(52)[:7] for _ in range(samples)])
    mine = [int(x) for x in rank7(hands)]
    ref = [eval7([int((c >> 2) + 2) * 4 + int(c & 3) for c in h]) for h in hands]
    sign = lambda x, y: (x > y) - (x < y)
    # compare every hand with the next one, and with a random partner: the order must agree every time
    js = [int(j) for j in rng.integers(0, samples, samples)]
    disagree = sum(sign(mine[i], mine[i - 1]) != sign(ref[i], ref[i - 1]) for i in range(1, samples))
    disagree += sum(sign(mine[i], mine[j]) != sign(ref[i], ref[j]) for i, j in enumerate(js))
    ties = sum(mine[i] == mine[j] for i, j in enumerate(js))
    # the global order: sorting by our value and by the engine's tuple must give the same distinct-value ranks
    distinct_mine, distinct_ref = len(set(mine)), len(set(ref))
    return {'hands': samples, 'comparisons': 2 * samples - 1, 'disagreements': int(disagree),
            'ties_among_random_pairs': ties, 'distinct_values_ours': distinct_mine,
            'distinct_values_engine': distinct_ref}


# ---------- equity enumeration ----------

def canonical_boards():
    """One representative per suit-isomorphism class of 5-card boards, with the class sizes."""
    boards = np.fromiter(itertools.chain.from_iterable(itertools.combinations(range(52), 5)),
                         dtype=np.int64).reshape(-1, 5)
    masks = np.zeros((len(boards), 4), dtype=np.int64)
    for j in range(5):
        c = boards[:, j]
        np.add.at(masks, (np.arange(len(boards)), c & 3), 1 << (c >> 2))
    masks = -np.sort(-masks, axis=1)
    key = (masks[:, 0] << 39) | (masks[:, 1] << 26) | (masks[:, 2] << 13) | masks[:, 3]
    _, first, counts = np.unique(key, return_index=True, return_counts=True)
    return boards[first], counts


_W = {}


def _init_worker():
    cb = combos()
    c = np.array(cb, dtype=np.int64)
    member = np.zeros((1326, 169), dtype=np.float32)
    for i, (c1, c2) in enumerate(cb):
        member[i, combo_class(c1, c2)] = 1
    cardsets = np.zeros((1326, 52), dtype=bool)
    cardsets[np.arange(1326), c[:, 0]] = True
    cardsets[np.arange(1326), c[:, 1]] = True
    compat = ~(cardsets.astype(np.int32) @ cardsets.T.astype(np.int32)).astype(bool)   # disjoint combos
    cls = member.argmax(1)
    card_combos = np.array([np.nonzero(cardsets[:, x])[0] for x in range(52)])          # (52, 51)
    _W.update(combos=c, member=member, cardsets=cardsets, compat=compat.astype(np.float32), cls=cls,
              card_combos=card_combos)


def _board_counts_direct(board):
    """Reference (slow): the per-board class sums from the full combo-by-combo matrix."""
    c, member, cardsets, compat = _W['combos'], _W['member'], _W['cardsets'], _W['compat']
    idx = np.nonzero(~cardsets[:, board].any(1))[0]
    r = rank7(np.concatenate([c[idx], np.broadcast_to(board, (len(idx), 5))], axis=1))
    v = (2 * (r[:, None] > r[None, :]) + (r[:, None] == r[None, :])).astype(np.float32)
    v *= compat[np.ix_(idx, idx)]
    m = member[idx]
    return np.rint(m.T @ (v @ m)).astype(np.int64)


def _board_counts(board):
    """Per-board class sums of 2*win + tie over card-disjoint combo pairs, in O(combos * classes):
    count against every valid combo by sorting, then subtract the pairs that share a card (each such pair other
    than a combo with itself shares exactly one card, so it is counted once in that card's group)."""
    c, member, cardsets, cls, card_combos = _W['combos'], _W['member'], _W['cardsets'], _W['cls'], _W['card_combos']
    valid = ~cardsets[:, board].any(1)
    idx = np.nonzero(valid)[0]
    r = rank7(np.concatenate([c[idx], np.broadcast_to(board, (len(idx), 5))], axis=1))
    values, v = np.unique(r, return_inverse=True)       # dense hand values 0..u-1
    u = len(values)
    counts = np.bincount(cls[idx] * u + v, minlength=169 * u).reshape(169, u).astype(np.float32)
    below_eq = np.cumsum(counts, axis=1)                  # class B combos with value <= v
    below = below_eq - counts                             # ... with value < v
    # 2*wins + ties of class A against class B over all valid combo pairs = sum_v count_A(v) * (below + below_eq)
    total = np.rint(counts @ (below + below_eq).T).astype(np.int64)
    # pairs sharing one card
    rank_full = np.zeros(1326, dtype=np.int64)
    rank_full[idx] = r
    off = np.ones(52, dtype=bool)
    off[board] = False
    groups = card_combos[off]
    groups = groups[valid[groups]].reshape(off.sum(), -1)          # (47, 46)
    R = rank_full[groups]
    V = 2 * (R[:, :, None] > R[:, None, :]) + (R[:, :, None] == R[:, None, :])
    V[:, np.arange(V.shape[1]), np.arange(V.shape[1])] = 0
    CA = cls[groups]
    key = (CA[:, :, None] * 169 + CA[:, None, :]).ravel()
    corr = np.bincount(key, weights=V.ravel(), minlength=169 * 169).reshape(169, 169)
    # each combo against itself: a tie (1)
    self_ = np.bincount(cls[idx] * 170, minlength=169 * 169).reshape(169, 169)
    return total - np.rint(corr).astype(np.int64) - self_


def _board_block(args):
    boards, weights = args
    if not _W:
        _init_worker()
    acc = np.zeros((169, 169), dtype=np.int64)
    for board, w in zip(boards, weights):
        acc += int(w) * _board_counts(board)
    return acc


def compute_equity(workers: int, out_path: str):
    t0 = time.time()
    boards, weights = canonical_boards()
    print(f'{len(boards)} canonical boards (weights sum {int(weights.sum())})', flush=True)
    blocks = [(boards[i:i + 500], weights[i:i + 500]) for i in range(0, len(boards), 500)]
    acc = np.zeros((169, 169), dtype=np.int64)
    with Pool(workers, initializer=_init_worker) as pool:
        for i, a in enumerate(pool.imap_unordered(_board_block, blocks)):
            acc += a
            if i % 20 == 0:
                print(f'  block {i + 1}/{len(blocks)}  {time.time() - t0:.0f}s', flush=True)
    _init_worker()
    m = _W['member']
    pairs = np.rint(m.T @ _W['compat'] @ m).astype(np.int64)
    total = 2 * pairs * chk.BOARDS_PER_PAIR
    sym = acc + acc.T
    bad = int((sym != total).sum())
    print(f'symmetry check num2(A,B)+num2(B,A) == 2 n(A,B) C(48,5): {bad} mismatching cells', flush=True)
    if bad:
        raise SystemExit('equity symmetry check failed')
    d = {'classes': CLASSES, 'boards_per_pair': chk.BOARDS_PER_PAIR,
         'pairs': pairs.tolist(), 'num2': acc.tolist(),
         'meta': {'generator': 'tools/pushfold.py equity',
                  'method': 'exact: every card-disjoint combo pair and every board missing all four hole cards; '
                            'boards by suit-isomorphism class (134459 classes, weighted by class size); '
                            'num2 = 2*wins + ties of the row class, summed; E = num2 / (2 * pairs * boards_per_pair)',
                  'evaluator': 'tools/pushfold.py rank7 (checked against poker_engine.equity.eval7 by selftest)',
                  'numpy': np.__version__, 'seconds': round(time.time() - t0)}}
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(d, f, separators=(',', ':'))
        f.write('\n')
    print(f'wrote {out_path} in {time.time() - t0:.0f}s', flush=True)


# ---------- solver ----------

def cfr_plus(p: np.ndarray, E: np.ndarray, S: float, tol: float = 1e-5, max_iter: int = 2_000_000,
             check_every: int = 1000):
    """CFR+ on the jam/fold game. Returns (avg shove, avg call, iterations, own exploitability estimate)."""
    K = len(p)
    U = S * (2 * E - 1)                  # SB net when called
    PU = p * U
    rowsum = p.sum(1)
    Rs = np.zeros((K, 2))                # SB regrets: [fold, shove]
    Rc = np.zeros((K, 2))                # BB regrets: [fold, call]
    avg_s = np.zeros(K)
    avg_c = np.zeros(K)
    wsum = 0.0

    def rm(R):
        pos = np.maximum(R, 0)
        tot = pos.sum(1)
        return np.where(tot > 0, pos[:, 1] / np.where(tot > 0, tot, 1), 0.5)

    def nashconv(s, c):
        v_jam = p @ (1 - c) + PU @ c
        v_fold = -0.5 * rowsum
        br_sb = np.maximum(v_jam, v_fold).sum()
        reach = p.T @ s                                   # per BB class
        sb_if_call = PU.T @ s
        br_bb = (-0.5 * rowsum * (1 - s)).sum() + np.minimum(reach, sb_if_call).sum()
        return br_sb - br_bb

    s = rm(Rs)
    c = rm(Rc)
    it = 0
    expl = float('inf')
    while it < max_iter:
        it += 1
        # SB update against the current BB strategy
        v_jam = p @ (1 - c) + PU @ c
        v_fold = -0.5 * rowsum
        v = s * v_jam + (1 - s) * v_fold
        Rs[:, 0] = np.maximum(Rs[:, 0] + v_fold - v, 0)
        Rs[:, 1] = np.maximum(Rs[:, 1] + v_jam - v, 0)
        s = rm(Rs)
        # BB update against the new SB strategy (BB maximises minus the SB's value)
        bb_fold = -(p.T @ s)
        bb_call = -(PU.T @ s)
        vb = c * bb_call + (1 - c) * bb_fold
        Rc[:, 0] = np.maximum(Rc[:, 0] + bb_fold - vb, 0)
        Rc[:, 1] = np.maximum(Rc[:, 1] + bb_call - vb, 0)
        c = rm(Rc)
        w = it
        avg_s += w * s
        avg_c += w * c
        wsum += w
        if it % check_every == 0:
            expl = nashconv(avg_s / wsum, avg_c / wsum)
            if expl < tol:
                break
    return avg_s / wsum, avg_c / wsum, it, float(expl)


def solve_stack(args):
    S, tol = args
    p, E = _game()
    t0 = time.time()
    s, c, it, own = cfr_plus(p, E, S, tol)
    s6 = [round(float(x), 6) for x in s]
    c6 = [round(float(x), 6) for x in c]
    pl, El = p.tolist(), E.tolist()
    expl = chk.exploitability(pl, El, S, s6, c6)
    return {'stack': S, 'shove': s6, 'call': c6, 'iterations': it, 'solver_expl': own,
            'exploitability': expl, 'value': chk.game_value(pl, El, S, s6, c6), 'seconds': time.time() - t0}


_GAME = {}


def _game():
    if not _GAME:
        p, E = chk.load_equity()
        _GAME['p'], _GAME['E'] = np.array(p), np.array(E)
    return _GAME['p'], _GAME['E']


def non_monotone(table: dict, threshold: float = 0.01):
    """Classes whose probability RISES as the stack grows (by more than threshold between neighbouring stacks)."""
    out = []
    keys = sorted(table, key=float)
    for i, name in enumerate(CLASSES):
        rises = [[keys[j - 1], keys[j]] for j in range(1, len(keys))
                 if table[keys[j]][i] - table[keys[j - 1]][i] > threshold]
        if rises:
            out.append({'class': name, 'rises': rises})
    return out


def write_pushfold(results, out_path: str, toy: dict, commit: str, tol: float):
    key = lambda S: f'{S:.1f}'
    sb = {key(r['stack']): r['shove'] for r in results}
    bb = {key(r['stack']): r['call'] for r in results}
    d = {'schema': 1, 'blinds': {'sb': 0.5, 'bb': 1.0, 'ante': 0},
         'stacks_bb': [r['stack'] for r in results],
         'classes': CLASSES,
         'sb_shove': sb, 'bb_call': bb,
         'exploitability_bb': {key(r['stack']): float(f"{r['exploitability']:.3g}") for r in results},
         'meta': {'generator': 'tools/pushfold.py', 'commit': commit,
                  'equity': 'exact, combo-weighted, card removal (tools/data/hu_allin_equity_169.json)',
                  'game': 'SB 0.5, BB 1.0, no ante; SB shoves all in or folds; BB calls or folds; '
                          'stacks_bb = effective stack INCLUDING the posted blind (at 10 bb an SB shove puts in '
                          '9.5 bb more and a BB call puts in 9 bb more)',
                  'solver': f'CFR+ (alternating, linear averaging) until its own NashConv < {tol}; '
                            'probabilities rounded to 6 decimals',
                  'exploitability': 'NashConv in bb per hand: SB best-response gain plus BB best-response gain, '
                                    'each against the other side\'s strategy as ROUNDED in this file, from the '
                                    'independent pure-Python best response in tools/pushfold_check.py; '
                                    'target <= 0.001 at every stack',
                  'iterations': {key(r['stack']): r['iterations'] for r in results},
                  'sb_value_bb': {key(r['stack']): round(r['value'], 6) for r in results},
                  'toy_control': toy,
                  'non_monotone_threshold': 0.01,
                  'non_monotone': {'sb_shove': non_monotone(sb), 'bb_call': non_monotone(bb)},
                  'numpy': np.__version__}}
    with open(out_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(d, f, separators=(',', ':'))
        f.write('\n')


def toy_control(buckets: int, stacks=(2.0, 5.0, 10.0, 20.0), tol: float = 1e-6) -> dict:
    """Solve the discretised toy game and compare with the closed form. The jam frequency and call threshold
    of an n-bucket game can differ from the continuous ones by O(1/n); we allow 2/n."""
    out = {'buckets': buckets, 'allowed_error': 2 / buckets, 'stacks': {}}
    ok = True
    for S in stacks:
        pl, El = chk.toy_game(buckets)
        s, c, it, own = cfr_plus(np.array(pl), np.array(El), S, tol=tol, check_every=200)
        cf = chk.toy_closed_form(S)
        got = {'jam_frequency': float(s.mean()), 'call_threshold': float(1 - c.mean()),
               'value': chk.game_value(pl, El, S, s.tolist(), c.tolist())}
        err = {k: abs(got[k] - cf[k]) for k in cf}
        pass_ = all(err[k] <= 2 / buckets for k in ('jam_frequency', 'call_threshold')) and \
            err['value'] <= 2 * S / buckets
        ok &= pass_
        out['stacks'][f'{S:.1f}'] = {'closed_form': cf, 'solver': got, 'abs_error': err, 'iterations': it,
                                     'exploitability': chk.exploitability(pl, El, S, s.tolist(), c.tolist()),
                                     'pass': pass_}
    out['pass'] = ok
    return out


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['equity', 'selftest', 'toy', 'solve'])
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--buckets', type=int, default=200)
    ap.add_argument('--tol', type=float, default=1e-5)
    ap.add_argument('--out')
    ap.add_argument('--stacks', help='comma list (default 1.0..25.0 step 0.5)')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        print(json.dumps(selftest(), indent=1))
    elif a.cmd == 'equity':
        compute_equity(a.workers, a.out or chk.EQUITY_PATH)
    elif a.cmd == 'toy':
        print(json.dumps(toy_control(a.buckets), indent=1))
    elif a.cmd == 'solve':
        toy = toy_control(a.buckets)
        print('toy control pass:', toy['pass'], flush=True)
        stacks = [float(x) for x in a.stacks.split(',')] if a.stacks else STACKS
        commit = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO, capture_output=True,
                                encoding='utf-8').stdout.strip()
        with Pool(a.workers) as pool:
            results = []
            for r in pool.imap(solve_stack, [(S, a.tol) for S in stacks]):
                print(f"  {r['stack']:5.1f} bb: {r['iterations']} it, solver {r['solver_expl']:.2e}, "
                      f"independent {r['exploitability']:.2e} bb, SB value {r['value']:+.4f}, "
                      f"{r['seconds']:.0f}s", flush=True)
                results.append(r)
        write_pushfold(results, a.out or chk.PUSHFOLD_PATH, toy, commit, a.tol)
        print('worst exploitability', max(r['exploitability'] for r in results))


if __name__ == '__main__':
    main()
