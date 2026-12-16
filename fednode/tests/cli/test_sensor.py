import click
import pytest
from unittest.mock import MagicMock, patch

from fednode.cli.cmds.sensor import ALL_SENSORS, RUN_STATUS_SENSORS, SENSORS, start_sensor_command, stop_sensor_command


def test_the_delivery_sensors_are_selectable_and_in_all():
    assert SENSORS["delivery"] == [
        "task_results_delivery_sensor", "results_pull_request_sync_sensor", "results_delivery_retry_sensor"
    ]
    assert "task_results_delivery_sensor" in SENSORS["all"]
    assert "results_pull_request_sync_sensor" in SENSORS["all"]
    assert "results_delivery_retry_sensor" in SENSORS["all"]


def test_the_reconcile_sensor_is_selectable_and_in_all():
    assert "task_reconcile_sensor" in SENSORS["status"]
    assert "task_reconcile_sensor" in SENSORS["all"]


def test_all_covers_the_twelve_sensors_once_each():
    assert "settings_sync" not in ALL_SENSORS
    assert len(ALL_SENSORS) == len(set(ALL_SENSORS)) == 12
    assert set(ALL_SENSORS) >= {*RUN_STATUS_SENSORS, "task_launcher_sensor", "task_reconcile_sensor"}


NAMESPACE = "fn-operator"


class Node:
    """The node's Setting resources and Dagster's sensors; a sensor takes its setting after `lag` status reads."""

    def __init__(self, lag=1, labels=None):
        self.calls = []
        self.status = {}
        self.reads = {}
        self.lag = lag
        self.resources = {
            "sensor.task_reconcile_sensor": {
                "metadata": {"name": "reconcile", "namespace": NAMESPACE, "labels": labels or {}},
                "spec": {"name": "sensor.task_reconcile_sensor", "value": {}},
            }
        }
        self.dagster_api = MagicMock()
        self.dagster_api.get_sensor_state.side_effect = self.get_sensor_state

    def list_resources(self, plural):
        assert plural == "settings"
        return list(self.resources.values())

    def create(self, plural, namespace, body):
        self.resources[body["spec"]["name"]] = body
        self.switch(body["spec"]["name"], body["spec"]["enabled"])

    def merge(self, plural, namespace, name, body):
        resource = next(item for item in self.resources.values() if item["metadata"]["name"] == name)
        resource["spec"].update(body["spec"])
        self.switch(resource["spec"]["name"], body["spec"]["enabled"])

    def switch(self, name, enabled):
        sensor = name.removeprefix("sensor.")
        self.calls.append(("start" if enabled else "stop", sensor))
        self.status[sensor] = "RUNNING" if enabled else "STOPPED"
        self.reads[sensor] = 0

    def get_sensor_state(self, name):
        self.reads[name] += 1
        return {"status": self.status[name] if self.reads[name] > self.lag else "PENDING"}


def run_command(command, group=None, name=None, node=None):
    node = node or Node()
    with (
        patch("fednode.cli.cmds.sensor.check_kube_context"),
        patch("fednode.cli.cmds.sensor.list_node_config", node.list_resources),
        patch("fednode.cli.cmds.sensor.create_node_config", node.create),
        patch("fednode.cli.cmds.sensor.merge_node_config", node.merge),
        patch("fednode.cli.cmds.sensor.DagsterClient", return_value=node.dagster_api),
        patch("fednode.cli.cmds.sensor.DagsterConfig"),
        patch("fednode.cli.cmds.sensor.time.sleep"),
    ):
        command.callback(group=group, name=name, context=None)
    return node.calls


def test_start_sensor_all_starts_every_sensor():
    calls = run_command(start_sensor_command, group="all")

    assert calls == [("start", name) for name in ALL_SENSORS]


def test_stop_sensor_all_stops_every_sensor():
    calls = run_command(stop_sensor_command, group="all")

    assert calls == [("stop", name) for name in reversed(ALL_SENSORS)]


def test_stopping_a_group_reverses_the_order_of_starting_it():
    assert [n for _, n in run_command(start_sensor_command, group="delivery")] == SENSORS["delivery"]
    assert [n for _, n in run_command(stop_sensor_command, group="delivery")] == SENSORS["delivery"][::-1]


def test_a_sensor_can_be_picked_by_name_and_the_reconcile_sensor_is_one_of_them():
    assert run_command(start_sensor_command, name="task_reconcile_sensor") == [("start", "task_reconcile_sensor")]
    assert run_command(stop_sensor_command, name="task_reconcile_sensor") == [("stop", "task_reconcile_sensor")]


@pytest.mark.parametrize("group,name", [(None, None), ("all", "task_reconcile_sensor")])
def test_exactly_one_of_group_and_name_is_needed(group, name):
    with pytest.raises(click.UsageError):
        run_command(start_sensor_command, group=group, name=name)


def test_the_command_waits_until_dagster_shows_the_new_status():
    node = Node(lag=3)
    run_command(start_sensor_command, name="task_reconcile_sensor", node=node)
    assert node.reads["task_reconcile_sensor"] == 4


def test_a_sensor_that_never_switches_fails_the_command(monkeypatch):
    monkeypatch.setattr("fednode.cli.cmds.sensor.WAIT_SECONDS", -1)
    with pytest.raises(click.ClickException, match="task_reconcile_sensor"):
        run_command(stop_sensor_command, name="task_reconcile_sensor", node=Node(lag=99))


def test_switching_a_sensor_changes_only_enabled_of_its_resource_and_makes_one_when_there_is_none():
    node = Node()
    run_command(stop_sensor_command, name="task_reconcile_sensor", node=node)
    assert node.resources["sensor.task_reconcile_sensor"]["spec"] == {
        "name": "sensor.task_reconcile_sensor", "value": {}, "enabled": False
    }
    run_command(start_sensor_command, name="task_launcher_sensor", node=node)
    created = node.resources["sensor.task_launcher_sensor"]
    assert created["metadata"] == {"name": "task-launcher-sensor", "namespace": NAMESPACE}
    assert created["spec"] == {"name": "sensor.task_launcher_sensor", "value": {}, "enabled": True}


def test_a_setting_that_flux_manages_is_refused_before_anything_changes():
    node = Node(labels={"kustomize.toolkit.fluxcd.io/name": "fn-deployment"})
    with pytest.raises(click.ClickException, match="Settings are managed by Flux: change the deployment repo's settings instead"):
        run_command(stop_sensor_command, group="all", node=node)
    assert node.calls == []
