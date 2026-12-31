import json
import urllib.error
import urllib.request

import pytest

from lan_file_share.core import ConfigError, ShareConfig, ShareServer, TunnelError, TunnelStatus
from lan_file_share.core.network import with_invite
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

    def factory(tunnel=None, password="secret"):
        server = ShareServer(tunnel=tunnel)
        events = []
        server.bus.subscribe(events.append)
        server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1", password=password))
        servers.append(server)
        return server, events

    yield factory
    for server in servers:
        server.stop()


def base(server):
    return f"http://127.0.0.1:{server.port}"


def kinds(events):
    return [e.kind for e in events if isinstance(e, TunnelStatus)]


def test_tunnel_exposes_the_url(served):
    tunnel = FakeTunnel()
    server, events = served(tunnel)
    server.start_tunnel()
    assert tunnel.started_on == server.port
    assert server.public_url == tunnel.url
    assert kinds(events) == ["starting", "started"]


def test_tunnel_refuses_to_start_without_a_password(served):
    tunnel = FakeTunnel()
    server, events = served(tunnel, password=None)
    server.start_tunnel()
    assert tunnel.started_on is None and server.public_url is None
    assert kinds(events) == ["failed"]


def test_password_can_not_be_removed_while_on_the_internet(served):
    server, _ = served(FakeTunnel())
    server.start_tunnel()
    with pytest.raises(ConfigError):
        server.set_password(None)
    assert server.password_protected


def test_stopping_the_tunnel_keeps_the_password_gate(served):
    tunnel = FakeTunnel()
    server, events = served(tunnel)
    server.start_tunnel()
    server.stop_tunnel()
    assert tunnel.stopped and server.public_url is None
    assert server.password_protected
    assert kinds(events) == ["starting", "started", "stopped"]
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(base(server) + "/hello.txt")
    assert err.value.code == 401


def test_tunnel_failure_is_reported(served):
    server, events = served(FakeTunnel(error="ngrok exploded"))
    server.start_tunnel()
    assert server.public_url is None
    assert kinds(events) == ["starting", "failed"]


def test_missing_ngrok_is_reported(served):
    server, events = served(tunnel=None)
    server.start_tunnel()
    assert kinds(events) == ["failed"]


def test_server_stop_shuts_the_tunnel_down(served):
    tunnel = FakeTunnel()
    server, _ = served(tunnel)
    server.start_tunnel()
    server.stop()
    assert tunnel.stopped


def test_with_invite():
    assert with_invite("http://1.2.3.4:8000/", None) == "http://1.2.3.4:8000/"
    assert with_invite("http://1.2.3.4:8000/", "abc") == "http://1.2.3.4:8000/?invite=abc"
    assert with_invite("https://x.ngrok-free.app", "abc") == "https://x.ngrok-free.app/?invite=abc"


def test_parses_ngrok_started_tunnel_log_line():
    line = json.dumps({"msg": "started tunnel", "url": "https://abc.ngrok-free.app", "lvl": "info"})
    assert _started_tunnel_url(line) == "https://abc.ngrok-free.app"
    assert _started_tunnel_url(json.dumps({"msg": "other", "url": "https://x"})) is None
    assert _started_tunnel_url("not json") is None
