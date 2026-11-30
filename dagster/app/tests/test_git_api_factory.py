import threading
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from app.definitions.sensors.git.base import GitAPIFactory
from fednode.clients.git.gitea import GiteaClient
from fednode.clients.git.github import GitHubClient
from fednode.clients.nexus.models import GitToken, ResultsRepository, TriggerRepository
from app.tests.conftest import SAMPLE_PROVIDER, SAMPLE_TRIGGER_REPOSITORY

EXPIRES_AT = "2099-01-01T01:00:00Z"


def repo(provider_type, api_uri, **changes):
    provider = {**SAMPLE_PROVIDER, "type": provider_type, "api_uri": api_uri}
    return TriggerRepository(**{**SAMPLE_TRIGGER_REPOSITORY, "provider": provider, **changes})


def response(status_code=200):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    return resp


@pytest.fixture
def backend_api():
    api = MagicMock()
    api.get_repository_token.return_value = GitToken(token="tok", expires_at=EXPIRES_AT)
    return api


@pytest.fixture
def factory(backend_api):
    return GitAPIFactory(backend_api)


def test_github_repository_gets_a_github_api(factory):
    api = factory.for_repository(repo("github", "https://api.github.com"))

    assert isinstance(api, GitHubClient)
    assert api.base_url == "https://api.github.com"
    assert api.access_token == "tok"


def test_http_settings_are_used_by_git_client(factory, monkeypatch):
    monkeypatch.setenv("HTTP_CONNECT_TIMEOUT", "2")
    monkeypatch.setenv("HTTP_READ_TIMEOUT", "15")

    api = factory.for_repository(repo("github", "https://api.github.com"))

    assert api.timeout == (2, 15)


def test_gitea_repository_gets_a_gitea_api_on_its_api_uri(factory):
    api = factory.for_repository(repo("gitea", "http://gitea.fn.svc:3000/api/v1/"))

    assert isinstance(api, GiteaClient)
    assert api.base_url == "http://gitea.fn.svc:3000/api/v1"
    assert api.access_token == "tok"


def test_the_token_is_asked_for_when_the_client_first_needs_it_not_when_it_is_built(factory, backend_api):
    api = factory.for_repository(repo("github", "https://api.github.com"))

    backend_api.get_repository_token.assert_not_called()

    api.access_token

    backend_api.get_repository_token.assert_called_once()


def test_the_token_of_a_trigger_repository_comes_from_the_backend(factory, backend_api):
    factory.for_repository(repo("github", "https://api.github.com")).access_token

    backend_api.get_repository_token.assert_called_once_with("trigger", 1, None)


def test_the_token_of_a_results_repository_comes_from_the_backend(factory, backend_api):
    results = ResultsRepository(**{**SAMPLE_TRIGGER_REPOSITORY, "id": 2})

    factory.for_repository(results).access_token

    backend_api.get_repository_token.assert_called_once_with("results", 2, None)


def test_the_project_the_work_is_for_is_passed_on(factory, backend_api):
    factory.for_repository(repo("github", "https://api.github.com"), 4).access_token

    backend_api.get_repository_token.assert_called_once_with("trigger", 1, 4)


def test_the_expiry_of_the_token_is_the_backends(factory):
    api = factory.for_repository(repo("github", "https://api.github.com"))

    api.access_token

    assert api.expires_at == datetime(2099, 1, 1, 1, 0, tzinfo=timezone.utc)


def test_a_repository_keeps_one_session_and_so_one_token(factory, backend_api):
    first = factory.for_repository(repo("github", "https://api.github.com"))
    second = factory.for_repository(repo("github", "https://api.github.com"))

    assert first is second
    assert first.access_token == second.access_token == "tok"
    backend_api.get_repository_token.assert_called_once()


@pytest.mark.parametrize("other", [
    pytest.param({"project_id": 5}, id="project"),
    pytest.param({"repository": repo("github", "https://api.github.com", id=2)}, id="repository"),
    pytest.param({"repository": repo("gitea", "https://api.github.com")}, id="provider-type"),
    pytest.param({"repository": repo("github", "https://github.example.com/api/v3")}, id="api-uri"),
    pytest.param(
        {"repository": ResultsRepository(**{**SAMPLE_TRIGGER_REPOSITORY, "id": 1})}, id="kind",
    ),
])
def test_another_project_repository_provider_or_kind_gets_a_session_of_its_own(factory, backend_api, other):
    first = factory.for_repository(repo("github", "https://api.github.com"), 4)

    second = factory.for_repository(other.get("repository", repo("github", "https://api.github.com")), other.get("project_id", 4))

    assert second is not first
    first.access_token
    second.access_token
    assert backend_api.get_repository_token.call_count == 2


def test_the_whole_repository_and_one_of_its_projects_are_not_the_same_session(factory):
    whole = factory.for_repository(repo("github", "https://api.github.com"))
    project = factory.for_repository(repo("github", "https://api.github.com"), 4)

    assert whole is not project


def test_a_refused_token_is_minted_again_by_asking_the_backend_again(backend_api, factory):
    backend_api.get_repository_token.side_effect = [
        GitToken(token="old", expires_at=EXPIRES_AT), GitToken(token="new", expires_at=EXPIRES_AT),
    ]
    api = factory.for_repository(repo("github", "https://api.github.com"))

    with patch("requests.Session.request", side_effect=[response(401), response(200)]) as request:
        api.get("repos/org/repo")

    assert [call.kwargs["headers"]["Authorization"] for call in request.call_args_list] == ["Bearer old", "Bearer new"]
    assert backend_api.get_repository_token.call_count == 2


def test_threads_asking_for_the_same_repository_get_one_session(factory):
    clients = []
    threads = [
        threading.Thread(target=lambda: clients.append(factory.for_repository(repo("github", "https://api.github.com"))))
        for _ in range(8)
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len({id(client) for client in clients}) == 1


def test_an_unknown_provider_is_rejected(factory):
    with pytest.raises(ValueError, match="Unsupported git provider 'gitlab'"):
        factory.for_repository(repo("gitlab", "https://gitlab.com/api/v4"))


def test_a_refusal_by_the_backend_is_raised_when_the_token_is_needed(factory, backend_api):
    backend_api.get_repository_token.side_effect = PermissionError("revoked")
    api = factory.for_repository(repo("github", "https://api.github.com"))

    with pytest.raises(PermissionError, match="revoked"):
        api.access_token


def test_a_refusal_by_the_backend_is_asked_again_by_the_next_request(factory, backend_api):
    backend_api.get_repository_token.side_effect = [
        PermissionError("revoked"), GitToken(token="tok", expires_at=EXPIRES_AT),
    ]
    api = factory.for_repository(repo("github", "https://api.github.com"))

    with pytest.raises(PermissionError):
        api.access_token

    assert api.access_token == "tok"
