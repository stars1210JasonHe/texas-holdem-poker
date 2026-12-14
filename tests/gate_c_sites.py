"""Gate (c): hard-coded hole-card counts (PLAN.md Phase 2).

Python pattern (pinned): len(...hole...) ==/!= 2  or  deal_cards(2), over .py outside tests/.
Template pattern: `length ===? 2` on a line that names a card variable, in templates/*.html.
Prints every hit with file:line and the totals; exit 0 iff both totals are 0.
Usage: python tests/gate_c_sites.py [repo_root]
"""
import os
import re
import sys

PY_PAT = re.compile(r"len\([^)]*hole[^)]*\)\s*[!=]=\s*2|deal_cards\(2\)")
TPL_PAT = re.compile(r"length\s*===?\s*2")
CARD_WORD = re.compile(r"card", re.IGNORECASE)


def scan(root):
    py_hits, tpl_hits = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        parts = rel.replace('\\', '/').split('/')
        if parts[0] in ('tests', '.git', '.venv', 'venv', 'node_modules', '__pycache__'):
            dirnames[:] = []
            continue
        for fn in filenames:
            path = os.path.join(dirpath, fn)
            if fn.endswith('.py'):
                with open(path, encoding='utf-8', errors='replace') as f:
                    for i, line in enumerate(f, 1):
                        if PY_PAT.search(line):
                            py_hits.append((os.path.relpath(path, root), i, line.strip()))
            elif fn.endswith('.html') and parts[0] == 'templates':
                with open(path, encoding='utf-8', errors='replace') as f:
                    for i, line in enumerate(f, 1):
                        if TPL_PAT.search(line) and CARD_WORD.search(line):
                            tpl_hits.append((os.path.relpath(path, root), i, line.strip()))
    return py_hits, tpl_hits


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py_hits, tpl_hits = scan(root)
    for f, i, l in py_hits:
        print(f"PY  {f}:{i}: {l}")
    for f, i, l in tpl_hits:
        print(f"TPL {f}:{i}: {l}")
    print(f"python_hits={len(py_hits)} template_hits={len(tpl_hits)}")
    return 0 if not py_hits and not tpl_hits else 1


if __name__ == '__main__':
    sys.exit(main())
