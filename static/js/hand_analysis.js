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
            for (let i = 0; i < n; i++)
                for (let j = i + 1; j < n; j++) count(bestOfAny([deck[i], deck[j], ...board], rules));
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

    root.HandAnalysis = { makeRules, evaluateAny, bestHand, bestOfAny, analyze, compareHoles, remainingDeck };
})(typeof window !== 'undefined' ? window : globalThis);
