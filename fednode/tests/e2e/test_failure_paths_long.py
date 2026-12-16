"""
The long-running failure paths of the GlobalResource flow: the groups where a task runs to the end or a result is delivered.
Same style as the happy path: one test per fncli command or expected state, in order, on one project, stopping at the first
failure with the last snapshot. Each group of tests leaves the project as the next expects it: resources active, tokens restored,
everything switched back on. The quick groups, which never wait for a task to run, are in test_failure_paths.py (run with
`--e2e failure`), and its docstring lists what no e2e suite covers for now.

It starts with a second project on the same repository, a lost token and its recovery, and a failing task. Then a project that
is disabled while a pull request is merged gets that pull request's task when it is enabled with backfill. The last group is
work in flight: a results resource switched off before delivery (the result is held FAILED and the delivery retry sensor delivers
it once the resource and its Secret are on). Then tasks held PENDING (the launcher sensor stopped) fail at launch when their dataset
resource is revoked, their global dataset or its Secret is switched off, or the results target_dir changes; and a result held
before delivery (the delivery sensor stopped) is REVOKED when its results resource is revoked. The rules are in ../../../docs/architecture/revoke-and-enabled.md.

It clears and sets up the project itself, so it runs on its own on a fresh project.

The "nothing happens" checks wait a few sensor ticks (5 ticks of the cluster's sensor interval; E2E_FAST_SENSORS=1 sets it to 1 s for the run). The project is cleared at the start of the run, and kept
afterwards unless E2E_TEARDOWN=1.

All sensors must already be running before the run (`fncli start-sensor --group all`); the run does not start them.
"""

import json

import pytest

from fednode.cli.cmds.common import DagsterConfig, build_backend_api
from fednode.cli.cmds.node_project import project_healthcheck_command
from fednode.cli.cmds.secret import delete_gitea_token_command, verify_git_secret_command
from fednode.cli.cmds.sensor import (
    DELIVERY_RETRY_SENSOR,
    DELIVERY_SENSOR,
    sensor_status_command,
    start_sensor_command,
    stop_sensor_command,
)
from fednode.cli.cmds.state import global_set_command, resource_set_command, secret_set_command
from fednode.clients.dagster.client import DagsterClient
from fednode.tests.e2e.conftest import (
    DELIVERED_STEPS,
    QUIET_SENSORS,
    QUIET_TICKS,
    SECOND_PROJECT,
    SETUP_STEPS,
    STEP_TIMEOUT,
    TASK_TIMEOUT,
    TEARDOWN_STEPS,
    apply_second_project,
    commit_file,
    counts,
    create_branch,
    create_pr,
    delete_second_projects,
    drained,
    grew_by_one,
    logger,
    merge_pr,
    merge_pr_with_task,
    merge_watched_pr,
    patch_project,
    pr_of,
    quiet_wait,
    record_counts,
    record_stored,
    result_with,
    results_of,
    rotate_trigger_secret,
    set_spec,
    stored_without_a_trigger,
    summary,
    task_has_status,
    tasks_finished,
    trigger_resource,
    wait_for_sensor,
    yielded_with_task,
)

pytestmark = [pytest.mark.e2e, pytest.mark.e2e_failure_long, pytest.mark.usefixtures("final_teardown")]


@pytest.fixture(scope="module")
def flow():
    """What the steps hand on to each other: PR numbers and branches by scenario, counts taken before a change."""
    return {}


# --- Preflight: the admin login the revoke tests need -----------------------------------------


@pytest.mark.parametrize("login", ["as_admin", "as_revoker"])
def test_admin_login(fncli, login):
    """Switching records on and off (the first Keycloak user) and revoking (fn-operator) need their own logins: log in
    as each once, here, so a bad login fails with its cause."""
    try:
        with getattr(fncli, login)():
            build_backend_api(fncli.config).session.access_token
    except Exception as error:
        pytest.fail(f"{login} login failed: check its Keycloak user and Secret ({type(error).__name__}: {error})")


# --- Setup: a fresh project and the sensors running -------------------------------------------


def test_teardown_leftover_second_project(fncli):
    """A run that died mid-test leaves the second project behind, and creating it again fails with "already exists"."""
    if fncli.backend_api.find_project(SECOND_PROJECT) is not None:
        delete_second_projects(fncli)


@pytest.mark.parametrize("step", TEARDOWN_STEPS)
def test_teardown_leftovers(fncli, step):
    step(fncli)


@pytest.mark.parametrize("step", SETUP_STEPS)
def test_setup(fncli, step):
    step(fncli)


def test_verify_project_after_setup(fncli):
    fncli.run("verify-project", *fncli.step_args)


def test_project_starts_empty(fncli):
    snapshot = fncli.snapshot()
    assert counts(snapshot) == (0, 0), f"expected a project with no PRs or tasks\n{summary(snapshot)}"
    assert trigger_resource(snapshot)["active"] is True


# --- a second project on the same repository ---------------------------------------------


def test_second_project_wait_for_tasks_to_finish(fncli):
    fncli.wait_for_state("no task in flight", TASK_TIMEOUT, tasks_finished)


def test_second_project_record_counts(fncli, flow):
    record_counts(fncli, flow, "second_project_before")


def test_second_project_second_project_setup(fncli):
    apply_second_project(fncli, SECOND_PROJECT)


def test_second_project_create_branch(fncli, flow):
    create_branch(fncli, flow, "second_project")


def test_second_project_commit_file(fncli, flow):
    commit_file(fncli, flow, "second_project", "watched")


def test_second_project_create_pr(fncli, flow):
    create_pr(fncli, flow, "second_project", "watched")


def test_second_project_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "second_project")


def test_second_project_both_projects_get_a_task(fncli, flow):
    flow["second_project_task_one"] = fncli.wait_for_state("the test project's task", STEP_TIMEOUT, yielded_with_task(flow, "second_project"))["task_id"]
    flow["second_project_task_two"] = fncli.wait_for_state(
        f"{SECOND_PROJECT}'s task", STEP_TIMEOUT, yielded_with_task(flow, "second_project"), project=SECOND_PROJECT
    )["task_id"]
    assert flow["second_project_task_one"] != flow["second_project_task_two"], "both projects share one task for the same PR"


def test_second_project_revoke_second_projects_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="trigger", revoked="true", project=SECOND_PROJECT, expect=200)


def test_second_project_wait_for_tasks_to_finish_again(fncli):
    for project in (None, SECOND_PROJECT):
        fncli.wait_for_state("no task in flight", TASK_TIMEOUT, tasks_finished, project=project)


def test_second_project_record_both_counts(fncli, flow):
    record_counts(fncli, flow, "second_project_variant_before")
    flow["second_project_variant_two_before"] = counts(fncli.snapshot(SECOND_PROJECT))


def test_second_project_create_branch_two(fncli, flow):
    create_branch(fncli, flow, "second_project_variant")


def test_second_project_commit_file_two(fncli, flow):
    commit_file(fncli, flow, "second_project_variant", "watched")


def test_second_project_create_pr_two(fncli, flow):
    create_pr(fncli, flow, "second_project_variant", "watched")


def test_second_project_merge_pr_two(fncli, flow):
    merge_pr(fncli, flow, "second_project_variant")


def test_second_project_only_the_test_project_gets_the_next_pr(fncli, flow):
    fncli.wait_for_state("the test project's next PR with a task (+1 each)", STEP_TIMEOUT, grew_by_one(flow, "second_project_variant_before"))
    quiet_wait(QUIET_TICKS)
    two = counts(fncli.snapshot(SECOND_PROJECT))
    assert two == flow["second_project_variant_two_before"], f"{SECOND_PROJECT} got something through its revoked resource: {two}"


def test_second_project_wait_for_tasks_to_finish_before_teardown(fncli):
    for project in (None, SECOND_PROJECT):
        fncli.wait_for_state("no task in flight and every result settled", TASK_TIMEOUT, drained, project=project)


def test_second_project_second_project_teardown(fncli):
    delete_second_projects(fncli)


# --- a lost token fails clearly, then recovers -------------------------------------------


def test_lost_token_wait_for_tasks_to_finish(fncli):
    # Lets the tasks of the earlier scenarios settle before the counts are taken
    fncli.wait_for_state("no task in flight", TASK_TIMEOUT, tasks_finished)


def test_lost_token_delete_trigger_token(fncli):
    fncli.call(delete_gitea_token_command, entity="trigger")


def test_lost_token_record_counts(fncli, flow):
    record_counts(fncli, flow, "lost_token_before")

def test_lost_token_create_branch(fncli, flow):
    create_branch(fncli, flow, "lost_token")


def test_lost_token_commit_file(fncli, flow):
    commit_file(fncli, flow, "lost_token", "watched")


def test_lost_token_create_pr(fncli, flow):
    create_pr(fncli, flow, "lost_token", "watched")


def test_lost_token_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "lost_token")


def test_lost_token_nothing_ingested_without_token(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["lost_token_before"], "trigger token deleted")


def test_lost_token_ingest_shows_an_auth_error(fncli):
    """The ingest sensor fails its tick naming the repository, rather than silently skipping or crashing. The other
    sensors kept ticking: the quiet wait above only returns when ingest, evaluate and launcher all ticked."""
    fncli.call(sensor_status_command)
    ticks = DagsterClient(DagsterConfig().dagster_url).get_sensor_ticks("git_pull_request_ingest_sensor", QUIET_TICKS + 2)
    def error_text(error: dict) -> str:
        """The tick's error is a wrapper (SensorExecutionError): the sensor's own message is in its stack and causes."""
        causes = " ".join(error_text(cause) for cause in error.get("causes") or [])
        return " ".join([error.get("message") or "", " ".join(error.get("stack") or []), causes])

    texts = [error_text(tick["error"]) for tick in ticks if tick["status"] == "FAILURE" and tick["error"]]
    logger.info(f"ingest ticks after token deletion: {[tick['status'] for tick in ticks]}; errors: {[t[:200] for t in texts[:2]]}")
    assert any("Ingest failed" in text for text in texts), f"no ingest tick failed with the token deleted: {ticks}"


def test_lost_token_healthcheck_fails(fncli):
    assert fncli.exit_code(project_healthcheck_command) != 0, "project-healthcheck exited 0 with the trigger token deleted"


def test_lost_token_rotate_git_secret(fncli):
    rotate_trigger_secret(fncli)


def test_lost_token_verify_git_secret(fncli):
    fncli.call(verify_git_secret_command, entity="trigger")


def test_lost_token_pr_processed_after_recovery(fncli, flow):
    fncli.wait_for_state("the missed PR with a trigger and a task (+1 each)", STEP_TIMEOUT, grew_by_one(flow, "lost_token_before"))


def test_lost_token_healthcheck_ok_again(fncli):
    fncli.call(project_healthcheck_command)


# --- a failing task stays failed ---------------------------------------------------------


def test_failing_task_create_branch(fncli, flow):
    create_branch(fncli, flow, "failing_task")


def test_failing_task_commit_file(fncli, flow):
    commit_file(fncli, flow, "failing_task", "failing")  # a valid spec whose task exits non-zero


def test_failing_task_create_pr(fncli, flow):
    create_pr(fncli, flow, "failing_task", "failing")


def test_failing_task_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "failing_task")


def test_failing_task_pr_yielded(fncli, flow):
    def yielded(snapshot):
        pr = pr_of(snapshot, flow, "failing_task")
        return pr if pr and pr["state"] == "YIELDED" and pr["task_id"] else None

    flow["failing_task"] = fncli.wait_for_state(f"PR #{flow['failing_task_pr']} YIELDED with a task_id", STEP_TIMEOUT, yielded)["task_id"]


def test_failing_task_task_failed(fncli, flow):
    def failed(snapshot):
        return next((t for t in snapshot["tasks"] if t["id"] == flow["failing_task"] and t["status"] == "FAILED"), None)

    fncli.wait_for_state(f"task {flow['failing_task']} FAILED", TASK_TIMEOUT, failed)


def test_failing_task_no_result_and_stays_failed(fncli, flow):
    quiet_wait(ticks=12)
    snapshot = fncli.snapshot()
    task = next(t for t in snapshot["tasks"] if t["id"] == flow["failing_task"])
    assert task["status"] == "FAILED", f"the task left FAILED\n{summary(snapshot)}"
    assert not [r for r in snapshot["results"] if r["task_id"] == flow["failing_task"]], f"a failed task has a result\n{summary(snapshot)}"


# --- a PR merged while the project is disabled gets a task when it is enabled with backfill ----


def test_backfill_wait_for_tasks_to_finish(fncli):
    # The group counts tasks: the tasks and results of the earlier groups must be done, or they would show up as new
    fncli.wait_for_state("no task in flight and every result settled", TASK_TIMEOUT, drained)


def test_backfill_record_counts(fncli, flow):
    record_stored(fncli, flow, "backfill_before")


def test_backfill_disable_project():
    """Through the Project custom resource: nexus-api refuses the change through the API (ADR 0032)"""
    patch_project(set_spec("enabled", False))


def test_backfill_project_is_disabled(fncli):
    fncli.wait_for_state("the project disabled", STEP_TIMEOUT, lambda s: s["project"]["enabled"] is False)


def test_backfill_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "backfill")


def test_backfill_pr_stored_without_a_task(fncli, flow):
    fncli.wait_for_state("the PR stored, with no task", STEP_TIMEOUT, stored_without_a_trigger(flow, "backfill_before"))


def test_backfill_enable_project_with_backfill():
    patch_project(set_spec("enabled", True), set_spec("backfill", True))


def test_backfill_pr_gets_its_task(fncli, flow):
    prs, tasks = flow["backfill_before"]
    fncli.wait_for_state("the stored PR with a task (+1 each)", TASK_TIMEOUT, lambda s: counts(s) == (prs + 1, tasks + 1))


def test_backfill_task_finishes(fncli):
    fncli.wait_for_state("no task in flight", TASK_TIMEOUT, tasks_finished)


def test_backfill_dropped_from_the_spec():
    """Left in, the next enable would backfill too"""
    patch_project({"op": "remove", "path": "/spec/backfill"})


# --- work in flight: a results resource switched off before delivery is held FAILED, delivered once the resource is on ----------------


def test_switched_off_results_resource_wait_for_tasks_to_finish(fncli):
    fncli.wait_for_state("no task in flight and every result settled", TASK_TIMEOUT, drained)


def test_switched_off_results_resource_switch_off_resource():
    patch_project(set_spec("repositories/results/enabled", False))


def test_switched_off_results_resource_inactive(fncli):
    fncli.wait_for_state("the results resource inactive", STEP_TIMEOUT, lambda s: s["results_resources"][0]["active"] is False)


def test_switched_off_results_resource_merge_pr(fncli, flow):
    """A switched off results resource does not stop the task: it launches and runs."""
    merge_pr_with_task(fncli, flow, "switched_off_results_resource")


def test_switched_off_results_resource_task_succeeds(fncli, flow):
    fncli.wait_for_state("the task SUCCESS", TASK_TIMEOUT, task_has_status(flow, "switched_off_results_resource_task", "SUCCESS"))


def test_switched_off_results_resource_result_is_held_failed(fncli, flow):
    """Recorded by the backend at step UNKNOWN, state FAILED ("results resource switched off"): not final, nothing pushed."""
    fncli.wait_for_state("the result FAILED, held", TASK_TIMEOUT, result_with(flow, "switched_off_results_resource_task", "UNKNOWN", "FAILED"))


def test_switched_off_results_resource_not_delivered_while_off(fncli, flow):
    """The retry sensor lists only the results whose resource is active, so the result stays held."""
    quiet_wait(QUIET_TICKS, [*QUIET_SENSORS, DELIVERY_RETRY_SENSOR])
    snapshot = fncli.snapshot()
    results = results_of(snapshot, flow["switched_off_results_resource_task"])
    assert [(r["step"], r["state"]) for r in results] == [("UNKNOWN", "FAILED")], f"unexpected results\n{json.dumps(summary(snapshot), indent=2)}"


def test_switched_off_results_resource_switch_off_secret(fncli):
    """Switching the results Secret off switches its repository off too: the result stays held once the resource is on."""
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="results", enabled="false", expect=200)


def test_switched_off_results_resource_switch_on_resource():
    patch_project(set_spec("repositories/results/enabled", True))


def test_switched_off_results_resource_held_while_secret_off(fncli, flow):
    fncli.wait_for_state("the results repository switched off by its Secret", STEP_TIMEOUT,
                         lambda s: s["results_resources"][0]["global_enabled"] is False)
    quiet_wait(QUIET_TICKS, [*QUIET_SENSORS, DELIVERY_RETRY_SENSOR])
    snapshot = fncli.snapshot()
    results = results_of(snapshot, flow["switched_off_results_resource_task"])
    assert [(r["step"], r["state"]) for r in results] == [("UNKNOWN", "FAILED")], f"delivered with the Secret off\n{json.dumps(summary(snapshot), indent=2)}"


def test_switched_off_results_resource_switch_on_secret_and_repository(fncli):
    """Switching the Secret on changes only the Secret: the repository is switched on by itself."""
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="results", enabled="true", expect=200)
        fncli.call(global_set_command, kind="results", enabled="true", expect=200)


def test_switched_off_results_resource_retry_sensor_delivers(fncli, flow):
    def delivered(snapshot):
        return next(
            (r for r in results_of(snapshot, flow["switched_off_results_resource_task"]) if r["state"] == "DELIVERED" and r["step"] in DELIVERED_STEPS), None
        )

    result = fncli.wait_for_state("the held result DELIVERED by the retry sensor", TASK_TIMEOUT, delivered)
    assert result["number"] and result["url"], f"delivered without a results PR: {result}"


# --- tasks held PENDING (the launcher stopped) fail at launch when what they use is withdrawn or changed ----------------
# One hold per case: a task is made while the launcher is stopped, the change is made, the launcher started (the task
# fails at once, nothing runs) and stopped again. NodeAdmin switches records and sensors; fn-operator revokes.

LAUNCHER = "task_launcher_sensor"
DATASET = "dev-dataset"


def stop_sensor(fncli, name):
    with fncli.as_admin():
        fncli.call(stop_sensor_command, name=name)
    wait_for_sensor(name, "STOPPED")


def start_sensor(fncli, name):
    with fncli.as_admin():
        fncli.call(start_sensor_command, name=name)
    wait_for_sensor(name, "RUNNING")


def dataset_resource(snapshot):
    return snapshot["dataset_resources"][0]


def merge_pr_pending(fncli, flow, key):
    """A watched PR merged and its task created, which stays PENDING while the launcher is stopped."""
    merge_pr_with_task(fncli, flow, key)
    task = next(t for t in fncli.snapshot()["tasks"] if t["id"] == flow[f"{key}_task"])
    assert task["status"] == "PENDING", f"the task left PENDING with the launcher stopped: {task}"


def fails_at_launch(fncli, flow, key, cause_start):
    """The launcher started: the held task FAILED with that cause and no result; the launcher stopped again."""
    start_sensor(fncli, LAUNCHER)
    task = fncli.wait_for_state("the held task FAILED at launch", STEP_TIMEOUT, task_has_status(flow, f"{key}_task", "FAILED"))
    assert (task["state_cause"] or "").startswith(cause_start), f"unexpected cause: {task}"
    assert DATASET in task["state_cause"] or cause_start.startswith("task configuration"), f"the cause does not name {DATASET}: {task}"
    assert not results_of(fncli.snapshot(), flow[f"{key}_task"]), "a task that failed at launch has a result"
    stop_sensor(fncli, LAUNCHER)


def test_held_launch_wait_for_tasks_to_finish(fncli):
    fncli.wait_for_state("no task in flight and every result settled", TASK_TIMEOUT, drained)


def test_held_launch_stop_launcher(fncli):
    stop_sensor(fncli, LAUNCHER)


def test_held_launch_revoked_dataset_merge_pr(fncli, flow):
    merge_pr_pending(fncli, flow, "revoked_dataset")


def test_held_launch_revoked_dataset_revoke_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="dataset", revoked="true", expect=200)


def test_held_launch_revoked_dataset_task_fails(fncli, flow):
    fails_at_launch(fncli, flow, "revoked_dataset", "revoked: ")


def test_held_launch_revoked_dataset_restore_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="dataset", revoked="false", expect=200)
    fncli.wait_for_state("the dataset resource active", STEP_TIMEOUT, lambda s: dataset_resource(s)["active"] is True)


def test_held_launch_global_dataset_off_merge_pr(fncli, flow):
    merge_pr_pending(fncli, flow, "global_dataset_off")


def test_held_launch_global_dataset_off_switch_off(fncli):
    with fncli.as_admin():
        fncli.call(global_set_command, kind="dataset", enabled="false", expect=200)


def test_held_launch_global_dataset_off_task_fails(fncli, flow):
    fails_at_launch(fncli, flow, "global_dataset_off", f"Dataset {DATASET} is not active")


def test_held_launch_global_dataset_off_switch_on(fncli):
    with fncli.as_admin():
        fncli.call(global_set_command, kind="dataset", enabled="true", expect=200)
    fncli.wait_for_state("the dataset resource active", STEP_TIMEOUT, lambda s: dataset_resource(s)["active"] is True)


def test_held_launch_dataset_secret_off_merge_pr(fncli, flow):
    merge_pr_pending(fncli, flow, "dataset_secret_off")


def test_held_launch_dataset_secret_off_switch_off(fncli):
    """Switching the dataset's Secret off switches the dataset off, and the dataset cannot be switched on while it is."""
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="dataset", enabled="false", expect=200)
        fncli.call(global_set_command, kind="dataset", enabled="true", expect=409)


def test_held_launch_dataset_secret_off_task_fails(fncli, flow):
    fails_at_launch(fncli, flow, "dataset_secret_off", f"Dataset {DATASET} is not active")


def test_held_launch_dataset_secret_off_switch_on(fncli):
    """The Secret on changes only the Secret: the dataset is switched on by itself."""
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="dataset", enabled="true", expect=200)
        assert dataset_resource(fncli.snapshot())["active"] is False, "the dataset came back on with its Secret"
        fncli.call(global_set_command, kind="dataset", enabled="true", expect=200)
    fncli.wait_for_state("the dataset resource active", STEP_TIMEOUT, lambda s: dataset_resource(s)["active"] is True)


def test_held_launch_target_dir_merge_pr(fncli, flow):
    merge_pr_pending(fncli, flow, "target_dir")


def test_held_launch_target_dir_change():
    """Through the Project custom resource (under Flux a deployment PR): the task is pinned to the old target_dir (ADR 0024)."""
    patch_project(set_spec("repositories/results/targetDir", "results-moved/"))


def test_held_launch_target_dir_task_fails(fncli, flow):
    fails_at_launch(fncli, flow, "target_dir", "task configuration changed since the task was created: ")


def test_held_launch_target_dir_restore():
    patch_project(set_spec("repositories/results/targetDir", "results/"))


# --- a result held before delivery (the delivery sensor stopped) is REVOKED when its results resource is revoked -----


def test_revoked_results_stop_delivery(fncli):
    stop_sensor(fncli, DELIVERY_SENSOR)


def test_revoked_results_start_launcher(fncli):
    start_sensor(fncli, LAUNCHER)


def test_revoked_results_merge_pr(fncli, flow):
    merge_pr_with_task(fncli, flow, "revoked_results")


def test_revoked_results_task_succeeds(fncli, flow):
    fncli.wait_for_state("the task SUCCESS", TASK_TIMEOUT, task_has_status(flow, "revoked_results_task", "SUCCESS"))
    assert not results_of(fncli.snapshot(), flow["revoked_results_task"]), "a result was recorded with the delivery sensor stopped"


def test_revoked_results_revoke_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="results", revoked="true", expect=200)


def test_revoked_results_start_delivery(fncli):
    start_sensor(fncli, DELIVERY_SENSOR)


def test_revoked_results_result_revoked(fncli, flow):
    """The backend records the delivery as REVOKED (final): nothing is pushed."""
    fncli.wait_for_state("the result REVOKED", STEP_TIMEOUT, result_with(flow, "revoked_results_task", "REVOKED", "FAILED"))


def test_revoked_results_restore_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="results", revoked="false", expect=200)
    fncli.wait_for_state("the results resource active", STEP_TIMEOUT, lambda s: s["results_resources"][0]["active"] is True)


def test_revoked_results_nothing_delivered_after_restore(fncli, flow):
    quiet_wait(QUIET_TICKS, [*QUIET_SENSORS, DELIVERY_SENSOR, DELIVERY_RETRY_SENSOR])
    snapshot = fncli.snapshot()
    results = results_of(snapshot, flow["revoked_results_task"])
    assert [(r["step"], r["state"], r["number"]) for r in results] == [("REVOKED", "FAILED", None)], (
        f"the revoked result moved on after the restore\n{json.dumps(summary(snapshot), indent=2)}"
    )
