"""
Applies the node settings to the other sensors: nexus-api stores sensor.<name> = {"interval_seconds": int}
(optional) with an "enabled" flag of its own on the setting row, and on every tick this sensor gives each sensor of
the code location the Dagster status that flag asks for (no row is on, a disabled row is stopped). The intervals are
read when the code location loads (intervals.py): when an enabled sensor's interval_seconds differs from the interval
Dagster loaded, it reloads the code location, at most once a tick. It is always on and never changes itself.
"""
from typing import cast

import dagster as dg
from dagster import SensorEvaluationContext

from fednode.clients.dagster.client import LOCATION, DagsterClient, sensor_setting
from fednode.clients.nexus.client import BackendAPI
from app.definitions.sensors.base import BaseSensor
from app.settings import settings

SETTINGS_SYNC = "settings_sync"
RUNNING = "RUNNING"
STOPPED = "STOPPED"


class SettingsSyncSensor(BaseSensor):
    """Sets every other sensor of this code location to the status and interval its node setting asks for."""

    def __init__(self, context: SensorEvaluationContext, backend_api: BackendAPI, dagster_api: DagsterClient):
        super().__init__(context)
        self.backend_api = backend_api
        self.dagster_api = dagster_api

    def __call__(self):
        """
        Starts or stops each sensor whose status differs from its setting, reloads the code location if an interval
        differs, and yields a SkipReason naming what it did.
        """
        rows = {row["name"]: row for row in self.backend_api.list_settings()}
        changed = {RUNNING: [], STOPPED: []}
        intervals = []
        for sensor in self.dagster_api.list_sensors():
            if sensor["selector"]["repositoryLocationName"] != LOCATION or sensor["name"] == SETTINGS_SYNC:
                continue
            row = rows.get(sensor_setting(sensor["name"]))
            enabled = row is None or row["enabled"]
            status = RUNNING if enabled else STOPPED
            if sensor["status"] != status:
                self.dagster_api.set_sensor_status(sensor, status)
                self.log.info(f"Set sensor {sensor['name']} to {status}")
                changed[status].append(sensor["name"])
            interval = row["value"].get("interval_seconds") if row is not None and enabled else None
            if interval is not None and interval != sensor["interval_seconds"]:
                intervals.append(sensor["name"])
        if intervals:
            self.log.info(f"Reloading code location {LOCATION} for the intervals of {', '.join(intervals)}")
            self.dagster_api.reload_location()
        if not changed[RUNNING] and not changed[STOPPED] and not intervals:
            yield dg.SkipReason("Every sensor matches its setting.")
            return
        yield dg.SkipReason(
            f"Started: {', '.join(changed[RUNNING]) or 'none'}. Stopped: {', '.join(changed[STOPPED]) or 'none'}. "
            f"Reloaded for the intervals of: {', '.join(intervals) or 'none'}."
        )


@dg.sensor(
    name=SETTINGS_SYNC,
    minimum_interval_seconds=settings.sensors.min_interval_seconds,
    default_status=dg.DefaultSensorStatus.RUNNING,
    required_resource_keys={"backend_api", "dagster_api"},
)
def settings_sync(context: SensorEvaluationContext):
    """Every tick, start or stop each sensor, and reload for its interval, to match its node setting sensor.<name>."""
    sensor = SettingsSyncSensor(
        context=context,
        backend_api=cast(BackendAPI, context.resources.backend_api),
        dagster_api=cast(DagsterClient, context.resources.dagster_api),
    )
    yield from sensor()


SENSORS = [settings_sync]
