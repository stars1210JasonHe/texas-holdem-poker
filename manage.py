"""Admin commands for accounts (WS5). Run on the server, in the same data directory as the game
(POKER_DATA_DIR / POKER_DB_PATH, or the folder the game runs from).

  python manage.py claim-code NAME [--hours H]   print a one-time code that lets the owner of NAME (a name without a
                                                 password, e.g. from before accounts) set a password for it.
                                                 POKER_NAME_CLAIM=code (the default). Valid H hours (default 168).
  python manage.py reset-password NAME [--hours H]
                                                 remove NAME's password (every session of it ends) and print a
                                                 claim code for it, to hand to the real owner after a dispute.
"""
import argparse
import sys
import time

import auth
from database import db


def _issue_code(user, hours):
    code = auth.new_claim_code()
    db.set_claim_code(user['id'], auth.claim_code_digest(code), time.time() + hours * 3600)
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(description='Poker account admin')
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('claim-code', 'reset-password'):
        c = sub.add_parser(name)
        c.add_argument('nickname')
        c.add_argument('--hours', type=float, default=auth.CLAIM_CODE_TTL_S / 3600)
    args = ap.parse_args(argv)
    user = db.get_user_by_nickname(args.nickname)
    if user is None:
        print(f'no user named {args.nickname!r}', file=sys.stderr)
        return 2
    if args.cmd == 'claim-code':
        if user.get('password_hash'):
            print(f'{args.nickname!r} already has a password; use reset-password', file=sys.stderr)
            return 2
    else:
        db.reset_password(user['id'])
    if auth.NAME_CLAIM != 'code':
        print(f'note: POKER_NAME_CLAIM={auth.NAME_CLAIM}; claim codes are only checked in "code" mode',
              file=sys.stderr)
    code = _issue_code(user, args.hours)
    print(code)
    print(f'claim code for {args.nickname!r}, valid {args.hours:g} h, single use', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
