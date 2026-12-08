from unittest.mock import MagicMock, patch

import pytest
import requests

from app.definitions.backend import build_backend_api
from app.settings.groups import NexusSettings
from fednode.clients.nexus.client import BackendAPI
from fednode.http import BackendSession


def response(status_code=200, body=None):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = body or {}
    return resp


@pytest.fixture
def password_file(tmp_path, monkeypatch):
    path = tmp_path / "DAGSTER_KC_PASSWORD"
    path.write_text("old\n", encoding="utf-8")
    monkeypatch.setenv("SERVICES_NEXUS_URI", "http://nexus-api.fn.svc:5000/")
    monkeypatch.setenv("SERVICES_NEXUS_USER", "dagster")
    monkeypatch.setenv("SERVICES_NEXUS_PASSWORD_FILE", str(path))
    monkeypatch.setenv("SERVICES_DAGSTER_URI", "http://fn-dagster-webserver.fn.svc:80")
    return path


def test_the_backend_client_is_a_session_on_nexus_api_for_the_dagster_user(password_file):
    api = build_backend_api(NexusSettings())

    assert isinstance(api, BackendAPI)
    assert isinstance(api.session, BackendSession)
    assert api.session.base_url == "http://nexus-api.fn.svc:5000"
    assert api.session.username == "dagster"


def test_the_http_settings_are_the_timeout(password_file, monkeypatch):
    monkeypatch.setenv("HTTP_CONNECT_TIMEOUT", "2")
    monkeypatch.setenv("HTTP_READ_TIMEOUT", "15")

    session = build_backend_api(NexusSettings()).session

    assert session.timeout == session.adapter.timeout == (2, 15)


def test_the_default_timeout_is_connect_3_read_10(password_file):
    assert build_backend_api(NexusSettings()).session.timeout == (3, 10)


def test_nothing_is_read_or_sent_until_the_first_request(password_file):
    password_file.unlink()

    with patch("requests.Session.request") as request:
        build_backend_api(NexusSettings())

    request.assert_not_called()


def test_the_login_posts_the_password_from_the_file_without_its_newline(password_file):
    session = build_backend_api(NexusSettings()).session

    with patch("requests.Session.request", return_value=response(body={"token": "t1"})) as request:
        token, expires_at = session.login()

    assert request.call_args.args == ("POST", "http://nexus-api.fn.svc:5000/login")
    assert request.call_args.kwargs["data"] == {"username": "dagster", "password": "old"}
    assert (token, expires_at) == ("t1", None)


def test_each_login_reads_the_password_file_again(password_file):
    session = build_backend_api(NexusSettings()).session

    with patch("requests.Session.request", return_value=response(body={"token": "t1"})) as request:
        session.login()
        password_file.write_text("rotated\n", encoding="utf-8")
        session.login()

    assert [call.kwargs["data"]["password"] for call in request.call_args_list] == ["old", "rotated"]


def test_a_401_signs_in_with_the_password_rotated_since_the_last_login(password_file):
    session = build_backend_api(NexusSettings()).session

    def serve(method, url, **kwargs):
        if url.endswith("/login"):
            password = kwargs["data"]["password"]
            if password == "old":
                password_file.write_text("rotated\n", encoding="utf-8")
            return response(body={"token": f"token-for-{password}"})
        refused = kwargs["headers"]["Authorization"] == "Bearer token-for-old"
        return response(401 if refused else 200)

    with patch("requests.Session.request", side_effect=serve) as request:
        result = session.get("/projects")

    assert result.status_code == 200
    assert request.call_args.kwargs["headers"] == {"Authorization": "Bearer token-for-rotated"}


def test_a_missing_password_file_fails_at_login(password_file):
    session = build_backend_api(NexusSettings()).session
    password_file.unlink()

    with patch("requests.Session.request") as request:
        with pytest.raises(FileNotFoundError):
            session.login()

    request.assert_not_called()
