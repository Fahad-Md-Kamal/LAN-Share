import http.cookiejar
import json
import urllib.error
import urllib.request

import pytest

from lan_file_share.core import ShareConfig, ShareServer, TunnelError, TunnelStatus
from lan_file_share.core.network import with_token
from lan_file_share.core.tunnel import _started_tunnel_url


class FakeTunnel:
    def __init__(self, url="https://fake.ngrok-free.app", error=None):
        self.url, self.error = url, error
        self.started_on: int | None = None
        self.stopped = False

    def start(self, port):
        if self.error:
            raise TunnelError(self.error)
        self.started_on = port
        return self.url

    def stop(self):
        self.stopped = True


@pytest.fixture
def served(tmp_path):
    (tmp_path / "hello.txt").write_text("hi")
    servers: list[ShareServer] = []

    def factory(tunnel=None):
        server = ShareServer(tunnel=tunnel)
        events = []
        server.bus.subscribe(events.append)
        server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1"))
        servers.append(server)
        return server, events

    yield factory
    for server in servers:
        server.stop()


def base(server):
    return f"http://127.0.0.1:{server.port}"


def kinds(events):
    return [e.kind for e in events if isinstance(e, TunnelStatus)]


def test_open_by_default_with_no_token(served):
    server, _ = served(FakeTunnel())
    assert server.access_token is None
    assert urllib.request.urlopen(base(server) + "/hello.txt").read() == b"hi"


def test_tunnel_requires_a_token_and_exposes_the_url(served):
    tunnel = FakeTunnel()
    server, events = served(tunnel)
    server.start_tunnel()
    assert tunnel.started_on == server.port
    assert server.public_url == tunnel.url
    assert server.access_token
    assert kinds(events) == ["starting", "started"]


def test_requests_without_the_token_are_refused(served):
    server, _ = served(FakeTunnel())
    server.start_tunnel()
    for path in ("/", "/hello.txt", "/?token=wrong"):
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base(server) + path)
        assert err.value.code == 401


def test_token_link_sets_cookie_then_works_without_it(served):
    server, _ = served(FakeTunnel())
    server.start_tunnel()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    first = opener.open(f"{base(server)}/hello.txt?token={server.access_token}")
    assert first.read() == b"hi"
    assert "token" not in first.geturl()  # code is stripped from the address bar
    assert opener.open(base(server) + "/hello.txt").read() == b"hi"  # cookie carries it


def test_stopping_the_tunnel_reopens_local_access_and_drops_the_token(served):
    tunnel = FakeTunnel()
    server, events = served(tunnel)
    server.start_tunnel()
    server.stop_tunnel()
    assert tunnel.stopped and server.public_url is None and server.access_token is None
    assert urllib.request.urlopen(base(server) + "/hello.txt").read() == b"hi"
    assert kinds(events) == ["starting", "started", "stopped"]


def test_tunnel_failure_leaves_local_sharing_open(served):
    server, events = served(FakeTunnel(error="ngrok exploded"))
    server.start_tunnel()
    assert server.public_url is None and server.access_token is None
    assert kinds(events) == ["starting", "failed"]
    assert urllib.request.urlopen(base(server) + "/hello.txt").read() == b"hi"


def test_missing_ngrok_is_reported(served):
    server, events = served(tunnel=None)
    server.start_tunnel()
    assert kinds(events) == ["failed"]


def test_new_token_every_time_internet_access_is_enabled(served):
    server, _ = served(FakeTunnel())
    server.start_tunnel()
    first = server.access_token
    server.stop_tunnel()
    server.start_tunnel()
    assert server.access_token != first


def test_server_stop_shuts_the_tunnel_down(served):
    tunnel = FakeTunnel()
    server, _ = served(tunnel)
    server.start_tunnel()
    server.stop()
    assert tunnel.stopped


def test_with_token():
    assert with_token("http://1.2.3.4:8000/", None) == "http://1.2.3.4:8000/"
    assert with_token("http://1.2.3.4:8000/", "abc") == "http://1.2.3.4:8000/?token=abc"
    assert with_token("https://x.ngrok-free.app", "abc") == "https://x.ngrok-free.app/?token=abc"


def test_parses_ngrok_started_tunnel_log_line():
    line = json.dumps({"msg": "started tunnel", "url": "https://abc.ngrok-free.app", "lvl": "info"})
    assert _started_tunnel_url(line) == "https://abc.ngrok-free.app"
    assert _started_tunnel_url(json.dumps({"msg": "other", "url": "https://x"})) is None
    assert _started_tunnel_url("not json") is None
