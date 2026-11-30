import threading
from abc import abstractmethod
from datetime import datetime
from typing import Any, Union

from dagster import OpExecutionContext as OpExecCtx, RunStatusSensorContext

from fednode.clients.git.factory import build_client
from fednode.clients.git.provider import GitProvider, parse_time
from fednode.clients.nexus.client import BackendAPI
from app.definitions.sensors.base import BaseSensor
from app.settings import settings
from fednode.clients.nexus.models import ResultsRepository, TriggerRepository


class GitAPIFactory:
    """
    The api client of a repository, from its provider's type and API URI, authenticating with a short-lived token the
    backend mints for it, so every repository authenticates as itself. One session per repository (and project) is
    kept for the life of the process: it asks the backend for its token when it first needs one, and again when the
    provider refuses the one it holds.
    """

    def __init__(self, backend_api: BackendAPI):
        self.backend_api = backend_api
        self._clients: dict[tuple, GitProvider] = {}
        self._lock = threading.Lock()

    def for_repository(self, repo: TriggerRepository | ResultsRepository, project_id: int | None = None) -> GitProvider:
        """The client for a repository. project_id names the project the work is for, None for the repository as a whole."""
        kind = "trigger" if isinstance(repo, TriggerRepository) else "results"
        repository_id = repo.id
        provider = repo.provider
        # The provider is in the key, so a repository moved to another provider or API gets a session of its own
        key = (kind, repository_id, project_id, provider.type, provider.api_uri)
        with self._lock:
            if key not in self._clients:
                def mint() -> tuple[str, datetime]:
                    minted = self.backend_api.get_repository_token(kind, repository_id, project_id)
                    return minted.token, parse_time(minted.expires_at)

                timeout = (settings.http.connect_timeout, settings.http.read_timeout)
                self._clients[key] = build_client(provider.type, provider.api_uri, mint, timeout=timeout)
            return self._clients[key]


class GitSensor(BaseSensor):
    """Base class for the sensors that work against a git provider."""

    def __init__(
        self,
        context: Union[OpExecCtx, RunStatusSensorContext],
        backend_api: BackendAPI,
        git_apis: GitAPIFactory,
    ):
        super().__init__(context)
        self.backend_api = backend_api
        self.git_apis = git_apis

    @abstractmethod
    def __call__(self, *args: Any, **kwds: Any) -> Any:
        """GitSensor is abstract: the concrete git sensors implement this."""
