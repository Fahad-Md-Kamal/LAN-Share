import http.client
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
from lan_file_share.core import handler
from lan_file_share.core.network import is_local_client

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


@pytest.fixture
def outside(tmp_path_factory):
    folder = tmp_path_factory.mktemp("outside")
    (folder / "secret.txt").write_text("private")
    return folder


def test_download_through_a_link_out_of_the_folder_is_blocked(make_server, tmp_path, outside):
    (tmp_path / "folder").symlink_to(outside)
    (tmp_path / "file.txt").symlink_to(outside / "secret.txt")
    server, _ = make_server()
    for method in ("GET", "HEAD"):
        for path in ("/folder", "/folder/", "/folder/secret.txt", "/file.txt"):
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(urllib.request.Request(url(server, path), method=method))
            assert err.value.code == 404, (method, path)


def test_index_page_that_links_out_of_the_folder_is_not_served(make_server, tmp_path, outside):
    (tmp_path / "index.html").symlink_to(outside / "secret.txt")
    server, _ = make_server()
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url(server))
    assert err.value.code == 404


def test_listing_hides_links_out_of_the_folder(make_server, tmp_path, outside):
    (tmp_path / "escape").symlink_to(outside)
    (tmp_path / "real.txt").write_text("ok")
    (tmp_path / "inside.txt").symlink_to(tmp_path / "real.txt")
    server, _ = make_server()
    page = urllib.request.urlopen(url(server)).read()
    assert b"escape" not in page
    assert b"inside.txt" in page
    assert urllib.request.urlopen(url(server, "/inside.txt")).read() == b"ok"


def test_invented_forwarded_address_does_not_avoid_the_lockout(make_server):
    """ngrok appends the real address; everything before it was written by the visitor."""
    server, _ = make_server(password="7391", require_invite=False)

    def wrong_guess(*forwarded: str) -> int:
        connection = http.client.HTTPConnection("127.0.0.1", server.port)
        body = b"password=0000"
        connection.putrequest("POST", "/__login")
        connection.putheader("Content-Length", str(len(body)))
        for value in forwarded:
            connection.putheader("X-Forwarded-For", value)
        connection.endheaders(body)
        status = connection.getresponse().status
        connection.close()
        return status

    codes = [wrong_guess(f"9.9.9.{n}, 203.0.113.7") for n in range(5)]
    assert codes == [401] * 5
    assert wrong_guess("9.9.9.99, 203.0.113.7") == 429
    assert wrong_guess("9.9.9.100", "203.0.113.7") == 429  # the same list, sent as two headers
    assert wrong_guess("203.0.113.8") == 401  # another visitor is not locked out


def test_hidden_files_are_neither_listed_nor_served(make_server, tmp_path):
    (tmp_path / ".env").write_text("SECRET")
    server, _ = make_server()
    assert b".env" not in urllib.request.urlopen(url(server)).read()
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url(server, "/.env"))
    assert err.value.code == 404


def test_uploads_can_not_create_hidden_files(make_server, tmp_path):
    server, _ = make_server(allow_upload=True)
    upload(server, ".bashrc", b"x")
    assert not (tmp_path / ".bashrc").exists()
    assert (tmp_path / "bashrc").read_bytes() == b"x"


def test_a_link_to_itself_does_not_break_the_listing(make_server, tmp_path):
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    (tmp_path / "ok.txt").write_text("x")
    server, _ = make_server()
    page = urllib.request.urlopen(url(server)).read()
    assert b"ok.txt" in page and b"loop" not in page


def test_null_byte_in_the_address_is_a_plain_404(make_server):
    server, _ = make_server()
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url(server, "/%00"))
    assert err.value.code == 404


def test_uploads_stop_before_the_disk_is_full(make_server, tmp_path, monkeypatch):
    monkeypatch.setattr(handler, "_DISK_RESERVE", 2**62)
    server, _ = make_server(allow_upload=True)
    with pytest.raises(urllib.error.HTTPError) as err:
        upload(server, "a.txt", b"x")
    assert err.value.code == 507
    assert list(tmp_path.iterdir()) == []


def test_only_private_addresses_are_local():
    for address in ("127.0.0.1", "192.168.1.5", "10.0.0.9", "172.16.3.3", "169.254.1.1"):
        assert is_local_client(address), address
    for address in ("8.8.8.8", "1.1.1.1", "nonsense"):
        assert not is_local_client(address), address
