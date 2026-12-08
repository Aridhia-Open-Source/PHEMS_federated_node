"""
Each sensor's minimum interval, from interval_seconds in its node setting sensor.<name>. The settings are read from
nexus-api once, when the code location loads; settings_sync reloads the code location when one changes. If nexus-api
cannot be read then, every sensor keeps the interval in code (SENSORS_MIN_INTERVAL_SECONDS) and settings_sync reloads
again on its next tick.
"""
import logging
from functools import cache

import requests
from pydantic import ValidationError

from fednode.clients.dagster.client import sensor_setting
from fednode.http import ClientError
from app.definitions.backend import build_backend_api
from app.settings import settings

logger = logging.getLogger(__name__)


@cache
def node_settings() -> dict:
    """The node settings, read once per process."""
    try:
        return build_backend_api(settings.services.nexus).get_settings()
    except (requests.RequestException, ClientError, ValidationError, OSError) as error:
        logger.warning(f"Node settings not read, every sensor keeps the interval in code: {error!r}")
        return {}


def interval(sensor: str) -> int:
    """The sensor's minimum interval: its setting's interval_seconds, else SENSORS_MIN_INTERVAL_SECONDS."""
    return node_settings().get(sensor_setting(sensor), {}).get("interval_seconds", settings.sensors.min_interval_seconds)
