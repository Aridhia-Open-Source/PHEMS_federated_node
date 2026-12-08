"""
Switches the other sensors through the node settings: nexus-api stores a row sensor.<name> (value {}) per sensor, and
its "enabled" flag is the switch. On every tick this sensor creates the row of each sensor of the code location that
has none, enabled as the chart's fnDagster.sensors says, then gives each sensor the Dagster status its row asks for
(enabled is RUNNING, disabled is STOPPED). The intervals are not settings: they come from the chart at load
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
    """Registers a setting row for each sensor of this code location, and sets each to the status its row asks for."""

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

    def register_missing(self, sensors: list[dict], rows: dict[str, dict]) -> list[str]:
        """
        Creates the row of each sensor that has none, enabled as the chart says, and adds it to rows. A row created
        since the list was read (409) is left alone, and gets its status on the next tick. Returns the names it created.
        """
        registered = []
        for sensor in sensors:
            name = sensor_setting(sensor["name"])
            if name in rows:
                continue
            enabled = settings.sensors.sensor(sensor["name"]).enabled
            if self.backend_api.create_setting(name, {}, enabled):
                self.log.info(f"Registered setting {name}, enabled {enabled}")
                registered.append(sensor["name"])
                rows[name] = {"enabled": enabled}
        return registered

    def apply_status(self, sensors: list[dict], rows: dict[str, dict]) -> dict[str, list[str]]:
        """Starts or stops each sensor whose status differs from its row's enabled; returns the names by status."""
        changed = {RUNNING: [], STOPPED: []}
        for sensor in (s for s in sensors if sensor_setting(s["name"]) in rows):
            status = RUNNING if rows[sensor_setting(sensor["name"])]["enabled"] else STOPPED
            if sensor["status"] != status:
                self.dagster_api.set_sensor_status(sensor, status)
                self.log.info(f"Set sensor {sensor['name']} to {status}")
                changed[status].append(sensor["name"])
        return changed

    def __call__(self):
        """Registers the missing rows, starts or stops each sensor to match its row, and yields a SkipReason."""
        sensors = self.code_location_sensors()
        rows = {row["name"]: row for row in self.backend_api.list_settings(group=SENSOR_GROUP)}
        registered = self.register_missing(sensors, rows)
        changed = self.apply_status(sensors, rows)
        yield dg.SkipReason(
            f"Registered: {', '.join(registered) or 'none'}. "
            f"Started: {', '.join(changed[RUNNING]) or 'none'}. Stopped: {', '.join(changed[STOPPED]) or 'none'}."
        )


@dg.sensor(
    name=SETTINGS_SYNC,
    minimum_interval_seconds=settings.sensors.sensor(SETTINGS_SYNC).min_interval_seconds,
    default_status=dg.DefaultSensorStatus.RUNNING,
    required_resource_keys={"backend_api", "dagster_api"},
)
def settings_sync(context: SensorEvaluationContext):
    """Every tick, register the missing sensor.<name> settings and start or stop each sensor to match its row."""
    sensor = SettingsSyncSensor(
        context=context,
        backend_api=cast(BackendAPI, context.resources.backend_api),
        dagster_api=cast(DagsterClient, context.resources.dagster_api),
    )
    yield from sensor()


SENSORS = [settings_sync]
