import urllib.error
import urllib.request

import pytest

from lan_file_share.core import (
    ConfigError,
    FileReceived,
    ServerStartError,
    SessionStats,
    ShareConfig,
    ShareServer,
)

BOUNDARY = "TESTBOUNDARY"


@pytest.fixture
def make_server(tmp_path):
    started: list[ShareServer] = []

    def factory(**overrides):
        server = ShareServer()
        events = []
        server.bus.subscribe(events.append)
        server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1", **overrides))
        started.append(server)
        return server, events

    yield factory
    for server in started:
        server.stop()


def url(server: ShareServer, path: str = "/") -> str:
    return f"http://127.0.0.1:{server.port}{path}"


def upload(server: ShareServer, filename: str, data: bytes, path: str = "/"):
    payload = (
        f"--{BOUNDARY}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n\r\n".encode()
        + data
        + f"\r\n--{BOUNDARY}--\r\n".encode()
    )
    request = urllib.request.Request(
        url(server, path),
        data=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"},
    )
    return urllib.request.urlopen(request)


def test_config_validation(tmp_path):
    with pytest.raises(ConfigError):
        ShareConfig(root=tmp_path / "missing")
    with pytest.raises(ConfigError):
        ShareConfig(root=tmp_path, port=70000)


def test_lists_and_downloads(make_server, tmp_path):
    (tmp_path / "hello.txt").write_text("hi there")
    server, _ = make_server()
    assert b"hello.txt" in urllib.request.urlopen(url(server)).read()
    assert urllib.request.urlopen(url(server, "/hello.txt")).read() == b"hi there"


def test_path_traversal_is_blocked(make_server):
    server, _ = make_server()
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url(server, "/..%2f..%2fetc/passwd"))
    assert err.value.code == 404


def test_upload_disabled_by_default(make_server, tmp_path):
    server, _ = make_server()
    with pytest.raises(urllib.error.HTTPError) as err:
        upload(server, "a.txt", b"x")
    assert err.value.code == 403
    assert not (tmp_path / "a.txt").exists()


def test_upload_saves_file_and_publishes_event(make_server, tmp_path):
    server, events = make_server(allow_upload=True)
    upload(server, "a.txt", b"payload")
    assert (tmp_path / "a.txt").read_bytes() == b"payload"
    received = [e for e in events if isinstance(e, FileReceived)]
    assert len(received) == 1 and received[0].size == len(b"payload")


def test_upload_never_overwrites_and_strips_paths(make_server, tmp_path):
    (tmp_path / "a.txt").write_text("original")
    server, _ = make_server(allow_upload=True)
    upload(server, "../../a.txt", b"new")
    assert (tmp_path / "a.txt").read_text() == "original"
    assert (tmp_path / "a (1).txt").read_bytes() == b"new"


def test_upload_size_limit(make_server, tmp_path):
    server, _ = make_server(allow_upload=True, max_upload_bytes=100)
    with pytest.raises(urllib.error.HTTPError) as err:
        upload(server, "big.bin", b"x" * 1000)
    assert err.value.code == 413
    assert not (tmp_path / "big.bin").exists()


def test_stats_aggregate_events(make_server, tmp_path):
    server, events = make_server(allow_upload=True)
    urllib.request.urlopen(url(server)).read()
    upload(server, "a.txt", b"abc")
    stats = SessionStats()
    for event in events:
        stats.record(event)
    assert stats.devices == 1
    assert stats.files_received == 1 and stats.bytes_received == 3
    assert stats.requests >= 2


def test_port_in_use_raises(make_server, tmp_path):
    server, _ = make_server()
    other = ShareServer()
    with pytest.raises(ServerStartError):
        other.start(ShareConfig(root=tmp_path, port=server.port, host="127.0.0.1"))
