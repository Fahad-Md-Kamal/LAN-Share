import http.client
import json
import socket
import ssl

import pytest

from lan_file_share.core import ConfigError, ShareConfig, ShareServer
from lan_file_share.core.chat import ChatError, ChatService
from lan_file_share.core.chat.service import RATE_LIMIT

PASSWORD = "correct horse"


# ---- rules ----
@pytest.fixture
def service(tmp_path):
    service = ChatService(tmp_path / "data", clock=lambda: 0.0)
    yield service
    service.close()


def everyone(service, token):
    return next(c["id"] for c in service.state(token)["chats"] if c["kind"] == "everyone")


def test_names_are_unique_and_the_code_signs_in_again(service):
    user_id, _, token = service.join("Asha")
    with pytest.raises(ChatError) as err:
        service.join("  aSHA ")
    assert err.value.status == 409
    with pytest.raises(ChatError) as err:
        service.join("asha", "WRONG")
    assert err.value.status == 403
    code = service.state(token)["me"]["code"]
    again, name, other_token = service.join("asha", code.lower())
    assert (again, name) == (user_id, "Asha") and other_token != token


def test_group_and_direct_chats_are_private(service):
    a, _, _ = service.join("A")
    b, _, _ = service.join("B")
    c, _, c_token = service.join("C")
    group = service.create_group(a, "Team", [b])
    direct = service.open_direct(a, b)
    assert service.open_direct(b, a) == direct  # one chat per pair
    for chat in (group, direct):
        service.send_text(a, chat, "secret")
        for action in (
            lambda: service.history(c, chat),
            lambda: service.send_text(c, chat, "hi"),
            lambda: service.mark_read(c, chat, 1),
        ):
            with pytest.raises(ChatError) as err:
                action()
            assert err.value.status == 404
    with pytest.raises(ChatError):
        service.add_to_group(c, group, [c])
    assert [chat["kind"] for chat in service.state(c_token)["chats"]] == ["everyone"]

    service.add_to_group(b, group, [c])
    assert service.history(c, group)[0]["text"] == "secret"
    service.leave_group(c, group)
    with pytest.raises(ChatError):
        service.history(c, group)


def test_unread_counts(service):
    a, _, a_token = service.join("A")
    chat = everyone(service, a_token)
    service.send_text(a, chat, "before B joined")
    b, _, b_token = service.join("B")
    message = service.send_text(a, chat, "hello")
    assert service.state(a_token)["chats"][0]["unread"] == 0
    assert service.state(b_token)["chats"][0]["unread"] == 1
    service.mark_read(b, chat, message["id"])
    assert service.state(b_token)["chats"][0]["unread"] == 0


def test_live_updates_reach_members_only(service):
    a, _, _ = service.join("A")
    b, _, _ = service.join("B")
    c, _, _ = service.join("C")
    direct = service.open_direct(a, b)
    to_b, to_c = service.connect(b), service.connect(c)
    service.send_text(a, direct, "psst")

    def received(connection):
        events = []
        while (event := connection.get(0.01)) is not None:
            events.append(event["type"])
        return events

    assert "message" in received(to_b)
    assert "message" not in received(to_c)


def test_history_survives_a_restart(tmp_path):
    first = ChatService(tmp_path)
    user, _, token = first.join("A")
    first.send_text(user, everyone(first, token), "still here")
    first.close()
    second = ChatService(tmp_path)
    assert second.state(token)["chats"][0]["last"]["text"] == "still here"
    second.close()


def test_rate_limit(service):
    for _ in range(RATE_LIMIT):
        service.throttle(1)
    with pytest.raises(ChatError) as err:
        service.throttle(1)
    assert err.value.status == 429
    service.throttle(2)  # others are unaffected


def test_messenger_config_rules(tmp_path):
    assert ShareConfig(chat_dir=tmp_path).password is None  # allowed: an open messenger
    with pytest.raises(ConfigError):
        ShareConfig(chat_dir=tmp_path, password="7391")  # too short for a reusable password
    with pytest.raises(ConfigError):
        ShareConfig()  # nothing to share
    with pytest.raises(ConfigError):
        ShareConfig(root="/")


# ---- over HTTPS ----
class Browser:
    def __init__(self, port):
        self.port, self.cookies = port, {}

    def request(self, method, path, body=None, headers=None):
        context = ssl._create_unverified_context()
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=context, timeout=10)
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), **(headers or {})}
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        response.data = response.read()
        for value in response.headers.get_all("Set-Cookie", []):
            name, _, rest = value.partition("=")
            self.cookies[name] = rest.partition(";")[0]
        connection.close()
        return response

    def post(self, path, data, headers=None):
        return self.request("POST", path, json.dumps(data), headers or {"X-LAN-Share": "1"})

    def login(self, name, password=PASSWORD):
        form = "password=" + password.replace(" ", "+")
        assert self.request("POST", "/__login", form).status == 303
        assert self.post("/api/join", {"name": name}).status == 200
        return self

    def state(self):
        return json.loads(self.request("GET", "/api/state").data)

    def send_file(self, chat, name, data):
        body = (
            f'--B\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'.encode()
            + data
            + b"\r\n--B--\r\n"
        )
        headers = {"X-LAN-Share": "1", "Content-Type": "multipart/form-data; boundary=B"}
        return self.request("POST", f"/api/chats/{chat}/files", body, headers)


@pytest.fixture
def host(tmp_path):
    servers = []

    def factory(**overrides):
        server = ShareServer()
        settings = {"password": PASSWORD, "require_invite": False, "chat_dir": tmp_path / "data", **overrides}
        server.start(ShareConfig(port=0, host="127.0.0.1", **settings))
        servers.append(server)
        return server

    yield factory
    for server in servers:
        server.stop()


def test_nothing_is_reachable_without_the_password(host):
    browser = Browser(host().port)
    assert b'type="password"' in browser.request("GET", "/").data
    assert browser.request("GET", "/api/state").status == 401
    assert browser.post("/api/join", {"name": "Eve"}).status == 401


def test_messages_between_two_people(host):
    server = host()
    a, b = Browser(server.port).login("A"), Browser(server.port).login("B")
    b_id = b.state()["me"]["id"]
    chat = json.loads(a.post("/api/direct", {"user": b_id}).data)["chat"]
    assert a.post(f"/api/chats/{chat}/messages", {"text": "hi <b>B</b>"}).status == 200
    history = json.loads(b.request("GET", f"/api/chats/{chat}/messages").data)["messages"]
    assert [m["text"] for m in history] == ["hi <b>B</b>"]


def test_requests_from_other_websites_are_refused(host):
    a = Browser(host().port).login("A")
    response = a.post("/api/groups", {"name": "x", "members": []}, headers={"Content-Type": "text/plain"})
    assert response.status == 403


def test_files_go_to_members_only_and_never_run(host, tmp_path):
    server = host()
    a, b, c = (Browser(server.port).login(name) for name in "ABC")
    chat = json.loads(a.post("/api/direct", {"user": b.state()["me"]["id"]}).data)["chat"]
    assert a.send_file(chat, "page.html", b"<script>1</script>").status == 200
    message = json.loads(b.request("GET", f"/api/chats/{chat}/messages").data)["messages"][0]
    assert message["file"] == {"name": "page.html", "size": 18}

    response = b.request("GET", f"/api/files/{message['id']}")
    assert response.data == b"<script>1</script>"
    assert response.headers["Content-Type"] == "application/octet-stream"
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert c.request("GET", f"/api/files/{message['id']}").status == 404
    assert c.send_file(chat, "x.txt", b"x").status == 404
    stored = list((tmp_path / "data" / "files").iterdir())
    assert len(stored) == 1 and stored[0].suffix == ""


def test_no_folder_is_exposed_by_default(host):
    a = Browser(host().port).login("A")
    assert a.state()["folder"] is False
    for path in ("/files/", "/etc/passwd", "/files/../etc/passwd"):
        assert a.request("GET", path).status == 404


def test_shared_folder_lives_under_files_and_hides_the_chat_data(host, tmp_path):
    (tmp_path / "hello.txt").write_text("hi")
    (tmp_path / "page.html").write_text("<script>1</script>")
    a = Browser(host(root=tmp_path).port).login("A")
    listing = a.request("GET", "/files/").data
    assert b"hello.txt" in listing and b"data" not in listing.split(b"</style>")[1]
    assert a.request("GET", "/files/hello.txt").data == b"hi"
    assert a.request("GET", "/files/page.html").headers["Content-Security-Policy"] == "sandbox"
    assert a.request("GET", "/files/data/chat.db").status == 404
    assert a.request("GET", "/files").headers["Location"].endswith("/files/")


def test_changing_the_password_logs_everyone_out_but_keeps_their_name(host):
    server = host()
    a = Browser(server.port).login("A")
    server.set_password("another password")
    assert a.request("GET", "/api/state").status == 401
    assert a.request("POST", "/__login", "password=another+password").status == 303
    assert a.state()["me"]["name"] == "A"


def test_without_a_password_anyone_can_join_until_one_is_set(host):
    server = host(password=None)
    a = Browser(server.port)
    assert b'type="password"' not in a.request("GET", "/").data
    assert a.post("/api/join", {"name": "A"}).status == 200
    assert a.state()["me"]["name"] == "A"
    server.set_password(PASSWORD)
    assert a.request("GET", "/api/state").status == 401
    server.set_password(None)
    assert a.state()["me"]["name"] == "A"


def test_plain_http_is_sent_to_https(host):
    server = host()
    with socket.create_connection(("127.0.0.1", server.port), timeout=10) as s:
        s.sendall(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n\r\n".encode())
        answer = s.recv(4096).decode()
    assert answer.startswith("HTTP/1.0 307")
    assert f"Location: https://127.0.0.1:{server.port}/\r\n" in answer


def test_certificate_is_kept_between_runs(host, tmp_path):
    server = host()
    fingerprint = server.fingerprint
    assert (tmp_path / "data" / "tls" / "host.pem").stat().st_mode & 0o077 == 0
    server.stop()
    server.start(ShareConfig(port=0, host="127.0.0.1", password=PASSWORD, chat_dir=tmp_path / "data"))
    assert server.fingerprint == fingerprint
