from types import SimpleNamespace
from unittest.mock import MagicMock

import dagster as dg

from fednode.clients.dagster.client import LOCATION
from app.definitions.sensors.settings_sync import SettingsSyncSensor


def sensor(name, status, location=LOCATION, interval=30):
    return {"name": name, "status": status, "interval_seconds": interval, "state_id": f"id-{name}", "selector": {
        "repositoryLocationName": location, "repositoryName": "__repository__", "sensorName": name,
    }}


def row(value=None, enabled=True):
    return {"value": value or {}, "enabled": enabled}


def tick(node_settings, sensors):
    """node_settings: setting name -> row (see row())"""
    backend_api = MagicMock()
    backend_api.list_settings.return_value = [{"name": name, **setting} for name, setting in node_settings.items()]
    dagster_api = MagicMock()
    dagster_api.list_sensors.return_value = sensors
    result = list(SettingsSyncSensor(SimpleNamespace(log=MagicMock()), backend_api, dagster_api)())
    changes = [(call.args[0]["name"], call.args[1]) for call in dagster_api.set_sensor_status.call_args_list]
    changes += [("reload", None)] * dagster_api.reload_location.call_count
    return result, changes


def test_a_sensor_follows_its_setting():
    result, changes = tick(
        {"sensor.a": row(enabled=False), "sensor.b": row({"interval_seconds": 30})},
        [sensor("a", "RUNNING"), sensor("b", "STOPPED")],
    )
    assert changes == [("a", "STOPPED"), ("b", "RUNNING")]
    assert result == [dg.SkipReason("Started: b. Stopped: a. Reloaded for the intervals of: none.")]


def test_a_sensor_with_no_setting_or_an_enabled_one_is_started():
    _, changes = tick({"sensor.b": row({"interval_seconds": 30})}, [sensor("a", "STOPPED"), sensor("b", "STOPPED")])
    assert changes == [("a", "RUNNING"), ("b", "RUNNING")]


def test_a_sensor_that_matches_is_left_alone():
    result, changes = tick({"sensor.a": row(enabled=False)}, [sensor("a", "STOPPED"), sensor("b", "RUNNING")])
    assert changes == []
    assert result == [dg.SkipReason("Every sensor matches its setting.")]


def test_settings_sync_never_changes_itself():
    _, changes = tick(
        {"sensor.settings_sync": row({"interval_seconds": 5}, enabled=False)}, [sensor("settings_sync", "RUNNING")]
    )
    assert changes == []


def test_another_code_location_is_left_alone():
    _, changes = tick({"sensor.a": row({"interval_seconds": 5}, enabled=False)}, [sensor("a", "RUNNING", location="other")])
    assert changes == []


def test_other_settings_are_ignored():
    _, changes = tick({"anything": row(enabled=False), "results.a": row(enabled=False)}, [sensor("a", "RUNNING")])
    assert changes == []


def test_a_changed_interval_reloads_the_code_location_once():
    result, changes = tick(
        {"sensor.a": row({"interval_seconds": 5}), "sensor.b": row({"interval_seconds": 10})},
        [sensor("a", "RUNNING"), sensor("b", "RUNNING")],
    )
    assert changes == [("reload", None)]
    assert result == [dg.SkipReason("Started: none. Stopped: none. Reloaded for the intervals of: a, b.")]


def test_an_interval_that_matches_reloads_nothing():
    _, changes = tick({"sensor.a": row({"interval_seconds": 5})}, [sensor("a", "RUNNING", interval=5)])
    assert changes == []


def test_a_disabled_setting_stops_the_sensor_and_does_not_fall_back_to_on():
    _, changes = tick({"sensor.x": row({"interval_seconds": 5}, enabled=False)}, [sensor("x", "RUNNING")])
    assert changes == [("x", "STOPPED")]
