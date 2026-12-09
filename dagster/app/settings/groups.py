"""Dagster's settings groups."""
import dagster as dg
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel
from pydantic_settings import SettingsConfigDict

from fednode import settings as shared

TERMINATION_GRACE_PERIOD_SECONDS = 300
RUN_LABEL = "fn/run_id"
TASK_LABEL = "fn/task_id"
CONFIG_FILE_NAME = "config.json"
CONFIG_FILE_PATH = f"/etc/task/{CONFIG_FILE_NAME}"
CONFIG_VOLUME_NAME = "task-config"


class NodeSettings(shared.NodeSettings):
    id: str

    @field_validator("id")
    @classmethod
    def not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("required")
        return value


class NamespacesSettings(shared.NamespacesSettings):
    deployment: str
    tasks: str

    @field_validator("deployment", "tasks")
    @classmethod
    def not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("required")
        return value


class HttpSettings(shared.HttpSettings):
    connect_timeout: float = 3
    read_timeout: float = 10


class NexusSettings(shared.NexusSettings):
    uri: str = Field(min_length=1)
    user: str = Field(min_length=1)
    password_file: str = Field(min_length=1)


class DagsterSettings(shared.DagsterSettings):
    """The webserver's GraphQL API, which the settings_sync sensor starts and stops the sensors through."""
    uri: str = Field(min_length=1)


class ServicesSettings(shared.EnvSettings):
    nexus: NexusSettings = Field(default_factory=NexusSettings)
    dagster: DagsterSettings = Field(default_factory=DagsterSettings)


class ArtifactsSettings(shared.EnvSettings):
    model_config = SettingsConfigDict(env_prefix="ARTIFACTS_")

    pvc_name: str
    mount_path: str

    @field_validator("pvc_name", "mount_path")
    @classmethod
    def not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("required")
        return value


class SecuritySettings(shared.EnvSettings):
    model_config = SettingsConfigDict(env_prefix="TASKS_SECURITY_")

    fs_group: int | None = None
    run_as_user: int | None = None
    run_as_group: int | None = None
    supplemental_groups: str = ""

    def to_pod_security_context(self) -> dict:
        ctx = {}
        if self.fs_group is not None:
            ctx["fsGroup"] = self.fs_group
        if self.run_as_user is not None:
            ctx["runAsUser"] = self.run_as_user
        if self.run_as_group is not None:
            ctx["runAsGroup"] = self.run_as_group
        if self.supplemental_groups:
            ctx["supplementalGroups"] = [int(g) for g in self.supplemental_groups.split(",") if g.strip()]
        return ctx

    def to_container_security_context(self) -> dict:
        return {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "seccompProfile": {"type": "RuntimeDefault"},
            "runAsNonRoot": True,
        }


class TasksSettings(shared.EnvSettings):
    model_config = SettingsConfigDict(env_prefix="TASKS_")

    active_deadline_seconds: int
    security: SecuritySettings = Field(default_factory=SecuritySettings)


class ResultsSettings(shared.EnvSettings):
    model_config = SettingsConfigDict(env_prefix="RESULTS_")

    max_zip_bytes: int = 10485760
    max_attempts: int = 5


class SensorConfig(BaseModel):
    """What a sensor runs with: whether it is registered on, and its minimum seconds between ticks."""
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid")

    enabled: bool = True
    min_interval_seconds: int = 30


class SensorOverride(BaseModel):
    """A sensor's own entry in the chart's sensors block: only what it changes from the defaults."""
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid")

    enabled: bool | None = None
    min_interval_seconds: int | None = None


class SensorsConfig(BaseModel):
    """The chart's fnDagster.sensors block: defaults, and an override per sensor name."""
    model_config = ConfigDict(extra="forbid")

    defaults: SensorConfig = Field(default_factory=SensorConfig)
    sensors: dict[str, SensorOverride] = Field(default_factory=dict)


class SensorsSettings(shared.EnvSettings):
    model_config = SettingsConfigDict(env_prefix="SENSORS_")

    initial_status: dg.DefaultSensorStatus = dg.DefaultSensorStatus.STOPPED
    retry_interval_seconds: int = 60
    # JSON of the chart's sensors block (SENSORS_CONFIG)
    config: SensorsConfig = Field(default_factory=SensorsConfig)

    def sensor(self, name: str) -> SensorConfig:
        """The sensor's settings: its override over the defaults."""
        override = self.config.sensors.get(name, SensorOverride())
        return self.config.defaults.model_copy(update=override.model_dump(exclude_none=True))
