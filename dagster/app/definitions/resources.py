from functools import cache

import dagster as dg

from fednode.clients.dagster.client import DagsterClient
from fednode.clients.nexus.client import BackendAPI
from app.settings import settings
from app.settings.groups import NexusSettings
from app.definitions.backend import build_backend_api
from app.definitions.sensors.git.base import GitAPIFactory


@dg.resource
def backend_config() -> NexusSettings:
    return settings.services.nexus


@dg.resource(required_resource_keys={"backend_config"})
def backend_api(context) -> BackendAPI:
    return build_backend_api(context.resources.backend_config)


@dg.resource
def dagster_api() -> DagsterClient:
    """The webserver's GraphQL API, for the settings_sync sensor to start and stop the sensors."""
    return DagsterClient(
        settings.services.dagster.uri, timeout=(settings.http.connect_timeout, settings.http.read_timeout)
    )


@cache
def shared_git_apis() -> GitAPIFactory:
    """One factory, so one session per repository, for the life of the process, with a backend client of its own."""
    return GitAPIFactory(build_backend_api(settings.services.nexus))


@dg.resource
def git_apis() -> GitAPIFactory:
    return shared_git_apis()


RESOURCES = {
    "backend_config": backend_config,
    "backend_api": backend_api,
    "git_apis": git_apis,
    "dagster_api": dagster_api,
}
