// Frozen copy of the hand-analysis panel's evaluator from templates/table.html at 3b3cc50 (lines 186-307),
// before the panel moved to static/js/hand_analysis.js. tests/test_hand_analysis_reference.py checks that the
// new module gives the same NLHE numbers as this code. Do not edit.

    // ========== 手牌评估器（与 poker_engine/hand_evaluator.py 逻辑一致）==========
    const HAND_NAMES = ['', '高牌', '一对', '两对', '三条', '顺子', '同花', '葫芦', '四条', '同花顺', '皇家同花顺'];

    function rankToStr(v) {
        return {2:'2',3:'3',4:'4',5:'5',6:'6',7:'7',8:'8',9:'9',10:'10',11:'J',12:'Q',13:'K',14:'A'}[v] || String(v);
    }

    // 评估任意张数牌的最好牌型（对应 Python _evaluate_cards）
    function evaluateAny(cards) {
        if (cards.length === 0) return { rank: 1, kickers: [] };
        const ranks = cards.map(c => c.value);
        const suits = cards.map(c => c.suit);
        const rankCounts = {};
        ranks.forEach(r => { rankCounts[r] = (rankCounts[r] || 0) + 1; });
        const sortedRanks = [...ranks].sort((a, b) => b - a);
        const uniqueRanks = [...new Set(ranks)].sort((a, b) => b - a);
        const isFlush = new Set(suits).size === 1 && cards.length === 5;
        const st = isStraightRanks(uniqueRanks);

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

        if (st.is && isFlush) {
            return st.high === 14 ? { rank: 10, kickers: [14] } : { rank: 9, kickers: [st.high] };
        }
        if (fours.length) {
            const kicker = uniqueRanks.find(r => !fours.includes(r)) || 0;
            return { rank: 8, kickers: [fours[0], kicker] };
        }
        if (threes.length && pairs.length) {
            return { rank: 7, kickers: [threes[0], pairs[0]] };
        }
        if (isFlush) {
            return { rank: 6, kickers: sortedRanks.slice(0, 5) };
        }
        if (st.is) {
            return { rank: 5, kickers: [st.high] };
        }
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

    // 检查顺子（uniqueRanks 已降序）
    function isStraightRanks(uniqueRanks) {
        if (uniqueRanks.length < 5) return { is: false, high: 0 };
        for (let i = 0; i <= uniqueRanks.length - 5; i++) {
            if (uniqueRanks[i] - uniqueRanks[i + 4] === 4) return { is: true, high: uniqueRanks[i] };
        }
        const s = new Set(uniqueRanks);
        if (s.has(14) && s.has(2) && s.has(3) && s.has(4) && s.has(5)) return { is: true, high: 5 };
        return { is: false, high: 0 };
    }

    // 7张（或任意张）牌中选最好5张（对应 Python evaluate_hand）
    function evaluateHand(cards) {
        if (cards.length < 5) return evaluateAny(cards);
        let best = { rank: 0, kickers: [] };
        const n = cards.length;
        for (let i = 0; i < n - 4; i++)
            for (let j = i + 1; j < n - 3; j++)
                for (let k = j + 1; k < n - 2; k++)
                    for (let l = k + 1; l < n - 1; l++)
                        for (let m = l + 1; m < n; m++) {
                            const h = evaluateAny([cards[i], cards[j], cards[k], cards[l], cards[m]]);
                            if (h.rank > best.rank || (h.rank === best.rank && kickersCompare(h.kickers, best.kickers) > 0)) {
                                best = h;
                            }
                        }
        return best;
    }

    // kickers 逐位比较
    function kickersCompare(a, b) {
        for (let i = 0; i < Math.max(a.length, b.length); i++) {
            const x = a[i] || 0, y = b[i] || 0;
            if (x !== y) return x > y ? 1 : -1;
        }
        return 0;
    }

    // 两手牌比较：1/0/-1
    function compareHands(h1, h2) {
        if (h1.rank !== h2.rank) return h1.rank > h2.rank ? 1 : -1;
        return kickersCompare(h1.kickers, h2.kickers);
    }

    // 牌型中文描述（对应 Python hand_to_string）
    function handToString(hand) {
        const k = hand.kickers;
        switch (hand.rank) {
            case 10: return I18N.t('皇家同花顺');
            case 9: return I18N.t('{0}高同花顺', rankToStr(k[0]));
            case 8: return I18N.t('四条{0}', rankToStr(k[0]));
            case 7: return I18N.t('{0}满{1}', rankToStr(k[0]), rankToStr(k[1]));
            case 6: return I18N.t('{0}高同花', rankToStr(k[0]));
            case 5: return I18N.t('{0}高顺子', rankToStr(k[0]));
            case 4: return I18N.t('三条{0}', rankToStr(k[0]));
            case 3: return I18N.t('{0}和{1}两对', rankToStr(k[0]), rankToStr(k[1]));
            case 2: return I18N.t('一对{0}', rankToStr(k[0]));
            default: return I18N.t('{0}高牌', rankToStr(k[0]));
        }
    }
