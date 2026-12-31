import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

import pytest

from lan_file_share.core import (
    ConfigError,
    DeviceConnected,
    LoginFailed,
    PasswordChanged,
    ShareConfig,
    ShareServer,
)
from lan_file_share.core.access import LOCKOUT_SECONDS, MAX_FAILURES, AccessGate


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# ---- gate ----
def test_gate_is_inactive_until_a_password_is_set():
    gate = AccessGate()
    assert not gate.active and gate.invite is None
    gate.set_password("secret")
    assert gate.active and gate.invite


def test_invite_is_single_use():
    gate = AccessGate()
    gate.set_password("secret")
    invite = gate.invite
    session, result = gate.login("1.1.1.1", invite, "secret")
    assert result == "ok" and gate.session_valid(session)
    assert gate.invite != invite and not gate.invite_valid(invite)
    assert gate.login("2.2.2.2", invite, "secret") == (None, "bad_invite")


def test_wrong_password_keeps_the_invite_alive():
    gate = AccessGate()
    gate.set_password("secret")
    assert gate.login("1.1.1.1", gate.invite, "nope") == (None, "bad_password")
    assert gate.invite_valid(gate.invite)
    assert gate.login("1.1.1.1", gate.invite, "secret")[1] == "ok"


def test_changing_the_password_logs_everyone_out_and_renews_the_invite():
    gate = AccessGate()
    gate.set_password("secret")
    invite = gate.invite
    session, _ = gate.login("1.1.1.1", invite, "secret")
    gate.set_password("different")
    assert not gate.session_valid(session)
    assert gate.invite != invite


def test_lockout_after_repeated_failures_then_expires():
    clock = Clock()
    gate = AccessGate(clock)
    gate.set_password("secret")
    for _ in range(MAX_FAILURES):
        gate.login("1.1.1.1", gate.invite, "bad")
    assert gate.lockout_remaining("1.1.1.1") > 0
    assert gate.login("1.1.1.1", gate.invite, "secret") == (None, "locked")  # even the right one
    assert gate.lockout_remaining("2.2.2.2") == 0
    clock.now += LOCKOUT_SECONDS + 1
    assert gate.login("1.1.1.1", gate.invite, "secret")[1] == "ok"


def test_every_further_lockout_doubles():
    clock = Clock()
    gate = AccessGate(clock)
    gate.set_password("secret")
    waits = []
    for _ in range(3):
        for _ in range(MAX_FAILURES):
            gate.login("1.1.1.1", gate.invite, "bad")
        waits.append(gate.lockout_remaining("1.1.1.1"))
        clock.now += waits[-1] + 1
    assert waits == [LOCKOUT_SECONDS, 2 * LOCKOUT_SECONDS, 4 * LOCKOUT_SECONDS]


def test_clear_drops_everything():
    gate = AccessGate()
    gate.set_password("secret")
    session, _ = gate.login("1.1.1.1", gate.invite, "secret")
    gate.clear()
    assert not gate.active and gate.invite is None and not gate.session_valid(session)


def test_short_password_is_rejected():
    with pytest.raises(ConfigError):
        ShareConfig(root=".", password="abc")


# ---- over HTTP ----
@pytest.fixture
def served(tmp_path):
    (tmp_path / "hello.txt").write_text("hi")
    server = ShareServer()
    events = []
    server.bus.subscribe(events.append)
    server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1", password="secret"))
    yield server, events
    server.stop()


def url(server, path="/", **query):
    q = f"?{urllib.parse.urlencode(query)}" if query else ""
    return f"http://127.0.0.1:{server.port}{path}{q}"


def browser():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def login(server, invite, password):
    data = urllib.parse.urlencode({"invite": invite, "password": password}).encode()
    return browser_login(server, data)


def browser_login(server, data, opener=None):
    opener = opener or browser()
    return opener, opener.open(urllib.request.Request(url(server, "/__login"), data=data))


def status_of(opener, target):
    try:
        return opener.open(target).status
    except urllib.error.HTTPError as e:
        return e.code


def test_bare_link_and_wrong_invite_are_refused(served):
    server, _ = served
    for target in (url(server), url(server, "/hello.txt"), url(server, invite="wrong")):
        assert status_of(browser(), target) == 401


def test_scanning_the_qr_shows_the_password_page_not_the_files(served):
    server, _ = served
    page = browser().open(url(server, invite=server.invite_token)).read().decode()
    assert 'type="password"' in page and "hello.txt" not in page


def test_login_unlocks_the_folder_and_burns_the_qr_code(served):
    server, events = served
    invite = server.invite_token
    opener, response = login(server, invite, "secret")
    assert b"hello.txt" in response.read()
    assert opener.open(url(server, "/hello.txt")).read() == b"hi"  # the cookie carries the session
    assert server.invite_token != invite
    assert any(isinstance(e, DeviceConnected) for e in events)
    assert status_of(browser(), url(server, invite=invite)) == 401  # old QR is dead


def test_wrong_password_is_refused_and_logged(served):
    server, events = served
    opener = browser()
    data = urllib.parse.urlencode({"invite": server.invite_token, "password": "nope"}).encode()
    with pytest.raises(urllib.error.HTTPError) as err:
        browser_login(server, data, opener)
    assert err.value.code == 401
    assert status_of(opener, url(server, "/hello.txt")) == 401
    assert any(isinstance(e, LoginFailed) for e in events)


def test_changing_the_password_logs_connected_phones_out(served):
    server, events = served
    opener, _ = login(server, server.invite_token, "secret")
    server.set_password("brand-new")
    assert status_of(opener, url(server, "/hello.txt")) == 401
    assert any(isinstance(e, PasswordChanged) for e in events)
    assert login(server, server.invite_token, "brand-new")[1].status == 200


def test_set_password_validates_length(served):
    server, _ = served
    with pytest.raises(ConfigError):
        server.set_password("x")


def test_no_password_means_open_as_before(tmp_path):
    (tmp_path / "hello.txt").write_text("hi")
    server = ShareServer()
    server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1"))
    try:
        assert server.invite_token is None
        assert urllib.request.urlopen(url(server, "/hello.txt")).read() == b"hi"
    finally:
        server.stop()


def test_password_only_mode_needs_no_invite():
    gate = AccessGate()
    gate.set_password("1234", require_invite=False)
    assert gate.active and gate.invite is None
    assert gate.login("1.1.1.1", None, "0000") == (None, "bad_password")
    session, result = gate.login("1.1.1.1", None, "1234")
    assert result == "ok" and gate.session_valid(session)
    assert gate.login("2.2.2.2", "", "1234")[1] == "ok"  # nothing is consumed
