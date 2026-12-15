"""A stand-in for `pfsolve serve` in tests/test_river_solver.py: one JSON request per stdin line, one JSON reply per
stdout line. The request's "fake" field picks the behaviour: ok (echo the request with this process id), hang (never
answer), die (exit without answering), error (an error reply), garbage (a line that is not JSON)."""
import json
import os
import sys
import time

for line in sys.stdin:
    req = json.loads(line)
    mode = req.get('fake', 'ok')
    if mode == 'hang':
        time.sleep(600)
    elif mode == 'die':
        sys.exit(3)
    elif mode == 'error':
        print(json.dumps({'ok': False, 'error': 'boom'}), flush=True)
    elif mode == 'garbage':
        print('not json', flush=True)
    else:
        print(json.dumps({'ok': True, 'pid': os.getpid(), 'echo': req, 'argv': sys.argv[1:]}), flush=True)
