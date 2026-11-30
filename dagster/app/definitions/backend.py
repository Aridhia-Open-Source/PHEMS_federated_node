"""The nexus-api client of the Dagster code location: signed in as the dagster system user."""
from pathlib import Path

from fednode.clients.nexus.client import BackendAPI
from fednode.http import BackendSession

from app.settings import settings
from app.settings.groups import NexusSettings


def build_backend_api(config: NexusSettings) -> BackendAPI:
    """
    The password is read from the mounted Secret at every login: a credential rotation patches the Secret, and the next
    401 signs in with the new one.
    """
    timeout = (settings.http.connect_timeout, settings.http.read_timeout)
    password_file = Path(config.password_file)
    return BackendAPI(
        session=BackendSession(
            config.uri, config.user, lambda: password_file.read_text(encoding="utf-8").strip(), timeout=timeout
        )
    )
