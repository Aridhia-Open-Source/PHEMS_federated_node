from unittest.mock import MagicMock, patch

import pytest
import requests

from app.definitions.sensors import intervals


@pytest.fixture(autouse=True)
def fresh_node_settings():
    intervals.node_settings.cache_clear()
    yield
    intervals.node_settings.cache_clear()


@pytest.fixture
def backend_api(monkeypatch):
    monkeypatch.setenv("SERVICES_NEXUS_URI", "http://nexus-api.fn.svc:5000")
    monkeypatch.setenv("SERVICES_NEXUS_USER", "dagster")
    monkeypatch.setenv("SERVICES_NEXUS_PASSWORD_FILE", "/etc/secrets/dagster/DAGSTER_KC_PASSWORD")
    monkeypatch.setenv("SERVICES_DAGSTER_URI", "http://fn-dagster-webserver.fn.svc:80")
    monkeypatch.setenv("SENSORS_MIN_INTERVAL_SECONDS", "30")
    api = MagicMock()
    with patch("app.definitions.sensors.intervals.build_backend_api", return_value=api):
        yield api


def test_a_sensor_takes_the_interval_of_its_setting_read_once(backend_api):
    backend_api.get_settings.return_value = {"sensor.a": {"interval_seconds": 5}, "sensor.b": {}}

    assert (intervals.interval("a"), intervals.interval("b"), intervals.interval("c")) == (5, 30, 30)
    backend_api.get_settings.assert_called_once_with()


def test_unreachable_nexus_api_keeps_the_interval_in_code(backend_api):
    backend_api.get_settings.side_effect = requests.ConnectionError("down")

    assert intervals.interval("a") == 30
