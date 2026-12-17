"""Bot level strength per variant: duplicate heads-up matches, bb/100 with a 95% confidence interval.

    python tests/bench_variant_levels.py OUT.json [--variants nlhe,short_deck,plo] [--deals 400] [--chunks 1]
                                         [--seed 1] [--workers 6] [--stack-bb 100]
                                         [--pairs advanced:intermediate,intermediate:beginner,advanced:beginner]

Same method as tests/bench_bot_strength.py, for any variant: two levels play heads-up; each deal is played twice
with seats AND hole cards swapped and the same board (the deck order is fixed by a per-deal seed), which cancels
most card luck. Both stacks are reset to --stack-bb big blinds (default 100; Short Deck: button blinds) before every
hand. The unit of the sample is the deal (two hands): mean and standard error over deals, scaled to bb per 100
hands; the 95% CI is mean +- 1.96 SE (normal approximation; deals are independent, hundreds to thousands per pair).

Each (variant, pair) is split into --chunks seeded chunks (seed derived from --seed, the chunk index and the pair),
run in parallel processes; results do not depend on --workers. The bot threshold profile in force is whatever
poker_engine.bot_thresholds loads (POKER_BOT_THRESHOLDS env var for an override file), recorded in the output.

A side of a pair is a level name, optionally with options after slashes (EXPERT only):
    expert/switch=20       SB push/fold up to 20 bb effective (default: POKER_EXPERT_SWITCH_BB, 12)
    expert/permuted=7      negative control: every table lookup reads the row of another class
                           (poker_engine.expert_tables.permutation(7))
    expert/river=1         live river solve on (needs POKER_PFSOLVE = the pfsolve binary, else it plays river=0);
                           expert/river=0 off (the bench default, see below); expert/river=scrambled the negative control of
                           docs/bots_expert/EXPECTED_RIVER.md (the same solve fed a wrong board)
    expert/ranges=narrow   the river solve's ranges narrowed by the flop and turn actions
                           (docs/bots_expert/EXPECTED_RANGE.md); ranges=chart (the default) the preflop-chart
                           ranges; ranges=scrambled the C-range negative control (narrowed on a wrong flop/turn)
    Bench defaults: an EXPERT spec that does not name sixmax, river or riverbet, with the matching setting
    (POKER_EXPERT_6MAX, POKER_EXPERT_RIVER, POKER_EXPERT_RIVER_BET) unset, plays sixmax=0, river=0, riverbet=solver:
    the game's defaults before 2026-12-17, so the arm strings of every results file written before then keep their
    meaning. The game's defaults since then are sixmax=1, river=1, riverbet=advanced
    (docs/bots_expert/RESULTS_RIVER_DEFAULT.md); name them in the spec to play them here.
    expert/sixmax=1        6-max: read the 6-max preflop charts and solve 6-max rivers with two live players
                           (docs/bots_expert/EXPECTED_MULTIWAY.md); sixmax=0 off (the bench default, see below)
    expert/riverbet=advanced  with the river solve on: a river decision with nothing to call is ADVANCED's (bet/check
                           and size), the solve decides only when facing a bet
                           (docs/bots_expert/EXPECTED_RIVER_FIRST_BET.md); riverbet=solver (the bench default, see below) as before
    expert/ranges=freq     6-max: on the "called one open" line, the opponent's range from its observed preflop
                           frequencies when the gate lets it in (docs/bots_expert/EXPECTED_FREQ_RANGE.md);
                           ranges=oracle the same line from INTERMEDIATE's own preflop rule (a diagnostic; --seats 6
                           refuses it unless --field is intermediate)
The chunk seeds depend on the full side strings, so `expert` and `expert/switch=20` get different deals.

--seats 6 (docs/bots_expert/EXPECTED_MULTIWAY.md): 6-max paired replay of one hero seat. Each --pairs item is
TREATMENT[+TREATMENT...]:CONTROL and --field is the side spec of the five other seats. A deal is one seed played with
the hero in seat s and in seat s+3 (s = deal index mod 3; seat 0 is the button), once in the control world and once
in each treatment world, from the same global random seed and the same opponent-model memory (a snapshot after
--warmup unscored hands, restored before every hand). Per deal and treatment x = sum over the two hands of
(treatment hero net - control hero net) in bb; bb/100 = 50 mean(x) per 100 hero hands, 95% CI mean +- 1.96 x 50 x
sd / sqrt(deals). Treatment worlds are played only for hands where the control hero faced a river decision with two
live players (unless --replay-all), so a treatment may then differ from the control only in the river options;
every --verify-every-th deal is played in all worlds and a hand without such a decision must match the control
exactly (pairing_mismatches). Chunk seeds depend on the variant, field and control, not on the treatments, so all
treatments of a run play the same deals and their differences are reported paired.
--range-fit (6 seats, docs/bots_expert/EXPECTED_RANGE_FIT.md): read-only; per treatment world and hand, how well the
opponent ranges of the hero's first solved river decision fit the opponent's actual hand (tests/range_fit.py).
With a ranges=freq treatment the hero of every world counts the field's preflop actions at chart nodes vs one open
(the counts are part of the opponent-model memory, so they follow the warm-up and snapshot rule).
--sample-check (6 seats, docs/bots_expert/EXPECTED_FREQ_RANGE.md): plays only the warm-up of chunk 0 of each run
(the same hands as the scored run's chunk 0) and reports those counts per opponent (n, calls, raises).
--loss-source (6 seats, docs/bots_expert/EXPECTED_LOSS_SOURCE.md): read-only; one record per hero hand and world (net,
position, preflop line, how the hand ended, source of the hero's last decision, the hero's river actions), and the
split of the absolute and the paired results over those labels (tests/loss_source.py).
--reference SPEC (6 seats): one more world whose hero is SPEC, played on every hand (not pairing-checked: it may
differ before the river), reported as control minus reference per deal.

Reported, not used for any pass/fail (new, untested estimator): `allin_adjusted`, the same bb/100 with an all-in
EV adjustment (a control variate). When both players are all in before the river (no more betting possible), the
realised result of that hand is replaced by its expectation over the remaining board: equity * 2m - m for the
first-named side, m = the smaller total investment this hand, equity from poker_engine.equity.equity_vs_known
(exact over the runouts after the flop, 2000 sampled boards preflop, with a private RNG so the game is unchanged).
"""
import argparse
import contextlib
import copy
import io
import json
import math
import os
import random
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

BB = 20
STACK = 100 * BB


def make_bot(player_id, name, spec, stack):
    """A Bot from a side spec ('advanced', 'expert/switch=20/permuted=7')."""
    from poker_engine.bot import Bot, BotLevel
    level, *opts = spec.split('/')
    bot = Bot(player_id, name, stack, BotLevel(level))
    permuted = None
    for opt in opts:
        key, _, value = opt.partition('=')
        if level != 'expert' or key not in ('switch', 'permuted', 'river', 'ranges', 'sixmax', 'riverbet'):
            raise ValueError(f'unknown option {opt!r} for {level}')
        if key == 'sixmax':
            if value not in ('0', '1'):
                raise ValueError(f'sixmax={value!r}: use 0 or 1')
            bot.expert_sixmax = value == '1'
        elif key == 'switch':
            bot.expert_switch_bb = float(value)
        elif key == 'river':
            modes = {'1': 'on', '0': 'off', 'scrambled': 'scrambled'}
            if value not in modes:
                raise ValueError(f'river={value!r}: use 1, 0 or scrambled')
            bot.expert_river = modes[value]
        elif key == 'riverbet':
            if value not in ('solver', 'advanced'):
                raise ValueError(f'riverbet={value!r}: use solver or advanced')
            bot.expert_river_bet = value
        elif key == 'ranges':
            if value not in ('chart', 'narrow', 'scrambled', 'freq', 'oracle'):
                raise ValueError(f'ranges={value!r}: use chart, narrow, scrambled, freq or oracle')
            bot.expert_river_ranges = value
        else:
            permuted = int(value)
    if level == 'expert':
        # bench defaults (module docstring): the game's defaults before 2026-12-17 where the spec and the setting
        # are both silent, so earlier arm strings keep their meaning
        if bot.expert_sixmax is None and 'POKER_EXPERT_6MAX' not in os.environ:
            bot.expert_sixmax = False
        if bot.expert_river is None and 'POKER_EXPERT_RIVER' not in os.environ:
            bot.expert_river = 'off'
        if bot.expert_river_bet is None and 'POKER_EXPERT_RIVER_BET' not in os.environ:
            bot.expert_river_bet = 'solver'
    if permuted is not None:
        from poker_engine import expert_tables
        extra = expert_tables.sixmax_dirs() if bot.expert_sixmax else None
        bot.expert_tables = expert_tables.ExpertTables(permutation=expert_tables.permutation(permuted),
                                                       extra_dirs=extra)
    return bot


def _allin_snapshot(t, first, second):
    """Called after every bot action: the first time both players are committed and no more betting is possible."""
    from poker_engine.player import PlayerStatus
    def hook(_player):
        if t._allin is not None:
            return
        live = [p for p in (first, second) if p.status != PlayerStatus.FOLDED]
        if len(live) != 2 or not any(p.status == PlayerStatus.ALL_IN for p in live):
            return
        can_act = [p for p in live if p.status == PlayerStatus.PLAYING and p.chips > 0]
        if len(can_act) > 1 or any(p.current_bet < t.current_bet for p in can_act):
            return
        t._allin = {'board': list(t.community_cards), 'holes': [list(first.hole_cards), list(second.hole_cards)],
                    'invested': [first.total_bet, second.total_bet]}
    return hook


def _allin_ev(snap, deck_seed, variant=None):
    """Expected net chips of the first player from the snapshot (see module docstring)."""
    from poker_engine.equity import equity_vs_known
    if snap is None:
        return None
    rng = random.Random(deck_seed * 7 + 1)
    eq = equity_vs_known(snap['holes'][0], [snap['holes'][1]], snap['board'], max_boards=2000, rng=rng,
                         variant=variant)
    m = min(snap['invested'])
    return eq * 2 * m - m


def _play_hand(table_cls, variant, first, second, deck_seed, stack=STACK):
    """One hand; returns (first net, second net, finished, first's all-in-adjusted net)."""
    from poker_engine.table import GameStage
    t = table_cls('bench', 'bench', BB // 2, BB, 2, stack, variant=variant)
    t._allin = None
    t.on_bot_action = _allin_snapshot(t, first, second)
    with contextlib.redirect_stdout(io.StringIO()):
        for bot in (first, second):
            bot.chips = stack
            t.add_player(bot)
        state = random.getstate()
        random.seed(deck_seed)
        t.start_new_hand()
        random.setstate(state)
        guard = 0
        while t.game_stage != GameStage.FINISHED and guard < 40:
            guard += 1
            t.process_bot_actions()
        finished = t.game_stage == GameStage.FINISHED
    net = first.chips - stack
    ev = _allin_ev(t._allin, deck_seed, t.variant)
    return net, second.chips - stack, finished, (net if ev is None else ev)


def run_chunk(variant_name, level_a, level_b, deals, seed, chunk, stack_bb=100):
    """One chunk of a pair: `deals` duplicate deals; returns the per-deal results (bb won by level_a)."""
    time.sleep = lambda s: None
    from poker_engine.table import Table
    from poker_engine.variant import Variant
    from poker_engine import bot_thresholds
    variant = Variant.by_name(variant_name)
    stack = int(round(stack_bb * BB))
    chunk_seed = seed * 1_000_003 + chunk * 7919 + zlib.crc32(f'{variant_name}:{level_a}:{level_b}'.encode())
    rng = random.Random(chunk_seed)
    random.seed(chunk_seed)
    a, b = make_bot('a', 'A', level_a, stack), make_bot('b', 'B', level_b, stack)
    results, adjusted, unfinished, conserved_bad, allins = [], [], 0, 0, 0
    t0 = time.perf_counter()
    for _ in range(deals):
        deck_seed = rng.randrange(1 << 30)
        a1, b1, f1, e1 = _play_hand(Table, variant, a, b, deck_seed, stack)
        b2, a2, f2, e2b = _play_hand(Table, variant, b, a, deck_seed, stack)
        e2 = -e2b                      # the second hand's adjustment is computed for its first player, b
        unfinished += (not f1) + (not f2)
        conserved_bad += (a1 + b1 != 0) + (a2 + b2 != 0)
        allins += (e1 != a1) + (e2b != b2)
        results.append((a1 + a2) / BB)
        adjusted.append((e1 + e2) / BB)
    stats = {side: dict(bot.expert_stats) for side, bot in (('a', a), ('b', b))}
    times = {side: list(bot.river_solve_times) for side, bot in (('a', a), ('b', b))}
    range_times = {side: list(bot.river_range_times) for side, bot in (('a', a), ('b', b))}
    return {'key': (variant_name, level_a, level_b), 'results': results, 'adjusted': adjusted,
            'unfinished': unfinished, 'chip_errors': conserved_bad, 'allin_hands_adjusted': allins,
            'expert_stats': stats, 'river_solve_seconds': times, 'river_range_seconds': range_times,
            'profile': bot_thresholds.source(),
            'seconds': time.perf_counter() - t0}


# ---------- 6 seats: paired replay of one hero seat (docs/bots_expert/EXPECTED_MULTIWAY.md) ----------

SEATS6 = 6
RIVER_ONLY_OPTIONS = ('river', 'ranges', 'riverbet')


def _spec_options(spec):
    level, *opts = spec.split('/')
    return level, {k: v for k, _, v in (o.partition('=') for o in opts)}


def check_river_only(treatment, control):
    """Without --replay-all a treatment may differ from the control only in the river options: hands are replayed
    only where the control hero faced a two-player river decision, so anything that changes earlier play would be
    missed."""
    lt, ot = _spec_options(treatment)
    lc, oc = _spec_options(control)
    rest = lambda o: {k: v for k, v in o.items() if k not in RIVER_ONLY_OPTIONS}
    if lt != lc or rest(ot) != rest(oc):
        raise ValueError(f'{treatment!r} differs from {control!r} in more than the river options '
                         f'({", ".join(RIVER_ONLY_OPTIONS)}); use --replay-all')


ORACLE_FIELD = 'intermediate'


def check_oracle_field(specs, field):
    """ranges=oracle copies INTERMEDIATE's preflop rule: refused unless the field is intermediate."""
    for spec in specs:
        if _spec_options(spec)[1].get('ranges') == 'oracle' and field != ORACLE_FIELD:
            raise ValueError(f'{spec!r}: ranges=oracle needs --field {ORACLE_FIELD} (got {field!r})')


def counts_needed(specs):
    """The heroes count the field's preflop actions (freq_ranges) when a treatment reads them."""
    return any(_spec_options(spec)[1].get('ranges') == 'freq' for spec in specs)


def chunk_seed6(variant_name, field, control, seed, chunk):
    return seed * 1_000_003 + chunk * 7919 + zlib.crc32(f'{variant_name}:6max:{field}:{control}'.encode())


def _world(hero_spec, field_spec, stack):
    hero = make_bot('h', 'H', hero_spec, stack)
    return hero, [make_bot(f'f{i}', f'F{i}', field_spec, stack) for i in range(1, SEATS6)]


def _seating(hero, field, seat):
    """Seat 0 is the button of the hand; the hero sits in `seat`, the field fills the other seats in order."""
    order = list(field)
    order.insert(seat, hero)
    return order


def _memory(bots):
    return {b.id: (copy.deepcopy(b.opponent_patterns), dict(b.session_stats)) for b in bots}


def _restore(bots, memory):
    for b in bots:
        patterns, session = memory[b.id]
        b.opponent_patterns = copy.deepcopy(patterns)
        b.session_stats = dict(session)


def _probe_rivers(hero, seen):
    """Count the hero's river decisions by number of live players (wraps its decide_action; no effect on play)."""
    from poker_engine import river_solver
    decide = hero.decide_action

    def decide_action(game_state):
        if len(game_state.get('community_cards') or []) == 5:
            seen['river'] += 1
            live = sum(p.status in river_solver.LIVE for p in game_state.get('hand_players') or [])
            if live == 2:
                seen['hu'] += 1
            elif live >= 3:
                seen['multiway'] += 1
        return decide(game_state)
    hero.decide_action = decide_action


def _play6(variant, seating, hand_seed, stack, info=None):
    """One 6-handed hand from a fixed global random seed; returns (net chips by id, finished, action log). info: a
    dict that receives the hand's player order and button (read only)."""
    from poker_engine.table import Table, GameStage
    t = Table('bench', 'bench', BB // 2, BB, SEATS6, stack, variant=variant)
    with contextlib.redirect_stdout(io.StringIO()):
        for bot in seating:
            bot.chips = stack
            t.add_player(bot)
        random.seed(hand_seed)
        t.start_new_hand()
        guard = 0
        while t.game_stage != GameStage.FINISHED and guard < 60:
            guard += 1
            t.process_bot_actions()
        finished = t.game_stage == GameStage.FINISHED
    if info is not None:
        info['dealt'] = [p.id for p in t.hand_players]
        info['dealer'] = t.dealer_id
    return {b.id: b.chips - stack for b in seating}, finished, [dict(e) for e in t.hand_actions]


def _reset_counters(bot):
    for k in bot.expert_stats:
        bot.expert_stats[k] = 0
    bot.river_solve_times.clear()
    bot.river_range_times.clear()


def _loss_record(deal, seat, world, net, log, info, recorder):
    import loss_source as ls
    dealt = info['dealt']
    rec = ls.classify(log, 'h', len(dealt), dealt.index(info['dealer']), dealt.index('h'), BB, recorder.decisions,
                      net)
    return ls.dumps(deal, seat, world, rec)


def run_chunk6(variant_name, treatments, control, field, deals, seed, chunk, stack_bb=100, warmup=100,
               verify_every=10, replay_all=False, range_fit=False, loss_source=False, reference=None):
    """One chunk of a 6-seat run. A deal = one seed played with the hero in seat s and in seat s+3 (s = deal index
    mod 3), once per world (control, then each treatment), each hand from the same global random seed and the same
    opponent-model memory (a snapshot taken after `warmup` unscored control-world hands, restored before every
    hand). Treatment worlds are played only where the control hero faced a river decision with two live players
    (river_solver.river_context), or on every `verify_every`-th deal (or always with replay_all); a hand that is
    played without such a decision must equal the control hand exactly (net chips and action log), else it is a
    pairing mismatch. Per deal and treatment: x = sum over the 2 hands of (treatment hero net - control hero net)
    in bb. range_fit: record, per treatment world and hand, the fit of the hero's first solved decision's opponent
    ranges to the opponent's actual hand (tests/range_fit.py; read-only, docs/bots_expert/EXPECTED_RANGE_FIT.md).
    loss_source: one record per hero hand and world (tests/loss_source.py; read-only, EXPECTED_LOSS_SOURCE.md); the
    deal id is chunk x deals + deal index. reference: a side spec for one more world, the last one, played on every
    hand and never pairing-checked; per deal x_reference = sum over the 2 hands of (control net - reference net)."""
    time.sleep = lambda s: None
    from poker_engine.variant import Variant
    from poker_engine import bot_thresholds
    if not replay_all:
        for tr in treatments:
            check_river_only(tr, control)
    check_oracle_field(treatments, field)
    variant = Variant.by_name(variant_name)
    stack = int(round(stack_bb * BB))
    chunk_seed = chunk_seed6(variant_name, field, control, seed, chunk)
    rng = random.Random(chunk_seed)
    worlds = [_world(control, field, stack)] + [_world(tr, field, stack) for tr in treatments]
    ref_k = None
    if reference is not None:
        worlds.append(_world(reference, field, stack))
        ref_k = len(worlds) - 1
    if counts_needed(treatments):
        for hero, _ in worlds:
            hero.expert_preflop_counts = True
    c_hero, c_field = worlds[0]
    seen = {'river': 0, 'hu': 0, 'multiway': 0}
    _probe_rivers(c_hero, seen)
    t0 = time.perf_counter()
    for w in range(warmup):
        _play6(variant, _seating(c_hero, c_field, w % SEATS6), rng.randrange(1 << 30), stack)
    memory = _memory([c_hero] + c_field)
    counts = None
    if c_hero.expert_preflop_counts:
        from poker_engine import freq_ranges
        counts = {b.id: dict((c_hero.opponent_patterns.get(b.id) or {}).get(freq_ranges.COUNT_KEY)
                             or freq_ranges.new_counts()) for b in c_field}
    observer, errors0 = None, river_solver_module().observer_errors
    if range_fit:
        import range_fit as rf
        observer = rf.Observer('h', chunk_seed)
        river_solver_module().observers.append(observer)
    for hero, fld in worlds:
        for b in [hero] + fld:
            _reset_counters(b)
    recorders, records, info = None, None, None
    if loss_source:
        import loss_source as ls
        recorders = [ls.Recorder(hero) for hero, _ in worlds]
        records, info = [], {}
    n_worlds = len(worlds)
    x = [[] for _ in treatments]
    x_ref = [] if ref_k is not None else None
    unfinished, chip_errors = [0] * n_worlds, [0] * n_worlds
    played, checked, mismatches = [0] * n_worlds, [0] * n_worlds, [0] * n_worlds
    exposure = {'hero_hands': 0, 'hero_river_decisions': 0, 'hero_river_two_live': 0, 'hero_river_three_plus': 0,
                'hands_with_two_live_river_decision': 0}
    for i in range(deals):
        hand_seed = rng.randrange(1 << 30)
        verify = replay_all or (verify_every > 0 and i % verify_every == 0)
        sums = [0.0] * len(treatments)
        ref_sum = 0.0
        for seat in (i % 3, i % 3 + 3):
            _restore([c_hero] + c_field, memory)
            for k in seen:
                seen[k] = 0
            if recorders:
                recorders[0].begin()
            cnet, cfin, clog = _play6(variant, _seating(c_hero, c_field, seat), hand_seed, stack, info)
            if recorders:
                records.append(_loss_record(chunk * deals + i, seat, 0, cnet['h'], clog, info, recorders[0]))
            played[0] += 1
            unfinished[0] += not cfin
            chip_errors[0] += sum(cnet.values()) != 0
            exposure['hero_hands'] += 1
            exposure['hero_river_decisions'] += seen['river']
            exposure['hero_river_two_live'] += seen['hu']
            exposure['hero_river_three_plus'] += seen['multiway']
            eligible = seen['hu'] > 0
            exposure['hands_with_two_live_river_decision'] += eligible
            for k in range(1, n_worlds):
                if not (eligible or verify or k == ref_k):
                    continue                  # every treatment world plays this hand exactly as the control: 0
                hero, fld = worlds[k]
                _restore([hero] + fld, memory)
                if observer is not None:
                    observer.begin(k, i, seat)
                if recorders:
                    recorders[k].begin()
                net, fin, log = _play6(variant, _seating(hero, fld, seat), hand_seed, stack, info)
                if recorders:
                    records.append(_loss_record(chunk * deals + i, seat, k, net['h'], log, info, recorders[k]))
                if observer is not None:
                    observer.end((net['h'] - cnet['h']) / BB)
                played[k] += 1
                unfinished[k] += not fin
                chip_errors[k] += sum(net.values()) != 0
                if k == ref_k:
                    ref_sum += (cnet['h'] - net['h']) / BB
                    continue
                if not eligible:
                    checked[k] += 1
                    mismatches[k] += (net != cnet or log != clog)
                sums[k - 1] += (net['h'] - cnet['h']) / BB
        for k in range(len(treatments)):
            x[k].append(sums[k])
        if x_ref is not None:
            x_ref.append(ref_sum)
    fit_records = None
    if observer is not None:
        river_solver_module().observers.remove(observer)
        fit_records = [dict(r, chunk=chunk) for r in observer.records]
    return {'key': (variant_name, tuple(treatments), control, field), 'x': x, 'unfinished': unfinished,
            'range_fit': fit_records, 'observer_errors': river_solver_module().observer_errors - errors0,
            'warmup_counts': counts, 'x_reference': x_ref, 'reference': reference, 'loss_records': records,
            'chip_errors': chip_errors, 'played': played, 'checked': checked, 'mismatches': mismatches,
            'exposure': exposure,
            'expert_stats': [dict(h.expert_stats) for h, _ in worlds],
            'river_solve_seconds': [list(h.river_solve_times) for h, _ in worlds],
            'river_range_seconds': [list(h.river_range_times) for h, _ in worlds],
            'profile': bot_thresholds.source(), 'seconds': time.perf_counter() - t0}


def warmup_counts(variant_name, control, field, seed, chunk, stack_bb=100, warmup=100):
    """The sample check of docs/bots_expert/EXPECTED_FREQ_RANGE.md: the warm-up of run_chunk6's chunk `chunk` (the same
    hands: same chunk seed, seating and control hero, counting on), nothing scored. Returns the control hero's
    counts per field opponent."""
    time.sleep = lambda s: None
    from poker_engine.variant import Variant
    from poker_engine import freq_ranges
    variant = Variant.by_name(variant_name)
    stack = int(round(stack_bb * BB))
    rng = random.Random(chunk_seed6(variant_name, field, control, seed, chunk))
    hero, fld = _world(control, field, stack)
    hero.expert_preflop_counts = True
    for w in range(warmup):
        _play6(variant, _seating(hero, fld, w % SEATS6), rng.randrange(1 << 30), stack)
    return {'key': (variant_name, control, field), 'chunk': chunk, 'warmup': warmup,
            'counts': {b.id: dict((hero.opponent_patterns.get(b.id) or {}).get(freq_ranges.COUNT_KEY)
                                  or freq_ranges.new_counts()) for b in fld}}


def _job_counts(args):
    return warmup_counts(*args)


def river_solver_module():
    from poker_engine import river_solver
    return river_solver


def _times(ts):
    return {'n': len(ts), 'median': _quantile(ts, 0.5), 'p95': _quantile(ts, 0.95), 'max': max(ts),
            'sum': sum(ts)} if ts else None


def summarize6(variant_name, treatments, control, field, chunks):
    """One result per treatment (vs the control) and one per pair of treatments (paired: same deals)."""
    out = []
    seconds = sum(c['seconds'] for c in chunks)
    hands = sum(sum(c['played']) for c in chunks)
    exposure = {}
    for c in chunks:
        for k, v in c['exposure'].items():
            exposure[k] = exposure.get(k, 0) + v
    def stats_of(w):
        s = {}
        for c in chunks:
            for k, v in c['expert_stats'][w].items():
                s[k] = s.get(k, 0) + v
        return s
    per_deal = [[v for c in chunks for v in c['x'][k]] for k in range(len(treatments))]
    for k, tr in enumerate(treatments):
        xs = per_deal[k]
        per100, se100, sd = _mean_ci(xs)
        w = k + 1
        out.append({'variant': variant_name, 'seats': SEATS6, 'a': tr, 'b': control, 'field': field,
                    'deals': len(xs), 'hero_hands': 2 * len(xs), 'bb_per_100': per100, 'se': se100,
                    'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100], 'sd_per_deal_bb': sd,
                    'unfinished_hands': sum(c['unfinished'][0] + c['unfinished'][w] for c in chunks),
                    'chip_errors': sum(c['chip_errors'][0] + c['chip_errors'][w] for c in chunks),
                    'hands_played': {'control': sum(c['played'][0] for c in chunks),
                                     'treatment': sum(c['played'][w] for c in chunks)},
                    'pairing_checked_hands': sum(c['checked'][w] for c in chunks),
                    'pairing_mismatches': sum(c['mismatches'][w] for c in chunks),
                    'exposure': exposure, 'profile': chunks[0]['profile'],
                    'expert_decisions': {'a': stats_of(w), 'b': stats_of(0)},
                    'river_solve_seconds': {s: t for s, t in
                                            (('a', _times([x for c in chunks for x in c['river_solve_seconds'][w]])),)
                                            if t},
                    'river_range_seconds': {s: t for s, t in
                                            (('a', _times([x for c in chunks for x in c['river_range_seconds'][w]])),)
                                            if t},
                    'cpu_seconds': seconds, 'hands_per_second': hands / seconds if seconds > 0 else None,
                    'per_deal': xs})
        if chunks[0].get('range_fit') is not None:
            import range_fit as rf
            recs = [r for c in chunks for r in c['range_fit'] if r['world'] == w]
            out[-1]['observer_errors'] = sum(c['observer_errors'] for c in chunks)
            out[-1]['range_fit'] = {kind: rf.summarize(recs, kind) for kind in rf.KINDS}
            out[-1]['range_fit_gate'] = rf.gate_summary(recs)
            out[-1]['range_fit_records'] = [{k: v for k, v in r.items() if k != 'world'} for r in recs]
        if chunks[0].get('warmup_counts') is not None:
            out[-1]['warmup_counts'] = [dict(c['warmup_counts'][pid], chunk=i, opponent=pid)
                                        for i, c in enumerate(chunks) for pid in sorted(c['warmup_counts'])]
    diffs = []
    for i in range(len(treatments)):
        for j in range(i + 1, len(treatments)):
            d = [a - b for a, b in zip(per_deal[i], per_deal[j])]
            per100, se100, sd = _mean_ci(d)
            diffs.append({'a': treatments[i], 'minus': treatments[j], 'field': field, 'deals': len(d),
                          'bb_per_100': per100, 'se': se100, 'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100],
                          'sd_per_deal_bb': sd})
    return out, diffs


def _job6(args):
    return run_chunk6(*args)


def _quantile(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo = int(math.floor(k))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def _mean_ci(values):
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1))
    per100, se100 = mean / 2 * 100, sd / math.sqrt(n) / 2 * 100
    return per100, se100, sd


def summarize(variant_name, level_a, level_b, chunks):
    results = [x for c in chunks for x in c['results']]
    n = len(results)
    per100, se100, sd = _mean_ci(results)
    adj = [x for c in chunks for x in c.get('adjusted', [])]
    out = {'variant': variant_name, 'a': level_a, 'b': level_b, 'deals': n, 'hands': 2 * n,
           'bb_per_100': per100, 'se': se100, 'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100],
           'sd_per_deal_bb': sd, 'unfinished_hands': sum(c['unfinished'] for c in chunks),
           'chip_errors': sum(c['chip_errors'] for c in chunks), 'profile': chunks[0]['profile'],
           'cpu_seconds': sum(c['seconds'] for c in chunks)}
    if len(adj) == n:
        ap, ase, asd = _mean_ci(adj)
        out['allin_adjusted'] = {'bb_per_100': ap, 'se': ase, 'ci95': [ap - 1.96 * ase, ap + 1.96 * ase],
                                 'sd_per_deal_bb': asd,
                                 'hands_adjusted': sum(c.get('allin_hands_adjusted', 0) for c in chunks)}
    stats = {}
    for c in chunks:
        for side, s in c.get('expert_stats', {}).items():
            for k, v in s.items():
                stats.setdefault(side, {}).setdefault(k, 0)
                stats[side][k] += v
    out['expert_decisions'] = {side: s for side, s in stats.items() if any(s.values())}
    # throughput per worker process (chunk wall seconds summed), and the wall time of each fresh river solve
    out['hands_per_second'] = 2 * n / out['cpu_seconds'] if out['cpu_seconds'] > 0 else None
    solve_times = {}
    for c in chunks:
        for side, ts in c.get('river_solve_seconds', {}).items():
            solve_times.setdefault(side, []).extend(ts)
    out['river_solve_seconds'] = {side: {'n': len(ts), 'median': _quantile(ts, 0.5), 'p95': _quantile(ts, 0.95),
                                         'max': max(ts), 'sum': sum(ts)}
                                  for side, ts in solve_times.items() if ts}
    range_times = {}
    for c in chunks:
        for side, ts in c.get('river_range_seconds', {}).items():
            range_times.setdefault(side, []).extend(ts)
    out['river_range_seconds'] = {side: {'n': len(ts), 'median': _quantile(ts, 0.5), 'p95': _quantile(ts, 0.95),
                                         'max': max(ts), 'sum': sum(ts)}
                                  for side, ts in range_times.items() if ts}
    return out


def _job(args):
    return run_chunk(*args)


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--variants', default='nlhe,short_deck,plo')
    ap.add_argument('--pairs', default='advanced:intermediate,intermediate:beginner,advanced:beginner')
    ap.add_argument('--deals', type=int, default=400, help='duplicate deals per pair (2 hands each)')
    ap.add_argument('--chunks', type=int, default=1, help='split each pair into this many seeded chunks')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--stack-bb', type=float, default=100, help='both stacks are reset to this many big blinds')
    ap.add_argument('--seats', type=int, default=2, choices=(2, SEATS6),
                    help='2: heads-up duplicate (default); 6: 6-max paired replay of one hero seat')
    ap.add_argument('--field', default=None, help='6 seats: side spec of the five other seats')
    ap.add_argument('--warmup', type=int, default=100, help='6 seats: unscored hands per chunk before the snapshot')
    ap.add_argument('--verify-every', type=int, default=10,
                    help='6 seats: every n-th deal is played in all worlds (pairing check); 0 = never')
    ap.add_argument('--range-fit', action='store_true',
                    help='6 seats: record how well the solve\'s opponent ranges fit the actual hand (read-only; '
                         'docs/bots_expert/EXPECTED_RANGE_FIT.md)')
    ap.add_argument('--replay-all', action='store_true',
                    help='6 seats: play every hand in every world (any treatment allowed)')
    ap.add_argument('--loss-source', action='store_true',
                    help='6 seats: per-hand labels and the split of the results over them (read-only; '
                         'docs/bots_expert/EXPECTED_LOSS_SOURCE.md)')
    ap.add_argument('--reference', default=None,
                    help='6 seats: side spec of one more hero world played on every hand; reported as control '
                         'minus reference')
    ap.add_argument('--sample-check', action='store_true',
                    help='6 seats: only the warm-up of chunk 0 per run, report the preflop counts per opponent '
                         '(docs/bots_expert/EXPECTED_FREQ_RANGE.md)')
    a = ap.parse_args()
    if a.seats == SEATS6:
        return main6(a)
    pairs = [(v, *p.split(':')) for v in a.variants.split(',') for p in a.pairs.split(',')]
    for _, la, lb in pairs:
        make_bot('x', 'X', la, STACK), make_bot('y', 'Y', lb, STACK)       # reject a bad spec before any work
    per = a.deals // a.chunks
    jobs = [(v, la, lb, per, a.seed, c, a.stack_bb) for (v, la, lb) in pairs for c in range(a.chunks)]
    with ProcessPoolExecutor(a.workers) as pool:
        chunks = list(pool.map(_job, jobs))
    results = []
    for (v, la, lb) in pairs:
        r = summarize(v, la, lb, [c for c in chunks if c['key'] == (v, la, lb)])
        results.append(r)
        adj = r.get('allin_adjusted')
        extra = (f'  [all-in adjusted {adj["bb_per_100"]:+.1f} [{adj["ci95"][0]:+.1f}, {adj["ci95"][1]:+.1f}], '
                 f'sd {adj["sd_per_deal_bb"]:.1f}, {adj["hands_adjusted"]} hands]') if adj else ''
        print(f'{v:10} {la:>12} vs {lb:<12} {r["bb_per_100"]:+8.1f} bb/100  '
              f'95% CI [{r["ci95"][0]:+.1f}, {r["ci95"][1]:+.1f}]  ({r["hands"]} hands, '
              f'sd/deal {r["sd_per_deal_bb"]:.1f} bb, unfinished {r["unfinished_hands"]}, '
              f'chip errors {r["chip_errors"]}, cpu {r["cpu_seconds"]:.0f}s){extra}', flush=True)
        if r['expert_decisions']:
            print(f'{"":10} expert decisions: {r["expert_decisions"]}', flush=True)
        for side, st in r['river_solve_seconds'].items():
            print(f'{"":10} river solves ({side}): {st["n"]}, wall s median {st["median"]:.3f} p95 {st["p95"]:.3f} '
                  f'max {st["max"]:.3f}', flush=True)
        for side, st in r['river_range_seconds'].items():
            print(f'{"":10} range narrowing ({side}): {st["n"]} decisions, wall s median {st["median"]:.3f} '
                  f'p95 {st["p95"]:.3f} max {st["max"]:.3f}', flush=True)
        if r['hands_per_second']:
            print(f'{"":10} {r["hands_per_second"]:.1f} hands/s per worker', flush=True)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'args': vars(a), 'results': results}, f, indent=1)


def main6(a):
    """--seats 6: each --pairs item is TREATMENT[+TREATMENT...]:CONTROL; the field is --field."""
    if not a.field:
        raise SystemExit('--seats 6 needs --field')
    runs = []
    for v in a.variants.split(','):
        for item in a.pairs.split(','):
            tr, control = item.split(':')
            runs.append((v, tuple(tr.split('+')), control))
    for _, trs, control in runs:                     # reject a bad spec before any work
        for spec in trs + (control, a.field) + ((a.reference,) if a.reference else ()):
            make_bot('x', 'X', spec, STACK)
        if not a.replay_all:
            for tr in trs:
                check_river_only(tr, control)
        check_oracle_field(trs, a.field)
    if a.sample_check:
        return sample_check(a, runs)
    per = a.deals // a.chunks
    jobs = [(v, trs, control, a.field, per, a.seed, c, a.stack_bb, a.warmup, a.verify_every, a.replay_all,
             a.range_fit, a.loss_source, a.reference)
            for (v, trs, control) in runs for c in range(a.chunks)]
    with ProcessPoolExecutor(a.workers) as pool:
        chunks = list(pool.map(_job6, jobs))
    results, diffs, losses = [], [], []
    for (v, trs, control) in runs:
        run_chunks = [c for c in chunks if c['key'] == (v, trs, control, a.field)]
        rs, ds = summarize6(v, trs, control, a.field, run_chunks)
        results += rs
        diffs += ds
        if a.reference:
            losses.append(reference_summary(v, control, a.reference, a.field, run_chunks))
            print_reference(losses[-1])
        if a.loss_source:
            losses.append(loss_summary(v, trs, control, a.reference, a.field, run_chunks))
            print_loss(losses[-1])
        ex = rs[0]['exposure']
        print(f'{v:10} 6 seats, field {a.field}, control {control}: hero hands {ex["hero_hands"]}, hero river '
              f'decisions {ex["hero_river_decisions"]} (two live {ex["hero_river_two_live"]}, three or more '
              f'{ex["hero_river_three_plus"]}), hands replayed for a two-live river decision '
              f'{ex["hands_with_two_live_river_decision"]}', flush=True)
        for r in rs:
            print(f'{v:10} {r["a"]:>30} vs {r["b"]:<22} {r["bb_per_100"]:+8.1f} bb/100  '
                  f'95% CI [{r["ci95"][0]:+.1f}, {r["ci95"][1]:+.1f}]  ({r["deals"]} deals, {r["hero_hands"]} hero '
                  f'hands, sd/deal {r["sd_per_deal_bb"]:.2f} bb, unfinished {r["unfinished_hands"]}, chip errors '
                  f'{r["chip_errors"]}, pairing mismatches {r["pairing_mismatches"]} of '
                  f'{r["pairing_checked_hands"]} checked hands)', flush=True)
            print(f'{"":10} expert decisions: {r["expert_decisions"]}', flush=True)
            for name, key in (('river solves', 'river_solve_seconds'), ('range narrowing', 'river_range_seconds')):
                st = r[key].get('a')
                if st:
                    print(f'{"":10} {name} (a): {st["n"]}, wall s median {st["median"]:.3f} p95 {st["p95"]:.3f} '
                          f'max {st["max"]:.3f}', flush=True)
        for d in ds:
            print(f'{v:10} paired difference {d["a"]} minus {d["minus"]}: {d["bb_per_100"]:+.1f} bb/100  '
                  f'95% CI [{d["ci95"][0]:+.1f}, {d["ci95"][1]:+.1f}]  (sd/deal {d["sd_per_deal_bb"]:.2f} bb)',
                  flush=True)
        for r in rs:
            if 'range_fit' not in r:
                continue
            print(f'{"":10} range fit, world {r["a"]} (observer errors {r["observer_errors"]}):', flush=True)
            gs = r.get('range_fit_gate')
            if gs:
                print(f'{"":12} gate: {gs}', flush=True)
            for kind, f in r['range_fit'].items():
                if not f['n']:
                    continue
                if 'floor_hit' in f:
                    print(f'{"":12} {kind:10} n {f["n"]} floor hit {f["floor_hit"]:.3f} (n {f["floor_hit_n"]})',
                          flush=True)
                g = f['gain_link']
                gl = (f'gain link tail-head {g["diff"]:+.2f} bb [{g["ci95"][0]:+.2f}, {g["ci95"][1]:+.2f}] '
                      f'(tail n {g["tail_n"]} {g["tail_mean"]:+.2f}, head n {g["head_n"]} {g["head_mean"]:+.2f})'
                      if g else 'gain link n/a')
                print(f'{"":12} {kind:6} n {f["n"]} miss {f["miss"]:.3f} [{f["miss_ci95"][0]:.3f}, '
                      f'{f["miss_ci95"][1]:.3f}] mean m {f["m_mean"]:.3f} [{f["m_ci95"][0]:.3f}, {f["m_ci95"][1]:.3f}] '
                      f'(sd {f["m_sd"]:.3f}) top-half {f["top_half_cover"]:.3f} IG {f["ig_mean"] or 0:.2f} bits '
                      f'random m {f["m_random_mean"]:.3f}; {gl}; by role {f["by_role"]}', flush=True)
        if rs[0]['hands_per_second']:
            print(f'{"":10} {rs[0]["hands_per_second"]:.1f} hands/s per worker (all worlds)', flush=True)
    out = {'args': vars(a), 'results': results, 'differences': diffs}
    if losses:
        out['loss_source'] = losses
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, indent=1)


def reference_summary(v, control, reference, field, chunks):
    """--reference: control minus reference per deal (the reference world is the last one of each chunk)."""
    xs = [x for c in chunks for x in c['x_reference']]
    per100, se100, sd = _mean_ci(xs)
    ref_k = len(chunks[0]['played']) - 1
    return {'kind': 'reference', 'variant': v, 'a': control, 'minus': reference, 'field': field, 'deals': len(xs),
            'bb_per_100': per100, 'se': se100, 'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100],
            'sd_per_deal_bb': sd, 'hands_played': sum(c['played'][ref_k] for c in chunks),
            'unfinished_hands': sum(c['unfinished'][ref_k] for c in chunks),
            'chip_errors': sum(c['chip_errors'][ref_k] for c in chunks), 'per_deal': xs}


def print_reference(r):
    print(f'{r["variant"]:10} reference: {r["a"]} minus {r["minus"]} {r["bb_per_100"]:+.1f} bb/100  95% CI '
          f'[{r["ci95"][0]:+.1f}, {r["ci95"][1]:+.1f}]  ({r["deals"]} deals, sd/deal {r["sd_per_deal_bb"]:.2f} bb, '
          f'{r["hands_played"]} hands, unfinished {r["unfinished_hands"]}, chip errors {r["chip_errors"]})',
          flush=True)


def loss_summary(v, trs, control, reference, field, chunks):
    """The --loss-source split of one run (tests/loss_source.py summarize), with the raw records."""
    import loss_source as ls
    raw = [s for c in chunks for s in c['loss_records']]
    worlds = ([(0, control, 'control')] + [(k + 1, tr, 'treatment') for k, tr in enumerate(trs)]
              + ([(len(trs) + 1, 'reference:' + reference, 'reference')] if reference else []))
    x = [[v2 for c in chunks for v2 in c['x'][k]] for k in range(len(trs))]
    x_ref = [v2 for c in chunks for v2 in c['x_reference']] if reference else None
    s = ls.summarize([ls.loads(r) for r in raw], worlds, x, BB, x_ref)
    return dict(s, kind='loss_source', variant=v, field=field, control=control, worlds=worlds, records=raw)


def _fmt(st):
    return f'{st["bb_per_100"]:+7.2f} [{st["ci95"][0]:+7.2f}, {st["ci95"][1]:+7.2f}]'


def print_loss(s):
    print(f'{s["variant"]:10} loss source, field {s["field"]}, {s["deals"]} deals; checks {s["checks"]}', flush=True)
    for spec, a in s['absolute'].items():
        print(f'{"":10} absolute {spec}: {_fmt(a["total"])}', flush=True)
        for dim in ('position', 'line'):
            print(f'{"":12} {dim}: ' + '; '.join(f'{lab} {_fmt(st)} n {st["hands"]}' for lab, st in a[dim].items()),
                  flush=True)
    for spec, r in s['versus_control'].items():
        print(f'{"":10} {r["kind"]} {spec}: {_fmt(r["total"])}', flush=True)
        dims = ('position', 'line') + (('divergence_group', 'divergence') if 'divergence' in r else ())
        for dim in dims:
            print(f'{"":12} {dim}: ' + '; '.join(f'{lab} {_fmt(st)}' for lab, st in r[dim].items()), flush=True)
        if 'k3' in r:
            print(f'{"":12} k3: {r["k3"]}', flush=True)


def sample_check(a, runs):
    """--sample-check: chunk 0's warm-up of each run, counts per opponent; median and quartiles of n."""
    jobs = [(v, control, a.field, a.seed, 0, a.stack_bb, a.warmup) for (v, _, control) in runs]
    with ProcessPoolExecutor(min(a.workers, len(jobs))) as pool:
        out = list(pool.map(_job_counts, jobs))
    for r in out:
        ns = sorted(c['n'] for c in r['counts'].values())
        q = {'min': ns[0], 'q1': _quantile(ns, 0.25), 'median': _quantile(ns, 0.5), 'q3': _quantile(ns, 0.75),
             'max': ns[-1]}
        r['n_quantiles'] = q
        print(f'{r["key"][0]:10} sample check, field {a.field}, control {r["key"][1]}, chunk 0, warm-up '
              f'{r["warmup"]}: n per opponent {ns}; median {q["median"]}, quartiles {q["q1"]} / {q["q3"]}', flush=True)
        for pid, c in sorted(r['counts'].items()):
            print(f'{"":10} {pid}: {c}', flush=True)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'args': vars(a), 'sample_check': out}, f, indent=1)


if __name__ == '__main__':
    main()
