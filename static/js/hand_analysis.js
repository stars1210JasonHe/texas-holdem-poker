/*
 * Hand-analysis panel engine (table.html), for every variant.
 *
 * What the panel shows, per variant, on the CURRENT board (no run-out):
 *   - boardBest: the best 5-card hand on the board alone (Hold'em / Short Deck only; in Omaha the board alone is
 *     never a playable hand, so it is null);
 *   - myBest: my best hand;
 *   - wins / ties / total: over EVERY hole hand an opponent can hold from the unseen cards, how many my hand beats
 *     or ties now (the "win rate vs 1 opponent");
 *   - dist: how many of those opponent hands fall in each hand class.
 *
 * Variant rules (mirroring poker_engine):
 *   - nlhe: 52 cards, best 5 of 2+board, standard order (hand_evaluator.HandEvaluator). Same logic as the panel's
 *     original inline evaluator.
 *   - short_deck: 36 cards (6..A), A-6-7-8-9 is a straight (9 high), flush > full house, and trips > straight
 *     (default, online '6+' rule) or straight > trips (straight_beats_trips) (hand_evaluator.ShortDeckEvaluator).
 *   - plo: 52 cards, a hand is EXACTLY 2 of the 4 hole cards + 3 board cards (omaha.py). Opponents hold 4 cards:
 *     every 4-card hand is enumerated exactly; its value is the max over its 6 two-card subsets, each pre-scored
 *     once against the board.
 *
 * Hand classes use the engine's HandRank numbering for display (1 high card .. 10 royal flush); comparisons use the
 * variant's strength order, then kickers. Works in the browser (window.HandAnalysis) and anywhere a script can be
 * evaluated (the tests load it into a blank page).
 *
 * Showdown equity (docs/EXPECTED_EQUITY.md), Hold'em and Short Deck: equity() enumerates every opponent hole hand x
 * every remaining board exactly and adds outs on the flop and turn; preflopEquity() reads the 169-class table
 * (static/js/preflop_equity_nlhe.js, made by tools/gen_preflop_equity.js). equityAsync() runs equity() in a Web
 * Worker: this same file, started with new Worker(<its own URL>). Omaha: not computed (too large to enumerate).
 */
(function (root) {
    'use strict';

    const SUITS = ['♠', '♥', '♦', '♣'];
    const IDENTITY_ORDER = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8, 9: 9, 10: 10 };
    // HandRank numbers: 1 high, 2 pair, 3 two pair, 4 trips, 5 straight, 6 flush, 7 full house, 8 quads, 9 SF, 10 RF
    const SD_TRIPS_OVER_STRAIGHT = { 1: 1, 2: 2, 3: 3, 5: 4, 4: 5, 7: 6, 6: 7, 8: 8, 9: 9, 10: 10 };
    const SD_STRAIGHT_OVER_TRIPS = { 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 7: 6, 6: 7, 8: 8, 9: 9, 10: 10 };

    function makeRules(variant) {
        const v = variant || {};
        const name = v.name || 'nlhe';
        if (name === 'short_deck') {
            return {
                name, holeCards: 2, minRank: 6, omaha: false, wheel: [14, 6, 7, 8, 9], wheelHigh: 9,
                order: v.straight_beats_trips ? SD_STRAIGHT_OVER_TRIPS : SD_TRIPS_OVER_STRAIGHT,
            };
        }
        if (name === 'plo') {
            return { name, holeCards: 4, minRank: 2, omaha: true, wheel: [14, 2, 3, 4, 5], wheelHigh: 5,
                     order: IDENTITY_ORDER };
        }
        return { name: 'nlhe', holeCards: 2, minRank: 2, omaha: false, wheel: [14, 2, 3, 4, 5], wheelHigh: 5,
                 order: IDENTITY_ORDER };
    }

    // uniqueRanks sorted descending
    function straightHigh(uniqueRanks, rules) {
        if (uniqueRanks.length < 5) return 0;
        for (let i = 0; i <= uniqueRanks.length - 5; i++) {
            if (uniqueRanks[i] - uniqueRanks[i + 4] === 4) return uniqueRanks[i];
        }
        const s = new Set(uniqueRanks);
        if (rules.wheel.every(r => s.has(r))) return rules.wheelHigh;
        return 0;
    }

    // Best hand class of up to 5 cards (the original panel's evaluateAny, with the variant's wheel).
    function evaluateAny(cards, rules) {
        if (cards.length === 0) return { rank: 1, kickers: [] };
        const ranks = cards.map(c => c.value);
        const suits = cards.map(c => c.suit);
        const rankCounts = {};
        ranks.forEach(r => { rankCounts[r] = (rankCounts[r] || 0) + 1; });
        const sortedRanks = [...ranks].sort((a, b) => b - a);
        const uniqueRanks = [...new Set(ranks)].sort((a, b) => b - a);
        const isFlush = new Set(suits).size === 1 && cards.length === 5;
        const high = straightHigh(uniqueRanks, rules);

        const pairs = [], threes = [], fours = [];
        Object.keys(rankCounts).forEach(r => {
            const rank = parseInt(r), count = rankCounts[r];
            if (count === 2) pairs.push(rank);
            else if (count === 3) threes.push(rank);
            else if (count === 4) fours.push(rank);
        });
        pairs.sort((a, b) => b - a);
        threes.sort((a, b) => b - a);
        fours.sort((a, b) => b - a);

        if (high && isFlush) return high === 14 ? { rank: 10, kickers: [14] } : { rank: 9, kickers: [high] };
        if (fours.length) {
            const kicker = uniqueRanks.find(r => !fours.includes(r)) || 0;
            return { rank: 8, kickers: [fours[0], kicker] };
        }
        if (threes.length && pairs.length) return { rank: 7, kickers: [threes[0], pairs[0]] };
        if (isFlush) return { rank: 6, kickers: sortedRanks.slice(0, 5) };
        if (high) return { rank: 5, kickers: [high] };
        if (threes.length) {
            const kickers = uniqueRanks.filter(r => !threes.includes(r)).slice(0, 2);
            return { rank: 4, kickers: [threes[0], ...kickers] };
        }
        if (pairs.length >= 2) {
            const kickers = uniqueRanks.filter(r => !pairs.includes(r)).slice(0, 1);
            return { rank: 3, kickers: [...pairs.slice(0, 2), ...kickers] };
        }
        if (pairs.length === 1) {
            const kickers = uniqueRanks.filter(r => !pairs.includes(r)).slice(0, 3);
            return { rank: 2, kickers: [pairs[0], ...kickers] };
        }
        return { rank: 1, kickers: sortedRanks.slice(0, 5) };
    }

    // Comparable integer: variant strength of the class, then up to 5 kickers (base 15).
    function withKey(hand, rules) {
        let key = rules.order[hand.rank];
        for (let i = 0; i < 5; i++) key = key * 15 + (hand.kickers[i] || 0);
        hand.key = key;
        return hand;
    }

    // Best 5 of any of the cards (Hold'em / Short Deck; also the board alone). Fewer than 5: the cards as they are.
    function bestOfAny(cards, rules) {
        if (cards.length < 5) return withKey(evaluateAny(cards, rules), rules);
        let best = null;
        const n = cards.length;
        for (let i = 0; i < n - 4; i++)
            for (let j = i + 1; j < n - 3; j++)
                for (let k = j + 1; k < n - 2; k++)
                    for (let l = k + 1; l < n - 1; l++)
                        for (let m = l + 1; m < n; m++) {
                            const h = withKey(evaluateAny([cards[i], cards[j], cards[k], cards[l], cards[m]], rules), rules);
                            if (best === null || h.key > best.key) best = h;
                        }
        return best;
    }

    function triplesOf(board) {
        const out = [];
        for (let i = 0; i < board.length - 2; i++)
            for (let j = i + 1; j < board.length - 1; j++)
                for (let k = j + 1; k < board.length; k++) out.push([board[i], board[j], board[k]]);
        return out;
    }

    // Omaha: best of exactly 2 hole cards from `pair` + exactly 3 of the board.
    function bestTwoPlusThree(two, triples, rules) {
        let best = null;
        for (const t of triples) {
            const h = withKey(evaluateAny([two[0], two[1], t[0], t[1], t[2]], rules), rules);
            if (best === null || h.key > best.key) best = h;
        }
        return best;
    }

    function bestHand(hole, board, rules) {
        if (!rules.omaha) return bestOfAny([...hole, ...board], rules);
        const triples = triplesOf(board);
        let best = null;
        for (let i = 0; i < hole.length - 1; i++)
            for (let j = i + 1; j < hole.length; j++) {
                const h = bestTwoPlusThree([hole[i], hole[j]], triples, rules);
                if (best === null || h.key > best.key) best = h;
            }
        return best;
    }

    function remainingDeck(seenCards, rules) {
        const seen = new Set(seenCards.map(c => c.suit + '|' + c.value));
        const deck = [];
        SUITS.forEach(s => {
            for (let v = rules.minRank; v <= 14; v++) if (!seen.has(s + '|' + v)) deck.push({ suit: s, value: v });
        });
        return deck;
    }

    /*
     * analyze(variant, myHole, board) -> {boardBest, myBest, wins, ties, total, dist}
     * myHole may be null/short (spectator): then myBest is null and wins/ties are 0.
     */
    function analyze(variant, myHole, board) {
        const rules = makeRules(variant);
        const mine = (myHole && myHole.length === rules.holeCards) ? myHole : null;
        const deck = remainingDeck([...board, ...(mine || [])], rules);
        const myBest = mine ? bestHand(mine, board, rules) : null;
        const boardBest = rules.omaha ? null : bestOfAny(board, rules);
        const dist = {};
        let total = 0, wins = 0, ties = 0;
        const count = (opp) => {
            dist[opp.rank] = (dist[opp.rank] || 0) + 1;
            total++;
            if (myBest) {
                if (myBest.key > opp.key) wins++;
                else if (myBest.key === opp.key) ties++;
            }
        };
        const n = deck.length;
        if (!rules.omaha) {
            // fast path (same packing as withKey): one fastKey per opponent hand instead of every 5-card subset
            const fr = fastRules(rules), nb = board.length, buf = new Int32Array(nb + 2), ids = toIds(deck);
            toIds(board).forEach((c, i) => { buf[i] = c; });
            const classOf = {};
            for (let c = 1; c <= 10; c++) classOf[rules.order[c]] = c;
            if (myBest) {
                buf[nb] = toIds(mine)[0]; buf[nb + 1] = toIds(mine)[1];
                myBest.key = fastKey(buf, nb + 2, fr);
            }
            for (let i = 0; i < n; i++)
                for (let j = i + 1; j < n; j++) {
                    buf[nb] = ids[i]; buf[nb + 1] = ids[j];
                    const key = fastKey(buf, nb + 2, fr);
                    count({ rank: classOf[Math.floor(key / P5)], key });
                }
        } else {
            const triples = triplesOf(board);
            const pair = new Array(n * n);
            for (let i = 0; i < n; i++)
                for (let j = i + 1; j < n; j++) pair[i * n + j] = bestTwoPlusThree([deck[i], deck[j]], triples, rules);
            const better = (x, y) => (x.key >= y.key ? x : y);
            for (let a = 0; a < n; a++)
                for (let b = a + 1; b < n; b++) {
                    const ab = pair[a * n + b];
                    for (let c = b + 1; c < n; c++) {
                        const abc = better(better(ab, pair[a * n + c]), pair[b * n + c]);
                        for (let d = c + 1; d < n; d++) {
                            count(better(better(better(abc, pair[a * n + d]), pair[b * n + d]), pair[c * n + d]));
                        }
                    }
                }
        }
        return { boardBest, myBest, wins, ties, total, dist };
    }

    // Verdict for one known opponent hand (used by the tests against an independent evaluator): 1 / 0 / -1.
    function compareHoles(variant, myHole, oppHole, board) {
        const rules = makeRules(variant);
        const a = bestHand(myHole, board, rules), b = bestHand(oppHole, board, rules);
        return a.key > b.key ? 1 : (a.key < b.key ? -1 : 0);
    }

    // ================= Exact showdown equity and outs (Hold'em / Short Deck; docs/EXPECTED_EQUITY.md) =================
    // Cards become integers rank * 4 + suit (rank 2..14). fastKey() scores 5..7 cards without allocating: the best
    // hand of every class present is keyed (variant strength of the class, then up to 5 kickers, base 15, the same
    // packing as withKey) and the largest key wins, so the variant's class order decides (Short Deck: flush over full
    // house, trips vs straight by room option).
    const P4 = 50625, P5 = 759375;     // 15^4, 15^5
    const STRAIGHT_TABLES = {};

    // straight high card for every 15-bit rank mask (0 = no straight); the ace also plays below the lowest rank
    function straightTable(minRank) {
        if (STRAIGHT_TABLES[minRank]) return STRAIGHT_TABLES[minRank];
        const low = minRank - 1;
        const t = new Uint8Array(1 << 15);
        for (let m = 0; m < (1 << 15); m++) {
            const mm = (m & (1 << 14)) ? (m | (1 << low)) : m;
            for (let h = 14; h >= low + 4; h--) {
                if (((mm >> (h - 4)) & 31) === 31) { t[m] = h; break; }
            }
        }
        STRAIGHT_TABLES[minRank] = t;
        return t;
    }

    function fastRules(rules) {
        const ord = new Int32Array(11);
        for (let c = 1; c <= 10; c++) ord[c] = rules.order[c];
        return { minRank: rules.minRank, ord, st: straightTable(rules.minRank) };
    }

    const _cnt = new Int8Array(16), _sm = new Int32Array(4), _sc = new Int8Array(4);

    function fastKey(ids, n, fr) {
        _cnt.fill(0);
        _sm[0] = _sm[1] = _sm[2] = _sm[3] = 0;
        _sc[0] = _sc[1] = _sc[2] = _sc[3] = 0;
        let rm = 0;
        for (let i = 0; i < n; i++) {
            const c = ids[i], r = c >> 2, s = c & 3;
            _cnt[r]++; _sm[s] |= 1 << r; _sc[s]++; rm |= 1 << r;
        }
        const ord = fr.ord, st = fr.st, lo = fr.minRank;
        let best = -1;
        for (let s = 0; s < 4; s++) {
            if (_sc[s] < 5) continue;
            const m = _sm[s], h = st[m];
            if (h) return h === 14 ? ord[10] * P5 + 14 * P4 : ord[9] * P5 + h * P4;   // top class in every order
            let k = 0, got = 0;
            for (let r = 14; r >= lo && got < 5; r--) if (m & (1 << r)) { k = k * 15 + r; got++; }
            best = ord[6] * P5 + k;
        }
        let q = 0, t1 = 0, t2 = 0, p1 = 0, p2 = 0, p3 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, s5 = 0, top = 0;
        for (let r = 14; r >= lo; r--) {
            const c = _cnt[r];
            if (c === 0) continue;
            if (!top) top = r;
            if (c === 4) q = r;
            else if (c === 3) { if (!t1) t1 = r; else if (!t2) t2 = r; }
            else if (c === 2) { if (!p1) p1 = r; else if (!p2) p2 = r; else if (!p3) p3 = r; }
            else if (!s1) s1 = r; else if (!s2) s2 = r; else if (!s3) s3 = r; else if (!s4) s4 = r; else if (!s5) s5 = r;
        }
        let k;
        if (q) {
            let kick = 0;
            for (let r = 14; r >= lo; r--) if (r !== q && _cnt[r]) { kick = r; break; }
            k = ord[8] * P5 + q * P4 + kick * 3375;
            if (k > best) best = k;
        }
        if (t1 && (t2 || p1)) {
            k = ord[7] * P5 + t1 * P4 + (t2 > p1 ? t2 : p1) * 3375;
            if (k > best) best = k;
        }
        const sh = st[rm];
        if (sh) { k = ord[5] * P5 + sh * P4; if (k > best) best = k; }
        if (t1) { k = ord[4] * P5 + t1 * P4 + s1 * 3375 + s2 * 225; if (k > best) best = k; }
        if (best >= 0 && best >= 6 * P5) return best;     // nothing below a full house / flush can beat it
        if (p1 && p2) {
            k = ord[3] * P5 + p1 * P4 + p2 * 3375 + (p3 > s1 ? p3 : s1) * 225;
            if (k > best) best = k;
        } else if (p1) {
            k = ord[2] * P5 + p1 * P4 + s1 * 3375 + s2 * 225 + s3 * 15;
            if (k > best) best = k;
        }
        k = ord[1] * P5 + s1 * P4 + s2 * 3375 + s3 * 225 + s4 * 15 + s5;
        if (k > best) best = k;
        return best;
    }

    const SUIT_INDEX = { '♠': 0, '♥': 1, '♦': 2, '♣': 3 };
    function toIds(cards) { return cards.map(c => c.value * 4 + SUIT_INDEX[c.suit]); }

    /*
     * equity(variant, myHole, board, opponents?) -> {win, tie, lose, total, equity, outs}
     * Exact enumeration: every opponent hole hand from the unseen cards (or only the given `opponents`, each a list of
     * 2 cards) x every remaining board. win/tie/lose count (opponent hand, board) pairs; equity = (win + tie/2)/total.
     * outs (flop and turn; null on the river): over the opponent hands that beat me NOW, `behind` = how many there are,
     * `sum` = for each of them the unseen cards (not in that hand) after which I am ahead or tied, added up;
     * `avg` = sum / behind (the outs count shown), `prob` = sum / (behind * cardsLeft) = the chance the next card is
     * an out given that the opponent holds a hand that beats me now (cardsLeft = unseen cards minus the 2 in his hand).
     * Hold'em and Short Deck only (Omaha: null).
     */
    function equity(variant, myHole, board, opponents) {
        const rules = makeRules(variant);
        if (rules.omaha || !myHole || myHole.length !== 2 || board.length > 5) return null;
        const fr = fastRules(rules);
        const mine = toIds(myHole), bd = toIds(board);
        const oppList = opponents ? opponents.map(toIds) : null;
        const known = oppList ? oppList.flat() : [];
        const deck = toIds(remainingDeck([...myHole, ...board], rules)).filter(c => !known.includes(c));
        const n = deck.length, nb = bd.length, need = 5 - nb;
        const used = new Uint8Array(n);
        const buf = new Int32Array(7), me = new Int32Array(7);
        for (let i = 0; i < nb; i++) { buf[i] = bd[i]; me[i] = bd[i]; }
        me[5] = mine[0]; me[6] = mine[1];
        let win = 0, tie = 0, lose = 0;

        // one full board is in buf[0..4] / me[0..4]: score me once, every opponent hand not using `used` cards
        const score = () => {
            const my = fastKey(me, 7, fr);
            if (oppList) {
                for (const o of oppList) {
                    buf[5] = o[0]; buf[6] = o[1];
                    const v = fastKey(buf, 7, fr);
                    if (my > v) win++; else if (my === v) tie++; else lose++;
                }
                return;
            }
            for (let a = 0; a < n; a++) {
                if (used[a]) continue;
                buf[5] = deck[a];
                for (let b = a + 1; b < n; b++) {
                    if (used[b]) continue;
                    buf[6] = deck[b];
                    const v = fastKey(buf, 7, fr);
                    if (my > v) win++; else if (my === v) tie++; else lose++;
                }
            }
        };
        if (need === 0) score();
        else if (need === 1) {
            for (let i = 0; i < n; i++) {
                buf[4] = me[4] = deck[i]; used[i] = 1;
                score();
                used[i] = 0;
            }
        } else if (need === 2) {
            for (let i = 0; i < n; i++) {
                buf[3] = me[3] = deck[i]; used[i] = 1;
                for (let j = i + 1; j < n; j++) {
                    buf[4] = me[4] = deck[j]; used[j] = 1;
                    score();
                    used[j] = 0;
                }
                used[i] = 0;
            }
        } else {
            return null;     // preflop: use the 169-class table (preflopEquity)
        }
        const total = win + tie + lose;
        return { win, tie, lose, total, equity: total ? (win + tie / 2) / total : 0,
                 outs: need > 0 ? outs(fr, mine, bd, deck, oppList) : null };
    }

    function outs(fr, mine, bd, deck, oppList) {
        const nb = bd.length, n = deck.length;
        const cur = new Int32Array(nb + 2), nxt = new Int32Array(nb + 3);
        for (let i = 0; i < nb; i++) { cur[i] = bd[i]; nxt[i] = bd[i]; }
        cur[nb] = mine[0]; cur[nb + 1] = mine[1];
        const myNow = fastKey(cur, nb + 2, fr);
        nxt[nb + 1] = mine[0]; nxt[nb + 2] = mine[1];
        const myNext = new Int32Array(n);
        for (let c = 0; c < n; c++) { nxt[nb] = deck[c]; myNext[c] = fastKey(nxt, nb + 3, fr); }
        const hands = [];
        if (oppList) oppList.forEach(o => hands.push(o));
        else for (let a = 0; a < n; a++) for (let b = a + 1; b < n; b++) hands.push([deck[a], deck[b]]);
        let behind = 0, sum = 0;
        for (const h of hands) {
            cur[nb] = h[0]; cur[nb + 1] = h[1];
            if (fastKey(cur, nb + 2, fr) <= myNow) continue;
            behind++;
            nxt[nb + 1] = h[0]; nxt[nb + 2] = h[1];
            for (let c = 0; c < n; c++) {
                const card = deck[c];
                if (card === h[0] || card === h[1]) continue;
                nxt[nb] = card;
                if (myNext[c] >= fastKey(nxt, nb + 3, fr)) sum++;
            }
        }
        // cards the next card can be, seen from a hand that beats me: unseen to me minus his two (a known hand is
        // already outside `deck`)
        const cardsLeft = oppList ? n : n - 2;
        return { behind, sum, cardsLeft, avg: behind ? sum / behind : 0, prob: behind ? sum / (behind * cardsLeft) : 0 };
    }

    // Preflop: the exact 169-class value vs one random hand (Hold'em only), from the table generated once by
    // tools/gen_preflop_equity.js (static/js/preflop_equity_nlhe.js). Returns null when not available.
    const RANK_CHARS = { 14: 'A', 13: 'K', 12: 'Q', 11: 'J', 10: 'T', 9: '9', 8: '8', 7: '7', 6: '6', 5: '5', 4: '4',
                         3: '3', 2: '2' };
    function handClass(hole) {
        const a = hole[0].value, b = hole[1].value;
        const hi = Math.max(a, b), lo = Math.min(a, b);
        if (hi === lo) return RANK_CHARS[hi] + RANK_CHARS[lo];
        return RANK_CHARS[hi] + RANK_CHARS[lo] + (hole[0].suit === hole[1].suit ? 's' : 'o');
    }
    function preflopEquity(variant, myHole) {
        const rules = makeRules(variant);
        const table = root.PREFLOP_EQUITY_NLHE;
        if (rules.name !== 'nlhe' || !table || !myHole || myHole.length !== 2) return null;
        const cls = handClass(myHole), row = table.classes[cls];
        if (!row) return null;
        const [win, tie, total] = row;
        return { cls, win, tie, lose: total - win - tie, total, equity: (win + tie / 2) / total };
    }

    // ---- off the main thread: the same file runs as a Web Worker; equityAsync() posts the job to it ----
    const scriptUrl = (typeof document !== 'undefined' && document.currentScript && document.currentScript.src) || null;
    let worker = null, workerUrl = scriptUrl, seq = 0, pending = null;

    function setWorkerUrl(url) {
        if (worker) { worker.terminate(); worker = null; }
        workerUrl = url;
    }
    function getWorker() {
        if (worker || !workerUrl || typeof Worker === 'undefined') return worker;
        try {
            worker = new Worker(workerUrl);
            worker.onmessage = (e) => {
                const p = pending;
                if (p && p.id === e.data.id) { pending = null; p.resolve(e.data.result); }
            };
            worker.onerror = () => {
                const p = pending;
                pending = null;
                if (worker) worker.terminate();
                worker = null;
                workerUrl = null;          // fall back to the main thread from now on
                if (p) p.resolve(equity(p.args[0], p.args[1], p.args[2], p.args[3]));
            };
        } catch (e) {
            worker = null;
            workerUrl = null;
        }
        return worker;
    }
    // Resolves with equity(...). A newer call cancels an unfinished one (its promise resolves with null).
    function equityAsync(variant, myHole, board, opponents) {
        if (pending) {
            const p = pending;
            pending = null;
            if (worker) { worker.terminate(); worker = null; }
            p.resolve(null);
        }
        const w = getWorker();
        const args = [variant, myHole, board, opponents || null];
        if (!w) return Promise.resolve(equity(...args));    // no Worker support: compute here
        return new Promise((resolve) => {
            const id = ++seq;
            pending = { id, resolve, args };
            w.postMessage({ id, args });
        });
    }

    root.HandAnalysis = { makeRules, evaluateAny, bestHand, bestOfAny, analyze, compareHoles, remainingDeck,
                          fastKey, fastRules, toIds, equity, equityAsync, setWorkerUrl, getWorker, preflopEquity,
                          handClass };

    if (typeof document === 'undefined' && typeof self !== 'undefined' && typeof importScripts === 'function') {
        self.onmessage = (e) => {
            const a = e.data.args;
            self.postMessage({ id: e.data.id, result: equity(a[0], a[1], a[2], a[3]) });
        };
    }
})(typeof window !== 'undefined' ? window : globalThis);
