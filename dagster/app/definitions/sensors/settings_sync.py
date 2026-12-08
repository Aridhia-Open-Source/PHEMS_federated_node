"""
Switches the other sensors through the node settings: nexus-api stores a row sensor.<name> (value {}) only when
the operator or a node admin overrides a sensor, and its "enabled" flag is the switch. On every tick this sensor gives
each sensor of the code location the Dagster status its row asks for (enabled is RUNNING, disabled is STOPPED); a
sensor with no row gets the chart's fnDagster.sensors default. Dagster only reads settings, it never writes them. The intervals are not settings: they come from the chart at load
(settings.sensors.sensor(name)). It is always on and never changes itself.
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
SENSOR_GROUP = "sensor"


class SettingsSyncSensor(BaseSensor):
    """Sets each sensor of this code location to the status its setting row asks for, or the chart default."""

    def __init__(self, context: SensorEvaluationContext, backend_api: BackendAPI, dagster_api: DagsterClient):
        super().__init__(context)
        self.backend_api = backend_api
        self.dagster_api = dagster_api

    def code_location_sensors(self) -> list[dict]:
        """This code location's sensors as Dagster lists them, without settings_sync itself."""
        return [
            sensor for sensor in self.dagster_api.list_sensors()
            if sensor["selector"]["repositoryLocationName"] == LOCATION and sensor["name"] != SETTINGS_SYNC
        ]

    def apply_status(self, sensors: list[dict], rows: dict[str, dict]) -> dict[str, list[str]]:
        """
        Starts or stops each sensor whose status differs from its row's enabled, or from the chart's default when it
        has no row; returns the names by status.
        """
        changed = {RUNNING: [], STOPPED: []}
        for sensor in sensors:
            row = rows.get(sensor_setting(sensor["name"]))
            enabled = row["enabled"] if row else settings.sensors.sensor(sensor["name"]).enabled
            status = RUNNING if enabled else STOPPED
            if sensor["status"] != status:
                self.dagster_api.set_sensor_status(sensor, status)
                self.log.info(f"Set sensor {sensor['name']} to {status}")
                changed[status].append(sensor["name"])
        return changed

    def __call__(self):
        """Starts or stops each sensor to match its row (or the chart default), and yields a SkipReason."""
        sensors = self.code_location_sensors()
        rows = {row["name"]: row for row in self.backend_api.list_settings(group=SENSOR_GROUP)}
        changed = self.apply_status(sensors, rows)
        yield dg.SkipReason(
            f"Started: {', '.join(changed[RUNNING]) or 'none'}. Stopped: {', '.join(changed[STOPPED]) or 'none'}."
        )


@dg.sensor(
    name=SETTINGS_SYNC,
    minimum_interval_seconds=settings.sensors.sensor(SETTINGS_SYNC).min_interval_seconds,
    default_status=dg.DefaultSensorStatus.RUNNING,
    required_resource_keys={"backend_api", "dagster_api"},
)
def settings_sync(context: SensorEvaluationContext):
    """Every tick, start or stop each sensor to match its sensor.<name> setting, or the chart default."""
    sensor = SettingsSyncSensor(
        context=context,
        backend_api=cast(BackendAPI, context.resources.backend_api),
        dagster_api=cast(DagsterClient, context.resources.dagster_api),
    )
    yield from sensor()


SENSORS = [settings_sync]
