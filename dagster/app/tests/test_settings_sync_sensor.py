from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import dagster as dg

from fednode.clients.dagster.client import LOCATION
from app.definitions.sensors import settings_sync
from app.definitions.sensors.settings_sync import SettingsSyncSensor
from app.settings.groups import SensorsConfig, SensorsSettings


def sensor(name, status, location=LOCATION):
    return {"name": name, "status": status, "interval_seconds": 30, "state_id": f"id-{name}", "selector": {
        "repositoryLocationName": location, "repositoryName": "__repository__", "sensorName": name,
    }}


def row(enabled=True):
    return {"value": {}, "enabled": enabled}


def tick(node_settings, sensors, chart=None):
    """node_settings: setting name -> row (see row()); chart: the chart's sensors block, as SENSORS_CONFIG has it"""
    backend_api = MagicMock()
    backend_api.list_settings.return_value = [{"name": name, **setting} for name, setting in node_settings.items()]
    dagster_api = MagicMock()
    dagster_api.list_sensors.return_value = sensors
    config = SensorsSettings(config=SensorsConfig.model_validate(chart or {}))
    with patch.object(settings_sync.settings, "sensors", config):
        result = list(SettingsSyncSensor(SimpleNamespace(log=MagicMock()), backend_api, dagster_api)())
    changes = [(call.args[0]["name"], call.args[1]) for call in dagster_api.set_sensor_status.call_args_list]
    return result, changes, backend_api


def test_the_sensor_settings_are_read_by_group():
    _, _, backend_api = tick({}, [])
    backend_api.list_settings.assert_called_once_with(group="sensor")


def test_a_sensor_follows_its_setting():
    result, changes, _ = tick({"sensor.a": row(enabled=False), "sensor.b": row()}, [sensor("a", "RUNNING"), sensor("b", "STOPPED")])
    assert changes == [("a", "STOPPED"), ("b", "RUNNING")]
    assert result == [dg.SkipReason("Started: b. Stopped: a.")]


def test_a_sensor_without_a_setting_follows_the_chart_default_and_nothing_is_written():
    result, changes, backend_api = tick({}, [sensor("a", "STOPPED")])
    assert changes == [("a", "RUNNING")]
    assert result == [dg.SkipReason("Started: a. Stopped: none.")]
    backend_api.create_setting.assert_not_called()


def test_a_sensor_without_a_setting_follows_the_charts_override():
    chart = {"defaults": {"enabled": True}, "sensors": {"a": {"enabled": False}}}
    _, changes, _ = tick({}, [sensor("a", "RUNNING"), sensor("b", "STOPPED")], chart)
    assert changes == [("a", "STOPPED"), ("b", "RUNNING")]


def test_an_existing_setting_wins_over_the_chart():
    chart = {"defaults": {"enabled": False}}
    _, changes, _ = tick({"sensor.a": row()}, [sensor("a", "RUNNING")], chart)
    assert changes == []


def test_a_sensor_that_matches_is_left_alone():
    _, changes, _ = tick({"sensor.a": row(enabled=False), "sensor.b": row()}, [sensor("a", "STOPPED"), sensor("b", "RUNNING")])
    assert changes == []


def test_settings_sync_never_changes_itself():
    _, changes, _ = tick({}, [sensor("settings_sync", "STOPPED")])
    assert changes == []


def test_another_code_location_is_left_alone():
    _, changes, _ = tick({"sensor.a": row(enabled=False)}, [sensor("a", "RUNNING", location="other")])
    assert changes == []
