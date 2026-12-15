#!/usr/bin/env node
/*
 * Exact Hold'em preflop equity of each of the 169 hand classes vs ONE random opponent hand, for the table panel.
 *
 *     node tools/gen_preflop_equity.js [--workers 4]      # writes static/js/preflop_equity_nlhe.js (a few minutes)
 *
 * Method (exact enumeration, no sampling): for every 5-card board B of the 2,598,960, score every 2-card holding h
 * from the 47 other cards with the panel's evaluator (HandAnalysis.fastKey, static/js/hand_analysis.js), v(h).
 * For each holding m = {x, y}, the opponent holdings that share no card with m and beat / tie it are counted with
 * inclusion-exclusion on sorted values:
 *     below(m) = #{o : v(o) < v(m)} - #{o containing x : v(o) < v(m)} - #{o containing y : v(o) < v(m)}
 *     equal(m) = #{o : v(o) = v(m)} - #{o containing x : ...} - #{o containing y : ...} + 1   (m itself)
 * (the only holding containing both x and y is m itself). Summed over boards and over the combos of a class this is
 * every (my combo, opponent combo, board) triple with no shared card, each once: per combo C(50,5) boards x C(45,2)
 * opponent hands. Stored per class as integers [win, tie, total]; equity = (win + tie / 2) / total.
 * Cross-checked in tests/test_equity_panel.py against tools/data/hu_allin_equity_169.json (an exact 169 x 169
 * matrix from a separate numpy evaluator): 2 * win + tie must equal that matrix's row sum of num2, exactly.
 */
'use strict';
const path = require('path');
const fs = require('fs');
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads');

const REPO = path.resolve(__dirname, '..');
require(path.join(REPO, 'static', 'js', 'hand_analysis.js'));
const HA = globalThis.HandAnalysis;
const RANKS = '23456789TJQKA';

function className(c1, c2) {
    const r1 = c1 >> 2, r2 = c2 >> 2, hi = Math.max(r1, r2), lo = Math.min(r1, r2);
    if (hi === lo) return RANKS[hi - 2] + RANKS[lo - 2];
    return RANKS[hi - 2] + RANKS[lo - 2] + ((c1 & 3) === (c2 & 3) ? 's' : 'o');
}

function classNames() {
    const out = [];
    for (let hi = 14; hi >= 2; hi--) {
        out.push(RANKS[hi - 2] + RANKS[hi - 2]);
        for (let lo = hi - 1; lo >= 2; lo--) out.push(RANKS[hi - 2] + RANKS[lo - 2] + 's', RANKS[hi - 2] + RANKS[lo - 2] + 'o');
    }
    return out;
}

function lowerBound(a, n, x) { let lo = 0, hi = n; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < x) lo = m + 1; else hi = m; } return lo; }
function upperBound(a, n, x) { let lo = 0, hi = n; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] <= x) lo = m + 1; else hi = m; } return lo; }

// boards whose lowest card index is in `firsts`; returns per-class [win2, tie] sums as plain numbers
function run(firsts) {
    const fr = HA.fastRules(HA.makeRules({ name: 'nlhe' }));
    const deck = [];
    for (let r = 2; r <= 14; r++) for (let s = 0; s < 4; s++) deck.push(r * 4 + s);
    const names = classNames(), index = {};
    names.forEach((n, i) => { index[n] = i; });
    const cls = new Int16Array(52 * 52);
    for (let i = 0; i < 52; i++) for (let j = 0; j < 52; j++) if (i !== j) cls[i * 52 + j] = index[className(deck[i], deck[j])];
    const win = new Float64Array(169), tie = new Float64Array(169), total = new Float64Array(169);
    const buf = new Int32Array(7);
    const rest = new Int32Array(47);
    const hx = new Int32Array(1081), hy = new Int32Array(1081), hv = new Int32Array(1081);
    const sorted = new Int32Array(1081);
    const perCard = new Int32Array(52 * 46), perLen = new Int32Array(52);
    let boards = 0;
    for (const a of firsts) {
        for (let b = a + 1; b < 52; b++) for (let c = b + 1; c < 52; c++) for (let d = c + 1; d < 52; d++)
            for (let e = d + 1; e < 52; e++) {
                buf[0] = deck[a]; buf[1] = deck[b]; buf[2] = deck[c]; buf[3] = deck[d]; buf[4] = deck[e];
                let k = 0;
                for (let i = 0; i < 52; i++) if (i !== a && i !== b && i !== c && i !== d && i !== e) rest[k++] = i;
                perLen.fill(0);
                let h = 0;
                for (let i = 0; i < 47; i++) {
                    const x = rest[i];
                    buf[5] = deck[x];
                    for (let j = i + 1; j < 47; j++) {
                        const y = rest[j];
                        buf[6] = deck[y];
                        const v = HA.fastKey(buf, 7, fr);
                        hx[h] = x; hy[h] = y; hv[h] = v; sorted[h] = v; h++;
                        perCard[x * 46 + perLen[x]++] = v;
                        perCard[y * 46 + perLen[y]++] = v;
                    }
                }
                sorted.sort();
                for (let i = 0; i < 47; i++) perCard.subarray(rest[i] * 46, rest[i] * 46 + 46).sort();
                for (let m = 0; m < 1081; m++) {
                    const v = hv[m], x = hx[m], y = hy[m];
                    const px = perCard.subarray(x * 46, x * 46 + 46), py = perCard.subarray(y * 46, y * 46 + 46);
                    const lt = lowerBound(sorted, 1081, v), le = upperBound(sorted, 1081, v);
                    const ltx = lowerBound(px, 46, v), lex = upperBound(px, 46, v);
                    const lty = lowerBound(py, 46, v), ley = upperBound(py, 46, v);
                    const below = lt - ltx - lty;
                    const equal = (le - lt) - (lex - ltx) - (ley - lty) + 1;
                    const ci = cls[x * 52 + y];
                    win[ci] += below; tie[ci] += equal; total[ci] += 990;
                }
                boards++;
            }
    }
    return { win: Array.from(win), tie: Array.from(tie), total: Array.from(total), boards };
}

if (!isMainThread) {
    parentPort.postMessage(run(workerData.firsts));
} else {
    const arg = process.argv.indexOf('--workers');
    const nw = Math.max(1, Math.min(4, arg > 0 ? parseInt(process.argv[arg + 1], 10) : 4));
    // first board card 0..47; spread them so every worker gets a similar number of boards
    const firsts = Array.from({ length: nw }, () => []);
    for (let a = 0; a <= 47; a++) firsts[a % (2 * nw) < nw ? a % nw : 2 * nw - 1 - (a % (2 * nw))].push(a);
    const t0 = Date.now();
    Promise.all(firsts.map(f => new Promise((resolve, reject) => {
        const w = new Worker(__filename, { workerData: { firsts: f } });
        w.on('message', resolve);
        w.on('error', reject);
    }))).then(parts => {
        const names = classNames();
        const win = new Array(169).fill(0), tie = new Array(169).fill(0), total = new Array(169).fill(0);
        let boards = 0;
        for (const p of parts) {
            boards += p.boards;
            for (let i = 0; i < 169; i++) { win[i] += p.win[i]; tie[i] += p.tie[i]; total[i] += p.total[i]; }
        }
        if (boards !== 2598960) throw new Error('board count ' + boards);
        const classes = {};
        names.forEach((n, i) => {
            const combos = n.length === 2 ? 6 : (n[2] === 's' ? 4 : 12);
            if (total[i] !== combos * 2118760 * 990) throw new Error('total for ' + n);
            if (!Number.isSafeInteger(win[i]) || !Number.isSafeInteger(tie[i])) throw new Error('not an integer: ' + n);
            classes[n] = [win[i], tie[i], total[i]];
        });
        const data = {
            generator: 'tools/gen_preflop_equity.js',
            method: 'exact: every board, every card-disjoint opponent hand; [win, tie, total] counts per class, ' +
                    'equity = (win + tie / 2) / total',
            boards, classes,
        };
        const out = path.join(REPO, 'static', 'js', 'preflop_equity_nlhe.js');
        fs.writeFileSync(out, '// Generated by tools/gen_preflop_equity.js; do not edit by hand.\n' +
            '// Exact Hold\'em preflop equity of each hand class vs one random opponent hand: [win, tie, total].\n' +
            'globalThis.PREFLOP_EQUITY_NLHE = ' + JSON.stringify(data) + ';\n', 'utf8');
        const aa = classes.AA;
        console.log(`wrote ${out} in ${((Date.now() - t0) / 1000).toFixed(0)} s; AA equity ` +
                    `${(100 * (aa[0] + aa[1] / 2) / aa[2]).toFixed(3)}%`);
    }).catch(e => { console.error(e); process.exit(1); });
}
