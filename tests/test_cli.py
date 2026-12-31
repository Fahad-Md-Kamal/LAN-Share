import pytest

from lan_file_share.cli import main as cli


@pytest.fixture
def answers(monkeypatch):
    def set_answers(*values):
        remaining = iter(values)
        monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(remaining))

    return set_answers


def test_empty_answer_means_no_password(answers):
    answers("")
    assert cli._ask_password(8, required=False) is None


def test_asks_again_until_the_password_is_acceptable(answers):
    answers("short", "long enough", "typo", "long enough", "long enough")
    assert cli._ask_password(8, required=False) == "long enough"


def test_empty_is_refused_when_a_password_is_required(answers):
    answers("", "long enough", "long enough")
    assert cli._ask_password(8, required=True) == "long enough"


def test_never_opens_up_when_nobody_can_answer(monkeypatch):
    def no_terminal(prompt):
        raise EOFError

    monkeypatch.setattr(cli, "running_as_root", lambda: False)
    monkeypatch.setattr(cli.getpass, "getpass", no_terminal)
    assert cli.main([]) == 2
