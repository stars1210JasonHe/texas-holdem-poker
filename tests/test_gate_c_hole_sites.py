"""Gate (c): no hard-coded hole-card count left (PLAN Phase 2).

The scanner's patterns are pinned in tests/gate_c_sites.py. Its control: on ffdf949 it reports
python_hits=14 template_hits=2 (recorded in the commit that added it); test_scanner_still_finds_sites
re-checks that it still finds a planted site, so a scanner that silently matches nothing fails here.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import gate_c_sites  # noqa: E402


def test_no_hardcoded_hole_card_counts():
    py_hits, tpl_hits = gate_c_sites.scan(REPO)
    assert py_hits == [] and tpl_hits == [], py_hits + tpl_hits


def test_equity_opponent_filter_uses_variant():
    with open(os.path.join(REPO, 'poker_engine', 'equity.py'), encoding='utf-8') as f:
        src = f.read()
    assert re.search(r'opponent_holes if len\(h\) == variant\.hole_cards', src)
    assert not re.search(r'len\(h\) == 2', src)


def test_scanner_still_finds_sites(tmp_path):
    (tmp_path / 'poker_engine').mkdir()
    (tmp_path / 'poker_engine' / 'x.py').write_text(
        'if len(player.hole_cards) == 2:\n    pass\ncards = deck.deal_cards(2)\nn == 2\n', encoding='utf-8')
    (tmp_path / 'templates').mkdir()
    (tmp_path / 'templates' / 't.html').write_text(
        'if (cards && cards.length === 2) {}\nif (players.length === 2) {}\n', encoding='utf-8')
    py_hits, tpl_hits = gate_c_sites.scan(str(tmp_path))
    assert len(py_hits) == 2 and len(tpl_hits) == 1, (py_hits, tpl_hits)
