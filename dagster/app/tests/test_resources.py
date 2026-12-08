import dagster as dg
import pytest

from fednode.clients.dagster.client import DagsterClient
from fednode.clients.nexus.client import BackendAPI
from fednode.http import BackendSession
from app.settings.groups import NexusSettings
from app.definitions.resources import (
    RESOURCES,
    backend_api,
    backend_config,
    dagster_api,
    git_apis,
    shared_git_apis,
)
from app.definitions.sensors.git.base import GitAPIFactory


@pytest.fixture(autouse=True)
def fresh_shared_git_apis():
    """The one factory of the process is built from the settings of the test that first asks for it."""
    shared_git_apis.cache_clear()
    yield
    shared_git_apis.cache_clear()


@pytest.fixture
def backend_env(monkeypatch):
    monkeypatch.setenv("SERVICES_NEXUS_URI", "http://nexus-api.fn.svc:5000")
    monkeypatch.setenv("SERVICES_NEXUS_USER", "dagster")
    monkeypatch.setenv("SERVICES_NEXUS_PASSWORD_FILE", "/etc/secrets/dagster/DAGSTER_KC_PASSWORD")
    monkeypatch.setenv("SERVICES_DAGSTER_URI", "http://fn-dagster-webserver.fn.svc:80")


class TestConfigResources:
    def test_backend_config(self, backend_env):
        config = backend_config()

        assert isinstance(config, NexusSettings)
        assert config.uri == "http://nexus-api.fn.svc:5000"


class TestApiResources:
    def test_backend_api_is_built_from_its_config(self, backend_env):
        context = dg.build_init_resource_context(
            resources={"backend_config": NexusSettings()}
        )

        api = backend_api(context)

        assert isinstance(api, BackendAPI)
        assert isinstance(api.session, BackendSession)
        assert api.session.base_url == "http://nexus-api.fn.svc:5000"
        assert api.session.username == "dagster"

    def test_backend_timeout_is_configured_for_requests_and_login(self, backend_env, monkeypatch):
        monkeypatch.setenv("HTTP_CONNECT_TIMEOUT", "2")
        monkeypatch.setenv("HTTP_READ_TIMEOUT", "15")
        context = dg.build_init_resource_context(resources={"backend_config": NexusSettings()})

        api = backend_api(context)

        assert api.session.timeout == (2, 15)
        assert api.session.adapter.timeout == (2, 15)

    def test_git_apis_are_built_on_a_backend_api_of_their_own(self, backend_env):
        factory = git_apis()

        assert isinstance(factory, GitAPIFactory)
        assert isinstance(factory.backend_api, BackendAPI)
        assert factory.backend_api.session.base_url == "http://nexus-api.fn.svc:5000"
        assert factory.backend_api.session.username == "dagster"

    def test_git_apis_are_one_factory_for_the_life_of_the_process(self, backend_env):
        assert git_apis() is git_apis() is shared_git_apis()

    def test_each_backend_api_resource_is_a_client_of_its_own(self, backend_env):
        context = dg.build_init_resource_context(resources={"backend_config": NexusSettings()})

        assert backend_api(context) is not backend_api(context)
        assert backend_api(context).session is not git_apis().backend_api.session


    def test_dagster_api_is_the_webserver_graphql_client(self, backend_env):
        api = dagster_api()

        assert isinstance(api, DagsterClient)
        assert api.base_url == "http://fn-dagster-webserver.fn.svc:80"

class TestRegistry:
    def test_every_resource_is_exported(self):
        assert set(RESOURCES) == {"backend_config", "backend_api", "git_apis", "dagster_api"}
