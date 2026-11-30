"""The API's Dagster client, built once for the life of the process (ADR 0039)."""
from fednode.clients.dagster.client import DagsterClient

from app.settings import settings

DAGSTER = DagsterClient(
    settings.services.dagster.uri, timeout=(settings.http.connect_timeout, settings.http.read_timeout)
)
