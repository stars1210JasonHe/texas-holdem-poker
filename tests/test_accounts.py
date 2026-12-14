"""WS5 accounts (tests/accounts_driver.py, one scenario per process).

Measured on 02ab8c6 (before accounts) with the same driver:
- live_name: another socket typing a seated guest's name mid-hand got that guest's id (register 'ok', same id).
- live_name: also /api/join with the name while she was connected -> 200, and mid-hand in her grace -> same id.
- per_player_api: /api/win_probability for a seated human answered 200 with no session and 200 to another
  player's session. The showdown summary/history answered 500 to everyone on a fresh database (no
  showdown_details table; game_logger now creates it at init) and, with the table present, 200 for any id to an
  anonymous caller and to another player's session.
- account / claim / rate_limit / require_accounts: the endpoints did not exist (404).
"""
import json, os, subprocess, sys, tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def scenario(name, *args, cwd=None, **env):
    full = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE='threading',
                **{k: str(v) for k, v in env.items()})
    for k in ('POKER_SECRET_KEY', 'SECRET_KEY', 'POKER_NAME_CLAIM', 'POKER_REQUIRE_ACCOUNTS'):
        if k not in env:
            full.pop(k, None)

    def run(d):
        r = subprocess.run([sys.executable, os.path.join(HERE, 'accounts_driver.py'), name, *args], cwd=d,
                           env=full, capture_output=True, encoding='utf-8', errors='replace', timeout=300)
        lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
        assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stderr or "")[-2500:]}'
        out = json.loads(lines[-1][len('RESULT '):])
        assert 'exception' not in out, out['exception']
        return out
    if cwd is not None:
        return run(cwd)
    with tempfile.TemporaryDirectory() as d:
        return run(d)


def test_a_guest_name_in_live_use_cannot_be_taken():
    out = scenario('live_name')
    assert not out['dora_seated'], out                                              # connected, no seat:
    assert out['lobby_name_taken'] == ['error', 'name_in_use'], out                 # the socket alone holds it
    assert out['lobby_name_join'] == 409, out
    assert out['hand_live'] and out['hand_still_live'], out
    assert out['taken_while_connected'] == ['error', 'name_in_use'], out
    assert out['join_while_connected'] == 409, out
    assert out['alice_sockets_left'] == 0, out                                       # so only the seat holds the name
    assert out['taken_in_grace_mid_hand'] == ['error', 'name_in_use'], out          # seat in an unsettled hand
    assert out['alice_id_ok'], out                                                  # page reload, same cookie
    assert out['same_cookie_in_grace'][0] == 'ok', out                              # back within the grace


def test_a_free_guest_name_can_be_used_again():
    out = scenario('free_name', POKER_RECONNECT_GRACE=0.3)
    assert out['same_id'], out                                                      # today's new-device return


def test_per_player_apis_take_the_player_from_the_session():
    out = scenario('per_player_api')
    assert out['wp_anon_no_csrf'] == 403, out
    assert out['wp_anon'] == 401, out                                               # no session
    assert out['wp_other_session'] == 403, out                                      # someone else's session
    assert out['wp_own'] == 200 and out['wp_own_no_id'] == 200, out
    for name in ('player_showdown_summary', 'player_showdown_history'):
        assert out[f'{name}_anon'] == 401, out
        assert out[f'{name}_other'] == 403, out
        assert out[f'{name}_own'] == 200, out


def test_accounts_passwords_sessions_and_csrf():
    out = scenario('account')
    assert out['join'] == 200 and out['register_own_guest'] == 200 and out['me_account'], out
    assert out['hash_scheme'] == 'scrypt:' and not out['hash_has_password'], out
    assert out['other_join_account_name'][0] == 409, out
    assert out['socket_without_cookie'] == ['error', 'login_required'], out
    assert out['login'] == 200 and out['csrf_rotated_at_login'], out
    assert out['socket_is_ann'], out                       # the socket is the cookie's user, whatever name it sends
    assert out['tampered_cookie_user'] is None, out
    # password change: this session continues, every other session and its socket ends, the old password fails
    assert out['pw_change'] == 200 and out['c1_after_pw'] and not out['c2_after_pw'], out
    assert not out['s2_connected_after_pw'], out
    assert out['old_password_login'] == 401, out
    # logout ends this login and its socket, not another login's
    assert out['logout'] == 200 and not out['c5_after_logout'], out
    assert not out['s5_connected_after_logout'] and out['s6_connected_after_other_logout'], out
    assert out['foreign_csrf'] == 403, out


def test_session_survives_a_restart_with_the_kept_key():
    with tempfile.TemporaryDirectory() as d:
        first = scenario('account', cwd=d)
        assert first['cookie_for_restart'], first
        again = scenario('after_restart', first['cookie_for_restart'], cwd=d)
    assert again['user_after_restart'] == 'Ann', again


def test_login_rate_limit():
    out = scenario('rate_limit')
    assert out['wrong'] == [401] * 5 + [429], out
    assert out['right_while_limited'] == 429, out


def test_claim_code_mode_default():
    out = scenario('claim')
    assert out['no_code'][0] == 403 and out['no_code'][1]['code'] == 'claim_code_required', out
    assert out['cli_rc'] == 0 and out['wrong_code'] == 403, out
    assert out['right_code'] == 200 and out['kept_id'] and out['kept_chips'] == 4321, out
    assert out['code_reused'] == 409, out


def test_claim_open_mode_first_wins():
    out = scenario('claim', POKER_NAME_CLAIM='open')
    assert out['no_code'][0] == 200, out
    assert out['code_reused'] == 409, out


def test_claim_off_mode():
    out = scenario('claim', POKER_NAME_CLAIM='off')
    assert out['no_code'][0] == 403 and out['no_code'][1]['code'] == 'claim_off', out
    assert out['right_code'] == 403, out


def test_require_accounts():
    out = scenario('require_accounts', POKER_REQUIRE_ACCOUNTS=1)
    assert not out['socket_without_session_connected'], out
    assert out['guest_join'] == 403, out
    assert out['register'] == 200 and out['socket_with_session_connected'], out
    assert out['stale_register_account'][0] == 'ok', out                            # control: the account socket
    assert out['stale_session_as_guest'] == ['error', 'login_required'], out        # voided session: no guest name


@pytest.mark.parametrize('setting,foreign,listed', [(None, False, False), ('http://friend.example', False, True),
                                                     ('*', True, True)])
def test_socket_origins(setting, foreign, listed):
    """Any web page could open the game socket (cors_allowed_origins='*'). Now same-origin only unless
    POKER_ALLOWED_ORIGINS lists other origins ('*' = the old behaviour)."""
    env = {} if setting is None else {'POKER_ALLOWED_ORIGINS': setting}
    out = scenario('origins', **env)
    assert out['no_origin'] == 200 and out['same_origin'] == 200, out        # control: the handshake itself works
    assert (out['foreign_origin'] == 200) == foreign, out
    assert (out['listed_origin'] == 200) == listed, out


def test_card_tracking_helper_is_removed():
    """Dead since the original: the button showed only for the nickname 'test', the endpoint read a has_helper column
    no schema has. Removed (the hand-analysis panel covers board cards / remaining counts in bot practice)."""
    out = scenario('card_tracking_removed')
    assert out['endpoint'] == 404, out
    assert out['control_endpoint'] != 404, out                                       # control: a live endpoint
    assert set(out['pages'].values()) == {200} and out['pages_with_button'] == [], out
    assert out['pages_with_control'] == [f for f in out['pages'] if f.startswith('/table/')], out  # control


def test_table_players_carries_no_cards():
    """/api/table_players (the seat picker; anyone may ask) returned every seat row whole, hole_cards included. The
    column is not written during a hand today (measured: empty while the engine held 2 cards each), but a public
    seat list must not carry it at all."""
    out = scenario('table_players')
    assert out['status'] == 200 and out['seats'] == 2 and out['hand_live'], out      # control: a hand is on
    assert set(out['engine_hole_cards'].values()) == {2}, out
    assert 'hole_cards' not in out['row_keys'] and out['rows_with_cards'] == [], out


def test_hardening_from_the_security_read():
    out = scenario('hardening')
    assert out['csrf_right'] == 200, out                                             # control
    assert out['csrf_non_ascii'] == 403, out                                         # was 500 (TypeError)
    assert out['limiter_keys'] <= 3 and out['limiter_newest_kept'], out              # bounded table
    assert out['limiter_hot_blocked'], out
    assert out['login_key_lengths'] and max(out['login_key_lengths']) <= 21, out     # no 5000-char key


def test_secret_key_file(tmp_path, monkeypatch):
    """The key kept in <data dir>/secret_key: created once and reused, no temp file left, never committed, and an
    empty file (a crash between create and write) is refused instead of signing sessions with ''."""
    sys.path.insert(0, os.path.dirname(HERE))
    import auth
    import db_config
    for k in ('POKER_SECRET_KEY', 'SECRET_KEY'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(db_config, 'DATA_DIR', str(tmp_path))
    k1 = auth.load_secret_key()
    assert len(k1) == 64 and auth.load_secret_key() == k1
    assert sorted(p.name for p in tmp_path.iterdir()) == ['secret_key']   # no temp file left
    def no_links(src, dst):
        raise OSError(1, 'hard links not supported')
    monkeypatch.setattr(os, 'link', no_links)                    # a filesystem without hard links: still works
    other = tmp_path / 'other'
    monkeypatch.setattr(db_config, 'DATA_DIR', str(other))
    k2 = auth.load_secret_key()
    assert len(k2) == 64 and auth.load_secret_key() == k2
    assert sorted(p.name for p in other.iterdir()) == ['secret_key']
    monkeypatch.setattr(db_config, 'DATA_DIR', str(tmp_path))
    (tmp_path / 'secret_key').write_text('', encoding='utf-8')
    with pytest.raises(RuntimeError):
        auth.load_secret_key()
    ignored = open(os.path.join(os.path.dirname(HERE), ".gitignore"), encoding='utf-8').read().split()
    assert '*.db' in ignored and 'secret_key' in ignored and 'secret_key.*.tmp' in ignored          # control: the databases are ignored too


def test_seat_inside_the_reconnect_grace_keeps_the_name():
    """A guest seated with chips at a cash table between hands drops out. Inside the reconnect grace another browser
    typing the name got her player id, seat and chips (reported in review with a probe). Now the name is in live use
    until the grace runs out or her pending departure is done; her own browser still comes back."""
    out = scenario('grace_name', POKER_RECONNECT_GRACE=3)   # room for the steps before the timer fires
    assert out['hand_unsettled'] is False and out['seated_chips_after_drop'] == 1000, out   # the case: between hands
    assert out['stranger_join_in_grace'] == 409, out
    assert out['stranger_socket_in_grace'] == ['error', 'name_in_use'], out
    assert out['owner_back_in_grace'][0] == 'ok', out                                    # control: her own browser
    assert out['stranger_socket_regrace'] == ['error', 'name_in_use'], out
    assert out['live_use_pending_only'] is True and out['live_use_neither'] is False, out
    assert out['seated_after_grace'] is False and out['stranger_join_after_grace'] == 200, out   # control: free again
