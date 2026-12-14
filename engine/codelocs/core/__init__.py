import dagster as dg

from codelocs.core import jobs, resources, sensors
from lib import pipes


defs = dg.Definitions(
    sensors=sensors.SENSORS,
    jobs=[*jobs.JOBS, *sensors.JOBS],
    resources={**pipes.RESOURCES, **resources.RESOURCES},
)
