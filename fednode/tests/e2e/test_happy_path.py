"""
A PR in the Gitea trigger repo, through a task, to a merged results PR in the results repo.
One test per fncli command or state change, run in order on one project: a failure names the
hop, and the first failure stops the run.

The sensors start on their own after a deploy (settings_sync starts each from the chart's sensors defaults, or from its
sensor.<name> setting when one overrides them); the run does not start them.
With E2E_DEPLOY=flux the node is deployed through Flux first (conftest.flux_node).
"""

import base64
import json
import subprocess
import urllib.request

import pytest

from fednode.cli.cmds.pr import (
    commit_gitea_file_command,
    create_gitea_branch_command,
    create_gitea_pr_command,
    merge_gitea_pr_command,
    merge_results_pr_command,
    new_branch_name,
)
from fednode.cli.backend import FncliBackendAPI
from fednode.cli.cmds.common import DagsterConfig, NamespaceConfig
from fednode.clients.dagster.client import DagsterClient
from fednode.http import BackendSession
from fednode.tests.e2e.conftest import (
    PR_STATES,
    TRIGGER_FILE,
    RESULT_STEPS,
    SETUP_STEPS,
    TASK_STATUSES,
    QUIET_SENSORS,
    TEARDOWN_STEPS,
    pull_requests,
    reached,
    wait_for,
)

pytestmark = [pytest.mark.e2e, pytest.mark.e2e_success, pytest.mark.usefixtures("final_teardown")]

TASK_TIMEOUT = 600
STEP_TIMEOUT = 300
NODE_ADMIN_GROUP = "/roles/nodeadmin"


@pytest.fixture(scope="module")
def flow():
    """What the steps hand on to each other."""
    return {}


def our_pr(snapshot, flow):
    return next((pr for pr in pull_requests(snapshot) if pr["number"] == flow["pr_number"]), None)


def our_task(snapshot, flow):
    return next((t for t in snapshot["tasks"] if t["id"] == flow["task_id"]), None)


def our_result(snapshot, flow):
    return next((r for r in snapshot["results"] if r["task_id"] == flow["task_id"]), None)


def test_deploy_healthy(fncli):
    """Every deployment of the node and of Keycloak is available, and nexus-api answers its health check."""
    for namespace in (NamespaceConfig().namespace, fncli.context.node.keycloak_namespace):
        subprocess.run(
            ["kubectl", "wait", "deployment", "--all", "-n", namespace, "--for=condition=Available", "--timeout=600s"], check=True,
        )
    with urllib.request.urlopen(f"{fncli.context.node.url}/health_check", timeout=10) as response:
        assert response.status == 200


def token_groups(token: str) -> list[str]:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["groups"]


def test_first_user_login(fncli):
    """The first user logs in as a NodeAdmin and reads the sensor settings. A sensor has a row only when it is overridden,
    so the list may be empty; the pipeline sensors run from the chart defaults."""
    username, password = fncli.admin_login
    session = BackendSession(fncli.context.node.url, username, lambda: password)
    assert NODE_ADMIN_GROUP in token_groups(session.access_token)
    rows = FncliBackendAPI(session).list_settings(group="sensor")
    assert all(row["name"].startswith("sensor.") for row in rows), rows

    api = DagsterClient(DagsterConfig().dagster_url)

    def running():
        return all(api.get_sensor_state(name)["status"] == "RUNNING" for name in QUIET_SENSORS) or None

    wait_for(running, 120, f"{QUIET_SENSORS} running")


@pytest.mark.parametrize("step", TEARDOWN_STEPS)
def test_teardown_leftovers(fncli, step):
    step(fncli)


@pytest.mark.parametrize("step", SETUP_STEPS)
def test_setup(fncli, step):
    step(fncli)


def test_verify_project_after_setup(fncli):
    fncli.run("verify-project", *fncli.step_args)


def test_create_gitea_branch(fncli, flow):
    flow["branch"] = new_branch_name()
    fncli.call(create_gitea_branch_command, branch=flow["branch"])


def test_commit_gitea_file(fncli, flow):
    fncli.call(commit_gitea_file_command, branch=flow["branch"], kind="watched", trigger_file=TRIGGER_FILE)


def test_create_gitea_pr(fncli, flow):
    flow["pr_number"] = fncli.call(create_gitea_pr_command, branch=flow["branch"], kind="watched")["number"]


def test_merge_gitea_pr(fncli, flow):
    fncli.call(merge_gitea_pr_command, number=flow["pr_number"], watch=False, timeout=0)


def test_pr_ingested(fncli, flow):
    def ingested(snapshot):
        pr = our_pr(snapshot, flow)
        return pr and reached(PR_STATES, pr["state"], "UNKNOWN")

    fncli.wait_for_state(f"PR #{flow['pr_number']} ingested (UNKNOWN or later)", STEP_TIMEOUT, ingested)


def test_pr_yielded(fncli, flow):
    def yielded(snapshot):
        pr = our_pr(snapshot, flow)
        return pr if pr and pr["state"] == "YIELDED" and pr["task_id"] else None

    flow["task_id"] = fncli.wait_for_state(f"PR #{flow['pr_number']} YIELDED with a task_id", STEP_TIMEOUT, yielded)["task_id"]


def test_task_created(fncli, flow):
    fncli.wait_for_state(f"task {flow['task_id']} created", STEP_TIMEOUT, lambda s: our_task(s, flow))


@pytest.mark.parametrize(
    "status, timeout",
    [("QUEUED", STEP_TIMEOUT), ("RUNNING", STEP_TIMEOUT), ("SUCCESS", TASK_TIMEOUT)],
    ids=["queued", "started", "success"],
)
def test_task_status(fncli, flow, status, timeout):
    def check(snapshot):
        task = our_task(snapshot, flow)
        return task and reached(TASK_STATUSES, task["status"], status)

    fncli.wait_for_state(f"task {flow['task_id']} {status} (or later)", timeout, check)


def test_result_exists(fncli, flow):
    fncli.wait_for_state(f"a result of task {flow['task_id']}", STEP_TIMEOUT, lambda s: our_result(s, flow))


def test_result_pushed(fncli, flow):
    def check(snapshot):
        result = our_result(snapshot, flow)
        return result and reached(RESULT_STEPS, result["step"], "PUSHED")

    fncli.wait_for_state(f"the result of task {flow['task_id']} at step PUSHED (or later)", STEP_TIMEOUT, check)


def test_result_opened(fncli, flow):
    def check(snapshot):
        result = our_result(snapshot, flow)
        return result if result and reached(RESULT_STEPS, result["step"], "OPENED") else None

    flow["results_number"] = fncli.wait_for_state(f"the result of task {flow['task_id']} at step OPENED (or later)", STEP_TIMEOUT, check)["number"]


def test_merge_results_pr(fncli, flow):
    fncli.call(merge_results_pr_command, number=flow["results_number"])


def test_result_merged(fncli, flow):
    def check(snapshot):
        result = our_result(snapshot, flow)
        return result and reached(RESULT_STEPS, result["step"], "MERGED")

    fncli.wait_for_state(f"the result of task {flow['task_id']} at step MERGED", STEP_TIMEOUT, check)


def test_verify_project_at_end(fncli):
    fncli.run("verify-project", *fncli.step_args)


def test_verify_repo(fncli):
    fncli.run("verify-repo", "--tail", "1", *fncli.step_args)
