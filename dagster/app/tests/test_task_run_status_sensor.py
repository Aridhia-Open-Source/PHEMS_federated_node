from unittest.mock import MagicMock, patch

import dagster as dg
import pytest
import requests

from app.definitions.sensors.task import (
    SENSORS,
    task_canceled_sensor,
    task_failure_sensor,
    task_queued_sensor,
    task_started_sensor,
    task_success_sensor,
)
from app.definitions.sensors.task.run_status import TaskRunStatusSensor
from app.tests.conftest import make_dagster_run, make_success_event

TAGS = {"fn/trigger": "task", "fn/task_id": "9", "fn/attempt": "1", "fn/project_id": "3"}
START_TIME = 1699999990.0
END_TIME = 1700000000.0


def sensor_for(status, tags=TAGS, backend_api=None):
    # A queued run cannot be built without a code origin, so the run is a stand-in
    run = MagicMock(status=status, run_id="test-run-id", tags=tags)
    context = MagicMock(dagster_run=run)
    context.instance.get_run_record_by_id.return_value.start_time = START_TIME
    context.instance.get_run_record_by_id.return_value.end_time = END_TIME
    return TaskRunStatusSensor(context=context, backend_api=backend_api or MagicMock())


@pytest.mark.parametrize("status,task_status,time_field", [
    (dg.DagsterRunStatus.QUEUED, "QUEUED", None),
    (dg.DagsterRunStatus.STARTED, "RUNNING", "started_at"),
    (dg.DagsterRunStatus.SUCCESS, "SUCCESS", "completed_at"),
    (dg.DagsterRunStatus.FAILURE, "FAILED", "completed_at"),
    (dg.DagsterRunStatus.CANCELED, "CANCELED", "completed_at"),
])
def test_the_run_status_maps_to_the_task_status(status, task_status, time_field):
    backend_api = MagicMock()

    sensor_for(status, backend_api=backend_api)()

    (project_id, task_id, fields), _ = backend_api.patch_task.call_args
    assert (project_id, task_id) == (3, 9)
    assert fields["status"] == task_status
    # A terminal status records both times: the start comes from the run, as the STARTED event may have been missed
    times = {"completed_at", "started_at"} if time_field == "completed_at" else ({time_field} if time_field else set())
    assert set(fields) - {"status", "executor_run_id"} == times
    assert fields["executor_run_id"] == "test-run-id"
    if time_field == "completed_at":
        assert fields["completed_at"] == "2023-11-14T22:13:20Z"
        assert fields["started_at"] == "2023-11-14T22:13:10Z"


def test_a_run_with_no_start_time_records_only_when_it_ended():
    backend_api = MagicMock()
    sensor = sensor_for(dg.DagsterRunStatus.SUCCESS, backend_api=backend_api)
    sensor.context.instance.get_run_record_by_id.return_value.start_time = None

    sensor()

    (_, _, fields), _ = backend_api.patch_task.call_args
    assert "started_at" not in fields and fields["completed_at"] == "2023-11-14T22:13:20Z"


def test_the_map_covers_exactly_the_statuses_the_sensors_monitor():
    assert set(TaskRunStatusSensor.STATUS_MAP) == {
        dg.DagsterRunStatus.QUEUED, dg.DagsterRunStatus.STARTED, dg.DagsterRunStatus.SUCCESS,
        dg.DagsterRunStatus.FAILURE, dg.DagsterRunStatus.CANCELED,
    }


@pytest.fixture
def build_backend_api(monkeypatch):
    """The sensor's backend client builder, replaced: what it was called with, and the client it gives."""
    for key, value in {
        "SERVICES_NEXUS_URI": "http://nexus-api.fn.svc:5000",
        "SERVICES_NEXUS_USER": "dagster",
        "SERVICES_NEXUS_PASSWORD_FILE": "/etc/secrets/dagster/DAGSTER_KC_PASSWORD",
        "SERVICES_DAGSTER_URI": "http://fn-dagster-webserver.fn.svc:80",
    }.items():
        monkeypatch.setenv(key, value)

    with patch("app.definitions.sensors.task.build_backend_api", return_value=MagicMock()) as build:
        yield build


@pytest.fixture
def backend_api(build_backend_api):
    return build_backend_api.return_value


def context_for(run, instance):
    return dg.build_run_status_sensor_context(
        sensor_name="test",
        dagster_event=make_success_event(),
        dagster_instance=instance,
        dagster_run=run,
    )


def test_registered_sensor_patches_for_task_runs(backend_api, dagster_instance, monkeypatch):
    monkeypatch.setattr(
        dagster_instance, "get_run_record_by_id", lambda run_id: MagicMock(start_time=START_TIME, end_time=END_TIME)
    )
    run = make_dagster_run(tags=TAGS).with_status(dg.DagsterRunStatus.SUCCESS)

    task_success_sensor(context_for(run, dagster_instance))

    backend_api.patch_task.assert_called_once()
    assert backend_api.patch_task.call_args[0][2]["status"] == "SUCCESS"


def test_registered_sensor_ignores_runs_of_other_triggers(backend_api, build_backend_api, dagster_instance):
    run = make_dagster_run(tags={"fn/trigger": "manual"}).with_status(dg.DagsterRunStatus.SUCCESS)

    task_success_sensor(context_for(run, dagster_instance))

    backend_api.patch_task.assert_not_called()
    build_backend_api.assert_not_called()


def test_registered_sensor_signs_in_to_the_backend_with_the_nexus_settings(
    backend_api, build_backend_api, dagster_instance, monkeypatch
):
    monkeypatch.setattr(
        dagster_instance, "get_run_record_by_id", lambda run_id: MagicMock(start_time=START_TIME, end_time=END_TIME)
    )
    run = make_dagster_run(tags=TAGS).with_status(dg.DagsterRunStatus.SUCCESS)

    task_success_sensor(context_for(run, dagster_instance))

    build_backend_api.assert_called_once()
    config = build_backend_api.call_args.args[0]
    assert (config.uri, config.user) == ("http://nexus-api.fn.svc:5000", "dagster")
    assert config.password_file == "/etc/secrets/dagster/DAGSTER_KC_PASSWORD"


def test_run_status_sensors_are_registered_and_stopped_by_default():
    sensors = [task_queued_sensor, task_started_sensor, task_success_sensor,
               task_failure_sensor, task_canceled_sensor]

    assert all(s in SENSORS for s in sensors)
    assert all(s.default_status == dg.DefaultSensorStatus.STOPPED for s in sensors)


def test_a_409_from_a_finished_task_is_skipped():
    backend_api = MagicMock()
    backend_api.patch_task.side_effect = requests.HTTPError(response=MagicMock(status_code=409, text="finished"))

    sensor_for(dg.DagsterRunStatus.STARTED, backend_api=backend_api)()


def test_any_other_backend_error_raises():
    backend_api = MagicMock()
    backend_api.patch_task.side_effect = requests.HTTPError(response=MagicMock(status_code=500))

    with pytest.raises(requests.HTTPError):
        sensor_for(dg.DagsterRunStatus.STARTED, backend_api=backend_api)()


DELIVERY_TAGS = {"fn/trigger": "delivery", "fn/delivery_task_id": "7"}


@pytest.mark.parametrize("sensor", [
    task_queued_sensor, task_started_sensor, task_success_sensor, task_failure_sensor, task_canceled_sensor,
])
def test_registered_sensors_ignore_delivery_runs(backend_api, dagster_instance, sensor):
    run = make_dagster_run(tags=DELIVERY_TAGS).with_status(dg.DagsterRunStatus.SUCCESS)

    sensor(context_for(run, dagster_instance))

    backend_api.patch_task.assert_not_called()


def test_a_failed_delivery_run_never_patches_the_task(backend_api, dagster_instance):
    run = make_dagster_run(tags=DELIVERY_TAGS).with_status(dg.DagsterRunStatus.FAILURE)

    task_failure_sensor(context_for(run, dagster_instance))

    backend_api.patch_task.assert_not_called()
