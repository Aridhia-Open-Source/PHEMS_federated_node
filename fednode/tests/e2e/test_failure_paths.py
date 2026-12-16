"""
The quick failure paths of the GlobalResource flow. Same style as the happy path: one test per fncli command or expected state,
in order, on one project, stopping at the first failure with the last snapshot. Each group of tests leaves the project as
the next expects it: resources active, tokens restored, everything switched back on.

None of the groups waits for a task to run: they are commands, states and "nothing happens" checks. It starts with an invalid
spec, a pull request outside the watched directory and a revoked trigger resource. Then come the groups that switch something off
or withdraw it: a revoked project, a trigger resource switched off, a GlobalResource (the trigger repository) switched off or
revoked, and a Secret switched off. In each of them a pull request is merged while something is off, and none of them may get
a task. Switching it back on skips the gap, so the pull request still gets no task. The rules are in
../../../docs/architecture/revoke-and-enabled.md. The last group fires concurrent token requests at the trigger repository:
nexus-api keeps one git session per repository and signs in under its lock, so they all get one token Gitea accepts.
The GlobalResource switched off through the API stays off across two operator resyncs (runtime state is not config).

Then three groups without pull requests: who may do what against the real Keycloak (a refresh token is no bearer, the
pipeline routes take System and refuse NodeAdmin with 409); under Flux, a kubectl edit of the Project is put back by Flux (and nexus-api synced with the site);
and the sensor settings, last because it stops the launcher: no row runs the sensor at the chart default, a new setting
needs a value (422), a Setting resource switches the launcher off, NodeAdmin may change that setting (200) and the
operator's next apply (its restart) puts the GitOps value back, and removing the Setting deletes the row.

The groups where a task runs to the end or a result is delivered (a second project, a lost token and its recovery, a failing
task, enabling a project with backfill, a results resource switched off before delivery) are in test_failure_paths_long.py, run
with `--e2e failure_long`.

Not covered by any e2e suite for now: sensors stopped while a pull request is merged (the reconcile sensor is
expected to make up for sensors being down). Only the nexus-api and Dagster unit tests cover revoking a result that is already
held, and retrying tasks is not covered (on hold until after beta). These behaviours are therefore not checked end to end (the
rules are in revoke-and-enabled.md, "May a waiting task launch?" and "May a finished task's result be delivered?"):
- restarting the ingest sensor does not duplicate pull requests or tasks, also after a trigger resource was revoked and un-revoked;
- a task whose results resource's target_dir changes before it launches fails, and its cause names the change
  (the pinned configuration changed);
- sensors that were all stopped while a pull request was merged catch up when started: the pull request gets one trigger
  and one task, and no task stays PENDING;
- a results resource revoked after the task succeeded and before its delivery: the result is REVOKED and FAILED, never
  delivered, and un-revoking the resource delivers nothing;
- a results resource's target_dir changed after the task succeeded and before its delivery: the result is STALE and FAILED, never
  delivered, and restoring the target_dir delivers nothing;
- a dataset resource revoked while the task is PENDING: the task fails at launch with a cause that starts "revoked: " and names
  the dataset, and has no result;
- a global dataset switched off while the task is PENDING: the task fails at launch with a cause saying the dataset is not
  active and naming it, and has no result.

The "nothing happens" checks wait a few sensor ticks (5 ticks of the cluster's sensor interval; E2E_FAST_SENSORS=1 sets it to 1 s for the run). The project is cleared at the start of the run, and kept
afterwards unless E2E_TEARDOWN=1.

All sensors must already be running before the run (`fncli start-sensor --group all`); the run does not start them.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import requests
from requests import HTTPError

from fednode.cli import node_config
from fednode.cli.backend import FncliBackendAPI

from fednode.cli.cmds.common import build_backend_api, build_gitea_api
from fednode.cli.cmds.repository import init_gitea_repo
from fednode.cli.cmds.secret import verify_gitea_accepts_bearer_token
from fednode.cli.cmds.sensor import stop_sensor_command
from fednode.cli.cmds.state import (
    global_set_command,
    resource_set_command,
    project_set_command,
    secret_set_command,
)
from fednode.tests.e2e.conftest import (
    FLUX,
    QUIET_TICKS,
    SECOND_PROJECT,
    SETUP_STEPS,
    STEP_TIMEOUT,
    SYNC_TIMEOUT,
    TEARDOWN_STEPS,
    apply_setting,
    assert_no_new_task,
    commit_file,
    counts,
    create_branch,
    create_pr,
    delete_second_projects,
    flux_reconcile_deployment,
    logger,
    merge_pr,
    merge_watched_pr,
    operator_sync_interval,
    patch_project,
    pr_of,
    project_resources,
    pull_requests,
    quiet_wait,
    record_counts,
    record_stored,
    restart_operator,
    set_spec,
    stored_without_a_trigger,
    summary,
    trigger_resource,
    wait_for,
    wait_for_sensor,
)
from fednode.cli.k8s import get_k8s_secret, get_node_config, patch_node_config
from fednode.http import BackendSession

RESYNC_MARGIN = 15  # seconds past two operator resyncs before checking nothing was put back

pytestmark = [pytest.mark.e2e, pytest.mark.e2e_failure, pytest.mark.usefixtures("final_teardown")]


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


# --- an invalid spec is rejected, no task -------------------------------------------------


def test_invalid_spec_record_counts(fncli, flow):
    record_counts(fncli, flow, "invalid_spec_before")

def test_invalid_spec_create_branch(fncli, flow):
    create_branch(fncli, flow, "invalid_spec")


def test_invalid_spec_commit_file(fncli, flow):
    commit_file(fncli, flow, "invalid_spec", "invalid")


def test_invalid_spec_create_pr(fncli, flow):
    create_pr(fncli, flow, "invalid_spec", "invalid")


def test_invalid_spec_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "invalid_spec")


def test_invalid_spec_pr_rejected(fncli, flow):
    def rejected(snapshot):
        pr = pr_of(snapshot, flow, "invalid_spec")
        return pr if pr and pr["state"] == "REJECTED" else None

    flow["invalid_spec_rejected"] = fncli.wait_for_state(f"PR #{flow['invalid_spec_pr']} REJECTED", STEP_TIMEOUT, rejected)


def test_invalid_spec_rejection_has_cause_and_no_task(flow):
    pr = flow["invalid_spec_rejected"]
    assert pr["state_cause"], f"REJECTED without a state_cause: {pr}"
    assert pr["task_id"] is None, f"a rejected PR has a task: {pr}"


def test_invalid_spec_no_task_created(fncli, flow):
    prs, tasks = flow["invalid_spec_before"]
    snapshot = fncli.snapshot()
    assert len(snapshot["tasks"]) == tasks, f"the task count grew\n{summary(snapshot)}"
    assert len(pull_requests(snapshot)) == prs + 1


# --- a PR outside the watched directory creates no trigger ---------------------------------


def test_unwatched_pr_record_counts(fncli, flow):
    record_counts(fncli, flow, "unwatched_pr_before")

def test_unwatched_pr_create_branch(fncli, flow):
    create_branch(fncli, flow, "unwatched_pr")


def test_unwatched_pr_commit_file(fncli, flow):
    commit_file(fncli, flow, "unwatched_pr", "unwatched")


def test_unwatched_pr_create_pr(fncli, flow):
    create_pr(fncli, flow, "unwatched_pr", "unwatched")


def test_unwatched_pr_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "unwatched_pr")


def test_unwatched_pr_nothing_created(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["unwatched_pr_before"], "unwatched PR")


# --- a PR merged while the resource is revoked never gets a trigger -------------------------------


def test_revoked_resource_record_counts(fncli, flow):
    record_counts(fncli, flow, "revoked_resource_before")


def test_revoked_resource_revoke_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="trigger", revoked="true", expect=200)


def test_revoked_resource_inactive(fncli):
    fncli.wait_for_state("the trigger resource inactive", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is False)

def test_revoked_resource_create_branch(fncli, flow):
    create_branch(fncli, flow, "revoked_resource")


def test_revoked_resource_commit_file(fncli, flow):
    commit_file(fncli, flow, "revoked_resource", "watched")


def test_revoked_resource_create_pr(fncli, flow):
    create_pr(fncli, flow, "revoked_resource", "watched")


def test_revoked_resource_merge_pr(fncli, flow):
    merge_pr(fncli, flow, "revoked_resource")


def test_revoked_resource_nothing_ingested_while_revoked(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["revoked_resource_before"], "revoked resource")


def test_revoked_resource_unrevoke_resource(fncli):
    with fncli.as_revoker():
        fncli.call(resource_set_command, kind="trigger", revoked="false", expect=200)


def test_revoked_resource_missed_pr_not_replayed(fncli, flow):
    """Un-revoking moves the resource's cursor to now: the PR merged while revoked is stored but gets no trigger."""
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["revoked_resource_before"], "PR merged while the resource was revoked, after un-revoking")


# --- a PR merged while the project is revoked is stored and gets no task --------------------


def test_revoked_project_record_counts(fncli, flow):
    record_stored(fncli, flow, "revoked_project_before")


def test_revoked_project_revoke_project(fncli):
    with fncli.as_revoker():
        fncli.call(project_set_command, revoked="true", expect=200)


def test_revoked_project_is_revoked(fncli):
    fncli.wait_for_state("the project revoked", STEP_TIMEOUT, lambda s: s["project"]["revoked"] is True)


def test_revoked_project_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "revoked_project")


def test_revoked_project_pr_stored_without_a_task(fncli, flow):
    fncli.wait_for_state("the PR stored, with no task", STEP_TIMEOUT, stored_without_a_trigger(flow, "revoked_project_before"))
    assert_no_new_task(fncli, flow, "revoked_project_before", "revoked project")


def test_revoked_project_restore_project(fncli):
    with fncli.as_revoker():
        fncli.call(project_set_command, revoked="false", expect=200)


def test_revoked_project_missed_pr_not_replayed(fncli, flow):
    """Restoring the project skips the gap: the PR merged while it was revoked still has no task."""
    assert_no_new_task(fncli, flow, "revoked_project_before", "PR merged while the project was revoked, after restoring it")


# --- a PR merged while the trigger resource is switched off gets no task ----------------------------


def test_disabled_resource_record_counts(fncli, flow):
    record_counts(fncli, flow, "disabled_resource_before")


def test_disabled_resource_switch_off_resource():
    """Through the Project custom resource: nexus-api refuses the change through the API (ADR 0032)"""
    patch_project(set_spec("repositories/triggers/0/enabled", False))


def test_disabled_resource_inactive(fncli):
    fncli.wait_for_state("the trigger resource inactive", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is False)


def test_disabled_resource_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "disabled_resource")


def test_disabled_resource_nothing_ingested_while_off(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["disabled_resource_before"], "trigger resource switched off")


def test_disabled_resource_switch_on_resource():
    patch_project(set_spec("repositories/triggers/0/enabled", True))


def test_disabled_resource_missed_pr_not_replayed(fncli, flow):
    assert_no_new_task(fncli, flow, "disabled_resource_before", "PR merged while the trigger resource was off, after switching it on")


# --- a PR merged while the GlobalResource is switched off gets no task ------------------------


def test_disabled_global_record_counts(fncli, flow):
    record_counts(fncli, flow, "disabled_global_before")


def test_disabled_global_switch_off_global(fncli, flow):
    with fncli.as_admin():
        fncli.call(global_set_command, kind="trigger", enabled="false", expect=200)
    flow["disabled_global_off_at"] = time.monotonic()


def test_disabled_global_resource_inactive(fncli):
    fncli.wait_for_state("the trigger resource inactive", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is False)


def test_disabled_global_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "disabled_global")


def test_disabled_global_nothing_ingested_while_off(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["disabled_global_before"], "GlobalResource switched off")


def test_disabled_global_still_off_after_operator_resyncs(fncli, flow):
    """Runtime state stays editable: the switch made through the API outlasts two resyncs of the operator (its timer,
    on NodeSecrets, ADR 0032), which never puts a record's enabled back."""
    left = 2 * operator_sync_interval() + RESYNC_MARGIN - (time.monotonic() - flow["disabled_global_off_at"])
    if left > 0:
        logger.info(f"Waiting {left:.0f}s more for two operator resyncs")
        time.sleep(left)
    repository = fncli.backend_api.find_trigger_repository(fncli.repo_config("trigger").repo_uri)
    assert repository.enabled is False, "the operator switched the GlobalResource back on"
    assert trigger_resource(fncli.snapshot())["active"] is False


def test_disabled_global_switch_on_global(fncli):
    with fncli.as_admin():
        fncli.call(global_set_command, kind="trigger", enabled="true", expect=200)


def test_disabled_global_resource_active_again(fncli):
    fncli.wait_for_state("the trigger resource active", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is True)


def test_disabled_global_missed_pr_not_replayed(fncli, flow):
    """Catching up stores the PR merged while the GlobalResource was off, and it gets no task."""
    assert_no_new_task(fncli, flow, "disabled_global_before", "PR merged while the GlobalResource was off, after switching it on")


# --- a PR merged while the GlobalResource is revoked gets no task -----------------------------


def test_revoked_global_record_counts(fncli, flow):
    record_counts(fncli, flow, "revoked_global_before")


def test_revoked_global_revoke_global(fncli):
    with fncli.as_revoker():
        fncli.call(global_set_command, kind="trigger", revoked="true", expect=200)


def test_revoked_global_resource_inactive(fncli):
    fncli.wait_for_state("the trigger resource inactive", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is False)


def test_revoked_global_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "revoked_global")


def test_revoked_global_nothing_ingested_while_revoked(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["revoked_global_before"], "GlobalResource revoked")


def test_revoked_global_restore_global(fncli):
    with fncli.as_revoker():
        fncli.call(global_set_command, kind="trigger", revoked="false", expect=200)


def test_revoked_global_resource_active_again(fncli):
    fncli.wait_for_state("the trigger resource active", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is True)


def test_revoked_global_missed_pr_not_replayed(fncli, flow):
    assert_no_new_task(fncli, flow, "revoked_global_before", "PR merged while the GlobalResource was revoked, after restoring it")


# --- a PR merged while the trigger repository's Secret is switched off gets no task -----------


def test_disabled_secret_record_counts(fncli, flow):
    record_counts(fncli, flow, "disabled_secret_before")


def test_disabled_secret_switch_off_secret(fncli):
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="trigger", enabled="false", expect=200)


def test_disabled_secret_switches_off_the_repository(fncli):
    """Switching a Secret off switches off every repository that uses it."""
    fncli.wait_for_state("the trigger resource inactive", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is False)


def test_disabled_secret_merge_pr(fncli, flow):
    merge_watched_pr(fncli, flow, "disabled_secret")


def test_disabled_secret_nothing_ingested_while_off(fncli, flow):
    quiet_wait(QUIET_TICKS)
    fncli.assert_counts(flow["disabled_secret_before"], "Secret switched off")


def test_disabled_secret_switch_on_secret(fncli):
    with fncli.as_admin():
        fncli.call(secret_set_command, entity="trigger", enabled="true", expect=200)


def test_disabled_secret_repository_stays_off(fncli):
    """Switching the Secret on changes only the Secret: the repository stays off until it is switched on itself."""
    assert trigger_resource(fncli.snapshot())["active"] is False


def test_disabled_secret_switch_on_repository(fncli):
    with fncli.as_admin():
        fncli.call(global_set_command, kind="trigger", enabled="true", expect=200)


def test_disabled_secret_resource_active_again(fncli):
    fncli.wait_for_state("the trigger resource active", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is True)


def test_disabled_secret_missed_pr_not_replayed(fncli, flow):
    assert_no_new_task(fncli, flow, "disabled_secret_before", "PR merged while the Secret was off, after switching it back on")


# --- concurrent token requests refresh the Gitea token without breaking each other ---------------


CONCURRENT_REQUESTS = 10
OAUTH_KEYS = ["CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN"]


def failure_text(error: Exception) -> str:
    return f"{error!r}: {error.response.text}" if isinstance(error, HTTPError) else repr(error)


def assert_gitea_accepts(fncli, *tokens: str):
    config = fncli.repo_config("trigger")
    gitea_repo = init_gitea_repo(config, build_gitea_api(config))
    for token in tokens:
        verify_gitea_accepts_bearer_token(config, token, gitea_repo)


def test_concurrent_refresh_secret_holds_oauth_credentials(fncli, flow):
    """Only a secret with Gitea OAuth credentials has a refresh token: with a static TOKEN the group would prove nothing."""
    flow["refresh_repository"] = fncli.backend_api.find_trigger_repository(fncli.repo_config("trigger").repo_uri)
    secret = flow["refresh_repository"].secret
    for key in OAUTH_KEYS:
        assert get_k8s_secret(secret.key, secret.namespace, key)


def request_concurrently(fncli, repository) -> list:
    """Send CONCURRENT_REQUESTS token requests at once. Every one must succeed."""
    barrier = Barrier(CONCURRENT_REQUESTS)

    def request_token():
        barrier.wait()
        return fncli.backend_api.get_repository_token("trigger", repository.id)

    with ThreadPoolExecutor(CONCURRENT_REQUESTS) as pool:
        futures = [pool.submit(request_token) for _ in range(CONCURRENT_REQUESTS)]
    failures = [failure_text(future.exception()) for future in futures if future.exception()]
    assert not failures, f"{len(failures)} of {CONCURRENT_REQUESTS} concurrent token requests failed: {failures}"
    return [future.result() for future in futures]


def test_concurrent_refresh_all_requests_succeed(fncli, flow):
    """Simultaneous token requests all get the same token: the repository's session signs in once, under its lock."""
    tokens = {answer.token for answer in request_concurrently(fncli, flow["refresh_repository"])}
    assert len(tokens) == 1, f"{len(tokens)} different tokens from {CONCURRENT_REQUESTS} concurrent requests"
    flow["refresh_tokens"] = tokens


def test_concurrent_refresh_gitea_accepts_every_token(fncli, flow):
    assert_gitea_accepts(fncli, *flow["refresh_tokens"])


def test_concurrent_refresh_secret_still_holds_valid_credentials(fncli, flow):
    """The secret keeps its OAuth credentials and caches a token Gitea accepts."""
    secret = flow["refresh_repository"].secret
    for key in OAUTH_KEYS:
        assert get_k8s_secret(secret.key, secret.namespace, key)
    assert_gitea_accepts(fncli, get_k8s_secret(secret.key, secret.namespace, f"CACHED_TOKEN_{flow['refresh_repository'].id}_read"))


# --- who may do what: tokens and the pipeline routes, against the real Keycloak -----------------------------


def api_tokens(fncli, login: tuple[str, str]) -> dict:
    """POST /login as login: {"token", "refresh_token"}"""
    response = requests.post(f"{fncli.context.node.url}/login", data={"username": login[0], "password": login[1]}, timeout=30)
    response.raise_for_status()
    return response.json()


def api_call(fncli, method: str, path: str, token: str, **kwargs) -> requests.Response:
    """One nexus-api request with token as the bearer; the response whatever its status"""
    return requests.request(
        method, f"{fncli.context.node.url}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=30, **kwargs,
    )


def assert_status(response: requests.Response, status: int):
    assert response.status_code == status, f"{response.request.method} {response.url}: {response.status_code} {response.text[:300]}"


def test_access_refresh_token_is_not_a_bearer(fncli):
    """The access token reads the projects; the refresh token of the same login is refused (401)."""
    tokens = api_tokens(fncli, fncli.admin_login)
    assert_status(api_call(fncli, "GET", "/projects", tokens["token"]), 200)
    assert_status(api_call(fncli, "GET", "/projects", tokens["refresh_token"]), 401)


def pipeline_calls(fncli) -> list[tuple[str, str, dict]]:
    """Two routes only System may call (global.system): a trigger repository's git token, and a task's progress (on a
    task that does not exist, so System gets 404 and nothing changes)"""
    repository = fncli.backend_api.find_trigger_repository(fncli.repo_config("trigger").repo_uri)
    project_id = fncli.snapshot()["project"]["id"]
    return [
        ("POST", f"/global/repositories/triggers/{repository.id}/token", {}),
        ("PATCH", f"/projects/{project_id}/tasks/999999", {"status": "RUNNING"}),
    ]


def test_access_pipeline_routes_take_system(fncli):
    token = api_tokens(fncli, fncli.system_login)["token"]
    for (method, path, body), status in zip(pipeline_calls(fncli), [200, 404]):
        assert_status(api_call(fncli, method, path, token, json=body), status)


def test_access_pipeline_routes_refuse_node_admin(fncli):
    """A person never moves the pipeline by hand: NodeAdmin is refused (409, this API's authorization refusal)."""
    token = api_tokens(fncli, fncli.admin_login)["token"]
    for method, path, body in pipeline_calls(fncli):
        assert_status(api_call(fncli, method, path, token, json=body), 409)


# --- under Flux, a kubectl edit of a resource Flux applied lasts until Flux applies the deployment again ------------------


FLUX_ONLY = pytest.mark.skipif(not FLUX, reason="only a Flux deployment has a deployment repository to put the resource back")


@FLUX_ONLY
def test_flux_drift_kubectl_edit(fncli, flow):
    """The edit is accepted (a new generation). Flux applies the deployment every few seconds, so the operator may not see it."""
    project = node_config.of_kind(project_resources(), "Project")[0]["metadata"]
    patched = patch_node_config("projects", project["namespace"], project["name"], [
        {"op": "replace", "path": "/spec/repositories/triggers/0/enabled", "value": False},
    ])
    assert patched["spec"]["repositories"]["triggers"][0]["enabled"] is False
    flow["drift_generation"] = patched["metadata"]["generation"]


@FLUX_ONLY
def test_flux_drift_put_back_by_flux(fncli, flow):
    """Flux applies the deployment again (a newer generation with the deployment's value), the operator syncs it, and the trigger
    resource is active."""
    flux_reconcile_deployment()
    project = node_config.of_kind(project_resources(), "Project")[0]["metadata"]

    def restored():
        resource = get_node_config("projects", project["namespace"], project["name"])
        status, generation = resource.get("status", {}), resource["metadata"]["generation"]
        return (resource["spec"]["repositories"]["triggers"][0]["enabled"] is True and generation > flow["drift_generation"]
                and status.get("synced") and status.get("observedGeneration", 0) >= generation)

    wait_for(restored, SYNC_TIMEOUT, f"Project {project['name']} back to the deployment's spec and synced")
    fncli.wait_for_state("the trigger resource active", STEP_TIMEOUT, lambda s: trigger_resource(s)["active"] is True)


# --- settings switch the sensors: no row is the chart default (on), a Setting resource wins on its next apply --------
# Last in the module: it stops the launcher, which the quiet waits above need running. No PR is merged while it is off.


LAUNCHER = "task_launcher_sensor"
LAUNCHER_SETTING = f"sensor.{LAUNCHER}"


def admin_api(fncli) -> FncliBackendAPI:
    """nexus-api as NodeAdmin, to change settings (its own login: build_backend_api reads the password at each sign-in)"""
    username, password = fncli.admin_login
    return FncliBackendAPI(BackendSession(fncli.context.node.url, username, lambda: password))


def test_settings_stop_launcher_through_the_api(fncli):
    with fncli.as_admin():
        fncli.call(stop_sensor_command, name=LAUNCHER)
    assert admin_api(fncli).get_setting(LAUNCHER_SETTING)["enabled"] is False


def test_settings_no_row_runs_at_the_chart_default(fncli):
    """Deleting the sensor's row puts it back to the chart default: running."""
    admin_api(fncli).delete_setting(LAUNCHER_SETTING)
    wait_for_sensor(LAUNCHER, "RUNNING")
    assert admin_api(fncli).get_setting(LAUNCHER_SETTING) is None


def test_settings_new_setting_needs_a_value(fncli):
    token = api_tokens(fncli, fncli.admin_login)["token"]
    assert_status(api_call(fncli, "PUT", f"/global/settings/{LAUNCHER_SETTING}", token, json={"enabled": False}), 422)
    assert admin_api(fncli).get_setting(LAUNCHER_SETTING) is None


def test_settings_setting_resource_stops_the_launcher(fncli):
    """A Setting resource (under Flux, a deployment PR) creates the row switched off, and the launcher stops."""
    apply_setting(present=True)
    assert admin_api(fncli).get_setting(LAUNCHER_SETTING)["enabled"] is False
    wait_for_sensor(LAUNCHER, "STOPPED")


def test_settings_admin_may_change_an_operator_setting(fncli):
    """No lock on what the operator wrote: NodeAdmin's change is allowed (200)."""
    token = api_tokens(fncli, fncli.admin_login)["token"]
    assert_status(api_call(fncli, "PUT", f"/global/settings/{LAUNCHER_SETTING}", token, json={"enabled": True}), 200)
    assert admin_api(fncli).get_setting(LAUNCHER_SETTING)["enabled"] is True


def test_settings_operator_next_apply_wins(fncli):
    """The operator's next apply (here: its restart, which applies every resource again) puts the GitOps value back."""
    restart_operator()
    wait_for(lambda: admin_api(fncli).get_setting(LAUNCHER_SETTING)["enabled"] is False, SYNC_TIMEOUT,
             f"{LAUNCHER_SETTING} switched off again by the operator")
    wait_for_sensor(LAUNCHER, "STOPPED")


def test_settings_removing_the_setting_restores_the_default(fncli):
    """Removing the Setting (under Flux, a deployment PR) deletes the row; the launcher runs again from the chart default."""
    apply_setting(present=False)
    wait_for(lambda: admin_api(fncli).get_setting(LAUNCHER_SETTING) is None, SYNC_TIMEOUT, f"{LAUNCHER_SETTING} deleted")
    wait_for_sensor(LAUNCHER, "RUNNING")
