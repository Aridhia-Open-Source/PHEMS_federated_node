"""Who fncli logs in to nexus-api as: the options, else FN_USERNAME and FN_PASSWORD, else `fncli login`'s, never asked."""

import click
from click.testing import CliRunner
import pytest
import yaml

from fednode.cli.cmds import common, login, user
from fednode.cli.context import Credentials, NodeSpec
from fednode.tests.cli.conftest import NODE

SAVED = NodeSpec(**{**NODE.model_dump(), "credentials": Credentials(username="saved", password="saved-pw")})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(common, "given_login", {})
    monkeypatch.delenv("FN_USERNAME", raising=False)
    monkeypatch.delenv("FN_PASSWORD", raising=False)


def test_the_options_win_over_the_env_and_the_saved_login(monkeypatch):
    common.given_login.update(username="given", password="given-pw")
    monkeypatch.setenv("FN_USERNAME", "dagster")
    monkeypatch.setenv("FN_PASSWORD", "pw")

    assert common.login(SAVED) == ("given", "given-pw")


def test_the_env_wins_over_the_saved_login_and_is_read_on_every_call(monkeypatch):
    monkeypatch.setenv("FN_USERNAME", "dagster")
    monkeypatch.setenv("FN_PASSWORD", "pw")
    assert common.login(SAVED) == ("dagster", "pw")

    monkeypatch.setenv("FN_USERNAME", "admin@example.org")
    monkeypatch.setenv("FN_PASSWORD", "admin-pw")
    assert common.login(SAVED) == ("admin@example.org", "admin-pw")


def test_the_saved_login_is_the_last_resort():
    assert common.login(SAVED) == ("saved", "saved-pw")


def test_no_login_is_an_error_naming_the_three_ways_and_never_a_prompt(monkeypatch):
    monkeypatch.setattr(click, "prompt", lambda *a, **k: pytest.fail("asked"))

    with pytest.raises(click.ClickException, match="--username and --password.*FN_USERNAME and FN_PASSWORD.*fncli login"):
        common.login(NODE)


def test_login_signs_in_once_then_saves_the_login_in_the_context(context_file, monkeypatch):
    signed_in = []
    monkeypatch.setattr(
        login.BackendSession, "login", lambda self: signed_in.append((self.username, self._password())) or ("t", None)
    )

    result = CliRunner().invoke(login.login_command, ["--username", "u", "--password", "p"])

    assert result.exit_code == 0, result.output
    assert signed_in == [("u", "p")]
    assert yaml.safe_load(context_file.read_text())["node"]["credentials"] == {"username": "u", "password": "p"}


def test_login_saves_nothing_when_the_sign_in_fails(context_file, monkeypatch):
    def refuse(self):
        raise click.ClickException("401")

    monkeypatch.setattr(login.BackendSession, "login", refuse)
    before = context_file.read_text()

    result = CliRunner().invoke(login.login_command, ["--username", "u", "--password", "p"])

    assert result.exit_code == 1
    assert context_file.read_text() == before


def test_user_add_posts_the_email_and_prints_the_username_and_the_temporary_password(context_file, monkeypatch):
    posts = []
    session = type("S", (), {"post": lambda self, path, json: posts.append((path, json)) or type(
        "R", (), {"json": lambda self: {"username": "a@b.org", "tempPassword": "tmp"}})()})()
    monkeypatch.setattr(user, "open_target", lambda context: type("A", (), {"session": session})())

    result = CliRunner().invoke(user.user_group, ["add", "a@b.org", "--role", "administrator"])

    assert result.exit_code == 0, result.output
    assert posts == [("/global/users", {"email": "a@b.org", "role": "Administrator"})]
    assert "Username: a@b.org" in result.output and "Temporary password: tmp" in result.output
