"""
Commands to turn the Dagster sensors on and off, and to see what they are doing. Turning one on or off sets the "enabled"
flag of the node's Setting resource for sensor.<name> (made when there is none), keeping its value; the nexus operator
syncs it to nexus-api and Dagster's settings_sync sensor applies it on its next tick, which the command waits for. Needs
the Dagster webserver port-forwarded. A Setting that Flux manages is changed in the deployment repository instead.
"""

import logging
import time

import click

from fednode.cli.cmds.common import DagsterConfig, OperatorNamespaceConfig
from fednode.cli.cmds.target import check_kube_context, context_option
from fednode.cli.k8s import GROUP, VERSION, create_node_config, list_node_config, merge_node_config
from fednode.clients.dagster.client import DagsterClient, sensor_setting

logger = logging.getLogger("sensor")

FLUX_LABEL = "kustomize.toolkit.fluxcd.io/name"

# The run-status sensors move a task on as its run does, from the moment they start.
RUN_STATUS_SENSORS = [
    "task_queued_sensor",
    "task_started_sensor",
    "task_success_sensor",
    "task_failure_sensor",
    "task_canceled_sensor",
]
# Safety net: every tick it sets each unfinished task to the current status of its run, so a missed
# run-status event is repaired and the start order does not matter.
RECONCILE_SENSOR = "task_reconcile_sensor"
DELIVERY_SENSOR = "task_results_delivery_sensor"
# Polls the pushed and opened results and copies their PR's state (opened, merged, closed) onto the result.
RESULTS_PR_SYNC_SENSOR = "results_pull_request_sync_sensor"
# Relaunches the deliveries that failed.
DELIVERY_RETRY_SENSOR = "results_delivery_retry_sensor"
# Start order does not matter; stopping writes the settings the other way round.
ALL_SENSORS = [
    *RUN_STATUS_SENSORS,
    RECONCILE_SENSOR,
    DELIVERY_SENSOR,
    RESULTS_PR_SYNC_SENSOR,
    DELIVERY_RETRY_SENSOR,
    "git_pull_request_ingest_sensor",
    "git_pull_request_evaluate_sensor",
    "task_launcher_sensor",
]
SENSORS = {
    "ingest": ["git_pull_request_ingest_sensor"],
    "evaluate": ["git_pull_request_evaluate_sensor"],
    "launcher": ["task_launcher_sensor"],
    "status": [*RUN_STATUS_SENSORS, RECONCILE_SENSOR],
    "delivery": [DELIVERY_SENSOR, RESULTS_PR_SYNC_SENSOR, DELIVERY_RETRY_SENSOR],
    "all": ALL_SENSORS,
}

def sensor_options(command):
    command = click.option(
        "--name",
        type=click.Choice(ALL_SENSORS),
        default=None,
        help="One sensor, by its name.",
    )(command)
    return click.option(
        "--group",
        type=click.Choice(list(SENSORS)),
        default=None,
        help="A group of sensors: 'ingest', 'evaluate', 'launcher', 'status' (the run-status and "
        "reconcile sensors), 'delivery', or 'all'.",
    )(command)


def selected_sensors(group: str | None, name: str | None) -> list[str]:
    if (group is None) == (name is None):
        raise click.UsageError("Give --group or --name, one of them.")
    return [name] if name else SENSORS[group]


# settings_sync applies a setting on its next tick: the interval of settings_sync (fnDagster.sensors, 30 s by default)
WAIT_SECONDS = 120
POLL_SECONDS = 2


def switch_sensors(namespace: str, sensors: list[str], enabled: bool):
    """Set the "enabled" flag of each sensor's Setting resource, then wait until Dagster shows them all in the status asked for."""
    resources = {
        item["spec"]["name"]: item for item in list_node_config("settings") if item["metadata"]["namespace"] == namespace
    }
    for sensor in sensors:
        resource = resources.get(sensor_setting(sensor))
        if resource and FLUX_LABEL in resource["metadata"].get("labels", {}):
            raise click.ClickException("Settings are managed by Flux: change the deployment repo's settings instead")
    for sensor in sensors:
        name = sensor_setting(sensor)
        if name in resources:
            merge_node_config("settings", namespace, resources[name]["metadata"]["name"], {"spec": {"enabled": enabled}})
        else:
            create_node_config("settings", namespace, {
                "apiVersion": f"{GROUP}/{VERSION}",
                "kind": "Setting",
                "metadata": {"name": sensor.replace("_", "-"), "namespace": namespace},
                "spec": {"name": name, "value": {}, "enabled": enabled},
            })
    status = "RUNNING" if enabled else "STOPPED"
    dagster_api = DagsterClient(DagsterConfig().dagster_url)
    deadline = time.monotonic() + WAIT_SECONDS
    waiting = list(sensors)
    while True:
        waiting = [sensor for sensor in waiting if dagster_api.get_sensor_state(sensor)["status"] != status]
        if not waiting:
            break
        if time.monotonic() > deadline:
            raise click.ClickException(
                f"Not {status} after {WAIT_SECONDS}s: {', '.join(waiting)}. Is the settings_sync sensor running?"
            )
        time.sleep(POLL_SECONDS)
    for sensor in sensors:
        logger.info(f"Sensor {sensor} {status}")


@click.command("start-sensor")
@sensor_options
@context_option
def start_sensor_command(group, name, context):
    """Start a group of Dagster sensors, or one by name (no-op if running)."""
    check_kube_context(context)
    switch_sensors(OperatorNamespaceConfig().namespace, selected_sensors(group, name), True)


@click.command("stop-sensor")
@sensor_options
@context_option
def stop_sensor_command(group, name, context):
    """Stop a group of Dagster sensors, or one by name (no-op if stopped)."""
    check_kube_context(context)
    switch_sensors(OperatorNamespaceConfig().namespace, list(reversed(selected_sensors(group, name))), False)


@click.command("sensor-status")
def sensor_status_command():
    """Show every sensor's status and its last 3 ticks."""
    api = DagsterClient(DagsterConfig().dagster_url)
    for name in ALL_SENSORS:
        state = api.get_sensor_state(name)
        logger.info(f"{name}: {state['status']}")
        for tick in state["ticks"]:
            detail = tick["skipReason"] or (tick["error"] or {}).get("message") or ""
            logger.info(f"  {tick['status']} {detail}".rstrip())


COMMANDS = [start_sensor_command, stop_sensor_command, sensor_status_command]
