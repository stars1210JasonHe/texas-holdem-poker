"""pytest configuration.

The files tests/test_*.py written as scripts (check() + print) run their checks at import time, and
test_bot_games.py patches Table._execute_action for the whole process. Imported together in one pytest
process, that patch leaked into test_table_rules.py. So pytest does not import those scripts;
tests/test_scripts.py runs each of them in its own subprocess instead.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SCRIPT_TESTS = [
    'test_bot_games.py',
    'test_bot_strategy.py',
    'test_equity.py',
    'test_game_over.py',
    'test_table_rules.py',
]
collect_ignore = SCRIPT_TESTS + ['bench_bot_strength.py']
