import subprocess

import pytest

from lan_file_share.core import FirewallError, FirewallStatus, ShareConfig, ShareServer, UfwFirewall


class FakeRunner:
    """Stands in for subprocess.run and records the ufw commands issued."""

    def __init__(self, stdout="Rule added\n", returncode=0, stderr=""):
        self.calls: list[list[str]] = []
        self._result = subprocess.CompletedProcess([], returncode, stdout, stderr)

    def __call__(self, cmd, **kwargs):
        self.calls.append(cmd)
        return self._result


@pytest.fixture(autouse=True)
def ufw_enabled(monkeypatch):
    monkeypatch.setattr(UfwFirewall, "is_enabled", lambda self: True)
    monkeypatch.setattr("os.geteuid", lambda: 1000)


def test_open_port_elevates_and_adds_rule():
    runner = FakeRunner()
    outcome = UfwFirewall(elevate="pkexec", run=runner).open_port(8000)
    assert outcome == "added"
    assert runner.calls[0][:3] == ["pkexec", "ufw", "allow"]
    assert "8000" in runner.calls[0]


def test_existing_rule_is_reported_so_it_will_not_be_removed():
    runner = FakeRunner(stdout="Skipping adding existing rule\n")
    assert UfwFirewall(run=runner).open_port(8000) == "existing"


def test_inactive_firewall_is_not_touched(monkeypatch):
    monkeypatch.setattr(UfwFirewall, "is_enabled", lambda self: False)
    runner = FakeRunner()
    assert UfwFirewall(run=runner).open_port(8000) == "inactive"
    assert runner.calls == []


def test_close_port_deletes_without_prompting():
    runner = FakeRunner()
    UfwFirewall(elevate="sudo", run=runner).close_port(8000)
    assert runner.calls[0][:4] == ["sudo", "ufw", "--force", "delete"]


def test_failure_raises_firewall_error():
    runner = FakeRunner(returncode=1, stderr="ERROR: permission denied")
    with pytest.raises(FirewallError, match="permission denied"):
        UfwFirewall(run=runner).open_port(8000)


class RecordingFirewall:
    def __init__(self, outcome="added", fail_close=False):
        self.outcome, self.fail_close = outcome, fail_close
        self.opened: list[int] = []
        self.closed: list[int] = []

    def open_port(self, port):
        self.opened.append(port)
        return self.outcome

    def close_port(self, port):
        if self.fail_close:
            raise FirewallError("boom")
        self.closed.append(port)


def run_session(tmp_path, firewall, open_firewall=True):
    server = ShareServer(firewall=firewall)
    events = []
    server.bus.subscribe(events.append)
    server.start(ShareConfig(root=tmp_path, port=0, host="127.0.0.1", open_firewall=open_firewall))
    port = server.port
    server.stop()
    return port, [e for e in events if isinstance(e, FirewallStatus)]


def test_server_opens_then_closes_the_port_it_opened(tmp_path):
    firewall = RecordingFirewall()
    port, statuses = run_session(tmp_path, firewall)
    assert firewall.opened == [port] and firewall.closed == [port]
    assert [s.kind for s in statuses] == ["opened", "closed"]


def test_server_leaves_preexisting_rule_alone(tmp_path):
    firewall = RecordingFirewall(outcome="existing")
    _, statuses = run_session(tmp_path, firewall)
    assert firewall.closed == []
    assert [s.kind for s in statuses] == ["skipped"]


def test_firewall_is_untouched_unless_requested(tmp_path):
    firewall = RecordingFirewall()
    _, statuses = run_session(tmp_path, firewall, open_firewall=False)
    assert firewall.opened == [] and statuses == []


def test_close_failure_is_reported_not_raised(tmp_path):
    firewall = RecordingFirewall(fail_close=True)
    _, statuses = run_session(tmp_path, firewall)
    assert [s.kind for s in statuses] == ["opened", "failed"]
