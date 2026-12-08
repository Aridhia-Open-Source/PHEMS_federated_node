from app.definitions.sensors import git, settings_sync, task

SENSORS = [*git.SENSORS, *task.SENSORS, *settings_sync.SENSORS]
JOBS = [*git.JOBS, *task.JOBS]

__all__ = [
    "SENSORS",
    "JOBS",
]
