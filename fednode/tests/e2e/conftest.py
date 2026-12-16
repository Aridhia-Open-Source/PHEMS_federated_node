"""
Fixtures and helpers for the end-to-end tests. Run against a live dev cluster with `.dev.env` present and the
projects release deployed (`fncli project deploy`: the stand-in dataset logs in with the demo database's role).
The node is bootstrap/examples/context.yaml, the project fn-dev of config/e2e/fn-dev.yaml, whatever
bootstrap/context.yaml says. Its node config is applied with kubectl and synced by the nexus operator (ADR 0032).

With E2E_DEPLOY=flux the node is deployed the way a site deploys it (ADR 0031): `scripts/e2e_flux.sh deploy` starts
Docker Gitea, installs Flux and merges the installation PR of the deployment repository (unless the HelmRelease is already
Ready) and deploys the projects database; the node config is committed to the deployment repository (node-config/e2e) instead of applied with kubectl, with the
repository URIs on Docker Gitea (gitea-bootstrap). Build the images first (`mise run build`):

    E2E_DEPLOY=flux pytest fednode --e2e success -v

    pytest fednode --e2e -v               # all of them: the happy path, the failure paths, the long failure paths
    pytest fednode --e2e success -v       # the happy path only
    pytest fednode --e2e failure -v       # the quick failure paths only
    pytest fednode --e2e failure_long -v  # the long-running failure paths only

The project is cleared at the start of each run and left in place afterwards for inspection; E2E_TEARDOWN=1 also tears it
down at the end. Nothing here runs at import time, so a normal test run
collects and skips these tests without a cluster.
"""

import http.client
import json
import logging
import os
import subprocess
import time
from urllib.parse import urlparse
from contextlib import contextmanager
from pathlib import Path

import click
import pytest
import yaml
from dotenv import find_dotenv, load_dotenv

from fednode.clients.git.uri import repo_path_of
from fednode.cli.cli import cli
from fednode.cli import node_config
from fednode.cli.cmds.common import DagsterConfig, GiteaConfig, NamespaceConfig, ProjectConfig, build_backend_api, build_gitea_api
from fednode.cli.cmds.pr import (
    commit_gitea_file_command,
    create_gitea_branch_command,
    create_gitea_pr_command,
    merge_gitea_pr_command,
    new_branch_name,
)
from fednode.cli.cmds.node_project import project_healthcheck_command
from fednode.cli.cmds.repository import load_repo_config
from fednode.cli.cmds.secret import verify_git_secret_command
from fednode.cli.cmds.state import snapshot
from fednode.cli.context import load_context
from fednode.cli.k8s import (
    ENV_CONFIGMAP,
    get_configmap_value,
    get_k8s_secret,
    get_node_config,
    k8s_secret_version,
    patch_node_config,
    restart_code_server,
    set_configmap_value,
)
from fednode.clients.dagster.client import DagsterClient

logger = logging.getLogger("e2e")

# Each state list runs in the order a state is reached; a poll can miss one in between.
PR_STATES = ["UNKNOWN", "YIELDED"]
TASK_STATUSES = ["PENDING", "QUEUED", "RUNNING", "SUCCESS"]
RESULT_STEPS = ["UNKNOWN", "PUSHED", "OPENED", "MERGED"]
# Values that never lead on to a later state: a wait for a later state fails at once instead of at the timeout
DEAD_ENDS = ["FAILED", "REVOKED", "STALE"]


def reached(order: list[str], value: str, minimum: str) -> bool:
    """Whether value is minimum or later in order. A value outside it (REJECTED, CLOSED) has not reached it; a dead end fails the test."""
    if value in DEAD_ENDS:
        pytest.fail(f"Found {value}, which will never reach {minimum}")
    return value in order and order.index(value) >= order.index(minimum)


# The dev project's node config, its stand-in dataset, the Gitea provider and the second projects on the same
# repositories, on the node of the example context
REPO_ROOT = Path(__file__).parents[3]
CONTEXT_FILE = REPO_ROOT / "bootstrap" / "examples" / "context.yaml"
SOURCE_CONFIG = REPO_ROOT / "config"
# E2E_DEPLOY=flux: the node is installed by Flux from the deployment repository, and the node config is committed there
FLUX = os.environ.get("E2E_DEPLOY") == "flux"
# Under Flux the repositories are on Docker Gitea, which the node reaches as gitea-bootstrap: the suites use a copy of
# config/ with those URIs (render_flux_config), generated and gitignored
CONFIG = REPO_ROOT / ".local" / "e2e-config" if FLUX else SOURCE_CONFIG
CHART_GITEA_URI = "http://gitea.fn.svc:4000"
DOCKER_GITEA_URI = "http://gitea-bootstrap:3000"
DOCKER_GITEA_LOCAL_URL = "http://localhost:4000"
E2E_FLUX = REPO_ROOT / "scripts" / "e2e_flux.sh"
TRIGGER_FILE = REPO_ROOT / "projects" / "demo" / "examples" / "specs" / "demo.json"
GITEA_FILE = CONFIG / "gitea.yaml"
DATASET_FILE = CONFIG / "e2e" / "dev-dataset.yaml"
PROJECT_FILE = CONFIG / "e2e" / "fn-dev.yaml"
SECOND_PROJECTS = ["qa-two", "qa-three"]
ROTATE_TIMEOUT = 180  # the operator sends a changed Secret on its resync timer


def second_project_file(name: str) -> Path:
    return CONFIG / "e2e" / f"{name}.yaml"


def project_resources() -> list[dict]:
    return node_config.load_resources([PROJECT_FILE])


def apply_node(fncli):
    """`fncli gitea setup` of the dev project (Gitea repositories, OAuth-app Secrets), then its node config with the
    provider and the stand-in dataset (kubectl apply, or under Flux a merged deployment PR), and a wait until the operator has
    synced them all."""
    fncli.run("gitea", "setup", "-f", str(GITEA_FILE), "-f", str(PROJECT_FILE), "--context", str(CONTEXT_FILE))
    files = [GITEA_FILE, DATASET_FILE, PROJECT_FILE]
    if FLUX:
        subprocess.run([str(E2E_FLUX), "node-config", *map(str, files)], cwd=REPO_ROOT, check=True)
    else:
        node_config.apply(files)
    node_config.wait_synced(*node_config.file_args(files))


def delete_node(fncli):
    """kubectl delete of the dev project's node config and its stand-in dataset. The Gitea provider stays: the
    demos are on it too. Under Flux, a merged deployment PR removes all of it (Flux prunes it), the provider too, and the wait
    is until it is gone: the operator deletes the provider only once its repositories are gone (a 409 retried each
    minute), and a setup that re-applies it before then leaves it stuck in deletion."""
    if FLUX:
        subprocess.run([str(E2E_FLUX), "node-config"], cwd=REPO_ROOT, check=True)
        node_config.kubectl(
            "wait", "--for=delete", "--timeout=300s", *node_config.file_args([GITEA_FILE, PROJECT_FILE, DATASET_FILE]),
        )
    else:
        node_config.delete([PROJECT_FILE, DATASET_FILE])


SETTING_FILE = CONFIG / "e2e" / "launcher-off.yaml"
FLUX_DEPLOYMENT_KUSTOMIZATION = ["fn-deployment", "-n", "flux-system"]  # scripts/flux_deployment_lib.sh DEPLOYMENT_REPO, FLUX_NS
OPERATOR_DEPLOYMENT = "nexus-operator"


def operator_namespace() -> str:
    return node_config.of_kind(project_resources(), "Project")[0]["metadata"]["namespace"]


def operator_sync_interval() -> float:
    """The operator's resync interval (OPERATOR_SYNC_INTERVAL_SECONDS), as its deployment has it"""
    env_path = '{.spec.template.spec.containers[0].env[?(@.name=="OPERATOR_SYNC_INTERVAL_SECONDS")].value}'
    return float(subprocess.check_output(
        ["kubectl", "get", "deployment", OPERATOR_DEPLOYMENT, "-n", operator_namespace(), "-o", f"jsonpath={env_path}"], text=True,
    ))


def restart_operator():
    """The operator restarted: kopf's resume handler applies every resource again (its next apply)"""
    namespace = operator_namespace()
    node_config.kubectl("rollout", "restart", f"deployment/{OPERATOR_DEPLOYMENT}", "-n", namespace)
    node_config.kubectl("rollout", "status", f"deployment/{OPERATOR_DEPLOYMENT}", "-n", namespace, "--timeout=180s")


def flux_reconcile_deployment():
    """Under Flux: the deployment repository applied again now, instead of at its next interval"""
    subprocess.run(["flux", "reconcile", "kustomization", *FLUX_DEPLOYMENT_KUSTOMIZATION, "--with-source"], check=True)


def apply_setting(present: bool):
    """The launcher-off Setting of SETTING_FILE applied and synced, or deleted and gone. Under Flux a merged deployment PR
    holds the dev project's node config, with the Setting or without it (Flux prunes it)."""
    if FLUX:
        files = [GITEA_FILE, DATASET_FILE, PROJECT_FILE, *([SETTING_FILE] if present else [])]
        subprocess.run([str(E2E_FLUX), "node-config", *map(str, files)], cwd=REPO_ROOT, check=True)
    elif present:
        node_config.apply([SETTING_FILE])
    else:
        node_config.delete([SETTING_FILE])
    if present:
        node_config.wait_synced(*node_config.file_args([SETTING_FILE]))
    else:
        node_config.kubectl("wait", "--for=delete", "--timeout=180s", *node_config.file_args([SETTING_FILE]))


def sensor_status(sensor: str) -> str:
    return DagsterClient(DagsterConfig().dagster_url).get_sensor_state(sensor)["status"]


def wait_for_sensor(sensor: str, status: str):
    """Until Dagster shows the sensor in status (RUNNING or STOPPED): settings_sync applies its setting on its next tick"""
    wait_for(lambda: sensor_status(sensor) == status, STEP_TIMEOUT, f"sensor {sensor} {status}")


def delete_gitea_leftovers(fncli):
    """What kubectl delete leaves: the Gitea repositories, the OAuth apps (named as their NodeSecrets) and the Secrets
    `fncli gitea setup` wrote, so a run starts on fresh ones."""
    resources = project_resources()
    gitea = build_gitea_api(GiteaConfig(
        node=fncli.context.node, gitea_url=node_config.of_kind(node_config.load_resources([GITEA_FILE]), "GitProvider")[0]["spec"]["uri"],
    ))
    for repository in node_config.of_kind(resources, "Repository"):
        gitea.delete_repo(repo_path_of(repository["spec"]["uri"]).split("/")[1])
    for secret in node_config.of_kind(resources, "NodeSecret"):
        gitea.delete_oauth_app(secret["metadata"]["name"])
        node_config.kubectl(
            "delete", "secret", "--ignore-not-found", "-n", secret["metadata"]["namespace"], secret["spec"]["fromSecret"]["name"],
        )


def verify_git_secret(entity: str):
    def verify(fncli):
        fncli.call(verify_git_secret_command, entity=entity)

    return verify


def project_healthcheck(fncli):
    fncli.call(project_healthcheck_command)


def trigger_secret() -> dict:
    """The NodeSecret the dev project's trigger repository takes its git credentials from"""
    resources = project_resources()
    label = next(r for r in node_config.of_kind(resources, "Repository") if r["spec"]["type"] == "trigger")["spec"]["secret"]
    return next(secret for secret in node_config.of_kind(resources, "NodeSecret") if secret["metadata"]["name"] == label)


def rotate_trigger_secret(fncli):
    """`fncli gitea setup --rotate` of the trigger repository's NodeSecret: its OAuth app is authorized again and the new
    credentials written to its Secret. Waits until the operator has sent that version of the Secret to nexus-api."""
    secret = trigger_secret()
    label, namespace = secret["metadata"]["name"], secret["metadata"]["namespace"]
    source = secret["spec"]["fromSecret"]["name"]
    fncli.run("gitea", "setup", "-f", str(PROJECT_FILE), "--context", str(CONTEXT_FILE), "--rotate", label)
    version = k8s_secret_version(source, namespace)

    def sent():
        status = get_node_config("nodesecrets", namespace, label).get("status", {})
        return (status.get("sourceVersions") or {}).get(source) == version

    wait_for(sent, ROTATE_TIMEOUT, f"NodeSecret {label} to send Secret {source} version {version}")


def apply_second_project(fncli, name: str):
    """kubectl apply of a second project on the dev project's repositories and dataset, and a wait for it to sync"""
    node_config.apply([second_project_file(name)])
    node_config.wait_synced(*node_config.file_args([second_project_file(name)]))


def delete_second_projects(fncli):
    """kubectl delete of every second project; the dev project's resources they use stay."""
    node_config.delete([second_project_file(name) for name in SECOND_PROJECTS])


# The steps that set up the dev project and that clear it, each run as one test: the id names the step
SETUP_STEPS = [
    pytest.param(apply_node, id="apply"),
    pytest.param(verify_git_secret("trigger"), id="verify-git-secret[trigger]"),
    pytest.param(verify_git_secret("results"), id="verify-git-secret[results]"),
    pytest.param(project_healthcheck, id="project-healthcheck"),
]
TEARDOWN_STEPS = [
    # First: the dev project's resources are refused (409) while a second project still uses them
    pytest.param(delete_second_projects, id="delete-second-projects"),
    pytest.param(delete_node, id="delete"),
    pytest.param(delete_gitea_leftovers, id="delete-gitea-leftovers"),
]


def pull_requests(snapshot: dict) -> list[dict]:
    return [pr for resource in snapshot["trigger_resources"] for pr in resource["pull_requests"]]


def counts(snapshot: dict) -> tuple[int, int]:
    """(pull requests, tasks): what the "nothing happened" checks compare."""
    return len(pull_requests(snapshot)), len(snapshot["tasks"])


def stored_count(snapshot: dict) -> int:
    """Pull requests stored for the trigger repository, whether or not the project resource got a trigger for them."""
    return sum(resource["stored_pr_count"] for resource in snapshot["trigger_resources"])


def summary(snapshot: dict) -> dict:
    """The part of a snapshot a failure message shows."""
    return {
        "project": {k: snapshot["project"][k] for k in ("enabled", "revoked")},
        "resources": [{k: resource[k] for k in ("enabled", "revoked", "active", "global_enabled")} for resource in snapshot["trigger_resources"]],
        "prs": pull_requests(snapshot),
        "stored_prs": stored_count(snapshot),
        "tasks": snapshot["tasks"],
        "results": snapshot["results"],
    }




# The chart's fnDagster.sensors: SENSORS_CONFIG is the JSON of its defaults and per-sensor overrides
SENSORS_KEY = "SENSORS_CONFIG"
RETRY_INTERVAL_KEY = "SENSORS_RETRY_INTERVAL_SECONDS"


def tick_seconds() -> float:
    """The shortest interval of a sensor tick of the quiet-wait sensors, as the cluster has it configured."""
    load_dotenv(find_dotenv(".dev.env", usecwd=True))
    sensors = json.loads(get_configmap_value(ENV_CONFIGMAP, NamespaceConfig().namespace, SENSORS_KEY))
    default = sensors["defaults"]["minIntervalSeconds"]
    return float(min(sensors["sensors"].get(name, {}).get("minIntervalSeconds", default) for name in QUIET_SENSORS))


def set_sensor_interval(seconds: int, retry_seconds: int) -> tuple[str, str]:
    """Patch the default sensor interval and the retry interval in the cluster's Dagster config and restart the code
    server so they take effect.

    Returns the previous values (the SENSORS_CONFIG JSON and the retry interval), to restore them with restore_sensor_config.
    After the restart the settings_sync sensor sets each sensor from its node setting again (sensor.<name>) on its next tick.
    """
    load_dotenv(find_dotenv(".dev.env", usecwd=True))  # the autouse fast_sensors fixture runs before the fncli fixture loads it
    namespace = NamespaceConfig().namespace
    previous = get_configmap_value(ENV_CONFIGMAP, namespace, SENSORS_KEY)
    previous_retry = get_configmap_value(ENV_CONFIGMAP, namespace, RETRY_INTERVAL_KEY)
    logger.info(f"Setting the default sensor interval to {seconds}s (was {previous}) and restarting the code server")
    sensors = json.loads(previous)
    sensors["defaults"]["minIntervalSeconds"] = seconds
    restore_sensor_config(json.dumps(sensors), str(retry_seconds))
    return previous, previous_retry


def set_deployment_sensor_interval(seconds: int, retry_seconds: int):
    """Under Flux: a merged deployment PR with the sensor intervals, a wait until the release has them, and a code server
    restart so they take effect"""
    namespace = NamespaceConfig().namespace
    started = time.monotonic()
    subprocess.run([str(E2E_FLUX), "sensor-interval", str(seconds), str(retry_seconds)], cwd=REPO_ROOT, check=True)

    def released():
        sensors = json.loads(get_configmap_value(ENV_CONFIGMAP, namespace, SENSORS_KEY))
        return sensors["defaults"]["minIntervalSeconds"] == seconds and get_configmap_value(ENV_CONFIGMAP, namespace, RETRY_INTERVAL_KEY) == str(retry_seconds)

    wait_for(released, SYNC_TIMEOUT, f"sensor interval {seconds}s in {ENV_CONFIGMAP}")
    restart_code_server(namespace)
    # The upgrade replaced the app pods the port-forwards were bound to
    node_config.kubectl("wait", "deployment", "--all", "-n", namespace, "--for=condition=Available", "--timeout=300s")
    node_config.kubectl("rollout", "status", "deployment/nexus-api", "-n", namespace, "--timeout=300s")
    stop_port_forwards()
    start_port_forwards()
    logger.info(f"Sensor interval {seconds}s through the deployment values in {time.monotonic() - started:.0f}s")


def restore_sensor_config(sensors_json: str, retry_seconds: str):
    namespace = NamespaceConfig().namespace
    set_configmap_value(ENV_CONFIGMAP, namespace, SENSORS_KEY, sensors_json)
    set_configmap_value(ENV_CONFIGMAP, namespace, RETRY_INTERVAL_KEY, retry_seconds)
    restart_code_server(namespace)


QUIET_SENSORS = ["git_pull_request_ingest_sensor", "git_pull_request_evaluate_sensor", "task_launcher_sensor"]


def tick_ids(api: DagsterClient, sensor: str) -> set[str]:
    return {tick["id"] for tick in api.get_sensor_ticks(sensor)}


RETRY_INTERVAL = 5  # seconds: a failed run is retried at most this often
SENSOR_INTERVAL = 1  # seconds: the "nothing happens" checks then take a few of these


@pytest.fixture(scope="module", autouse=True)
def fast_sensors(request):
    """With E2E_FAST_SENSORS=1, run every e2e module with a 1 s sensor interval, and put the cluster's interval back afterwards,
    even when a test failed. Otherwise the cluster's interval and code server are left alone.

    The code server restarts both times; the settings_sync sensor then sets each sensor from its node setting again, so
    the sensors `fncli start-sensor` turned on come back on their own.
    """
    if os.environ.get("E2E_FAST_SENSORS") != "1":
        yield
        return
    if FLUX:
        # Flux puts the Helm-owned configmap back: the intervals go through the deployment values instead
        load_dotenv(find_dotenv(".dev.env", usecwd=True))
        namespace = NamespaceConfig().namespace
        previous = json.loads(get_configmap_value(ENV_CONFIGMAP, namespace, SENSORS_KEY))["defaults"]["minIntervalSeconds"]
        previous_retry = get_configmap_value(ENV_CONFIGMAP, namespace, RETRY_INTERVAL_KEY)
        set_deployment_sensor_interval(SENSOR_INTERVAL, RETRY_INTERVAL)
        request.addfinalizer(lambda: set_deployment_sensor_interval(int(previous), int(previous_retry)))
        yield
        return
    previous, previous_retry = set_sensor_interval(SENSOR_INTERVAL, RETRY_INTERVAL)

    def restore():
        restore_sensor_config(previous, previous_retry)

    request.addfinalizer(restore)
    yield


def quiet_wait(ticks: int = 3, sensors: list[str] = QUIET_SENSORS):
    """The wait of the "nothing happens" checks: until each sensor has run `ticks` new ticks, so "nothing happened" was
    seen across ticks that really ran (a stopped or stuck sensor fails here instead of passing the check)."""
    api = DagsterClient(DagsterConfig().dagster_url)
    before = {sensor: tick_ids(api, sensor) for sensor in sensors}
    logger.info(f"Waiting for {ticks} new ticks of {len(sensors)} sensors to see that nothing happens")

    def ticked():
        new = {sensor: len(tick_ids(api, sensor) - before[sensor]) for sensor in sensors}
        return all(count >= ticks for count in new.values()) or None

    # A tick can take several times the minimum interval when the daemon is busy
    interval = tick_seconds()
    wait_for(ticked, max(60, ticks * interval * 15), f"{ticks} new ticks of {sensors}", interval=max(1, interval))


def render_flux_config():
    """config/gitea.yaml and config/e2e/ copied to CONFIG with the repository URIs on Docker Gitea"""
    for source in [SOURCE_CONFIG / "gitea.yaml", *sorted((SOURCE_CONFIG / "e2e").glob("*.yaml"))]:
        target = CONFIG / source.relative_to(SOURCE_CONFIG)
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8").replace(f"{CHART_GITEA_URI}/api/v1", f"{DOCKER_GITEA_URI}/api/v1")
        target.write_text(text.replace(CHART_GITEA_URI, DOCKER_GITEA_URI), encoding="utf-8")


def answers(url: str) -> bool:
    """Whether anything answers on url over HTTP, whatever the status (a redirect is not followed)"""
    parts = urlparse(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=2)
    try:
        connection.request("GET", parts.path or "/")
        connection.getresponse()
        return True
    except OSError:
        return False
    finally:
        connection.close()


def port_forward(forwards: list, namespace: str, service: str, ports: str, url: str):
    """A kubectl port-forward, added to forwards to stop when the session ends, unless url already answers"""
    if answers(url):
        return
    forwards.append(subprocess.Popen(
        ["kubectl", "port-forward", "-n", namespace, f"svc/{service}", ports], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ))
    wait_for(lambda: answers(url), 30, f"port-forward of {service} on {url}", interval=1)


@pytest.fixture(scope="session", autouse=True)
def flux_node():
    """E2E_DEPLOY=flux: the node deployed through Flux (`scripts/e2e_flux.sh deploy`, which skips the install when the
    HelmRelease is already Ready), the e2e config rendered for Docker Gitea, and the port-forwards the suites use (nexus-api, Dagster,
    Keycloak), unless they already answer. Without it, nothing: the cluster is the one `mise run deploy` made."""
    if not FLUX:
        yield
        return
    load_dotenv(find_dotenv(".dev.env", usecwd=True))
    os.environ["GITEA_LOCAL_URL"] = DOCKER_GITEA_LOCAL_URL
    subprocess.run([str(E2E_FLUX), "deploy"], cwd=REPO_ROOT, check=True)
    render_flux_config()
    try:
        start_port_forwards()
        yield
    finally:
        stop_port_forwards()


PORT_FORWARDS = []  # the flux_node port-forwards, restarted after a Helm upgrade replaced their pods


def start_port_forwards():
    """The port-forwards the suites use (nexus-api, Dagster, Keycloak), unless they already answer"""
    namespace = NamespaceConfig().namespace
    port_forward(PORT_FORWARDS, namespace, "nexus-api", "5000:5000", "http://localhost:5000/health_check")
    port_forward(PORT_FORWARDS, namespace, "dagster-webserver", "3000:80", "http://localhost:3000")
    port_forward(PORT_FORWARDS, "keycloak", "keycloak", "8080:80", "http://localhost:8080")


def stop_port_forwards():
    for process in PORT_FORWARDS:
        process.terminate()
        process.wait()
    PORT_FORWARDS.clear()


@pytest.fixture(autouse=True)
def env():
    """Replaces the unit tests' fake settings: the e2e tests use the real .dev.env."""


POLL_SECONDS = 2  # how often a wait for something to happen looks at the project
SYNC_TIMEOUT = 180  # how long the operator may take to sync a patched custom resource


def wait_for(predicate, timeout: float, describe: str, interval: float = POLL_SECONDS):
    """Poll predicate() until it returns something truthy, and return that. On timeout fail with `describe()`'s message."""
    deadline = time.monotonic() + timeout
    while True:
        result = predicate()
        if result:
            logger.info(f"Done: {describe}")
            return result
        logger.info(f"Waiting for {describe}")
        if time.monotonic() >= deadline:
            pytest.fail(f"Timed out after {timeout}s waiting for {describe}")
        time.sleep(interval)


def patch_project(*operations: dict):
    """
    A JSON patch of the dev project's custom resource, and a wait until the operator has synced it. nexus-api refuses
    (409) a change to what the resource declares through the API or fncli (ADR 0032), so a group that switches the
    project, or one of its repository assignments, off or on does it here.
    """
    project = node_config.of_kind(project_resources(), "Project")[0]
    name, namespace = project["metadata"]["name"], project["metadata"]["namespace"]
    if FLUX:
        generation = patch_deployment_project(list(operations), name, namespace)
    else:
        generation = patch_node_config("projects", namespace, name, list(operations))["metadata"]["generation"]

    def synced():
        status = get_node_config("projects", namespace, name).get("status", {})
        return status.get("synced") and status.get("observedGeneration", 0) >= generation

    wait_for(synced, SYNC_TIMEOUT, f"Project {name} generation {generation} synced")


def patch_deployment_project(operations: list[dict], name: str, namespace: str) -> int:
    """Under Flux, the JSON patch applied to the dev project in the rendered PROJECT_FILE (so a later patch or apply_node
    keeps it), committed to the deployment repository as a merged PR and reconciled. Returns the Project's new generation."""
    resources = [doc for doc in yaml.safe_load_all(PROJECT_FILE.read_text(encoding="utf-8")) if doc]
    project = node_config.of_kind(resources, "Project")[0]
    for operation in operations:
        *parents, last = operation["path"].strip("/").split("/")
        target = project
        for key in parents:
            target = target[int(key)] if isinstance(target, list) else target[key]
        key = int(last) if isinstance(target, list) else last
        if operation["op"] == "remove":
            del target[key]
        else:
            target[key] = operation["value"]
    PROJECT_FILE.write_text(yaml.safe_dump_all(resources, sort_keys=False), encoding="utf-8")
    started = time.monotonic()
    subprocess.run([str(E2E_FLUX), "node-config", *map(str, [GITEA_FILE, DATASET_FILE, PROJECT_FILE])], cwd=REPO_ROOT, check=True)
    generation = get_node_config("projects", namespace, name)["metadata"]["generation"]
    logger.info(f"Deployment PR for the Project patch {operations} merged and reconciled in {time.monotonic() - started:.0f}s")
    return generation


def set_spec(path: str, value) -> dict:
    """A JSON patch operation that sets spec/<path> of a resource"""
    return {"op": "add", "path": f"/spec/{path}", "value": value}


class Fncli:
    """The fncli commands and the project snapshot, against the live cluster: the dev project of PROJECT_FILE, on the
    node of CONTEXT_FILE. A step command is given that context and project, which `fncli` would otherwise take from the
    context file it finds, and its defaults."""

    def __init__(self):
        load_dotenv(find_dotenv(".dev.env", usecwd=True))
        self.context = load_context(CONTEXT_FILE)
        # fncli logs in as FN_USERNAME / FN_PASSWORD. The suite acts as Dagster (System), whose routes it calls (a
        # repository's git token, the pull request writes), as the first Keycloak user (NodeAdmin) to switch records
        # on and off (as_admin), and as revoke_login (the same login) to revoke (as_revoker).
        self.system_login = self.secret_login("dagster-keycloak-creds", "DAGSTER_KC_USER", "DAGSTER_KC_PASSWORD")
        self.admin_login = self.secret_login("keycloak-first-user", "EMAIL", "PASSWORD")
        # NodeAdmin manages every record, so it revokes too.
        self.revoke_login = self.admin_login
        os.environ["FN_USERNAME"], os.environ["FN_PASSWORD"] = self.system_login
        self.project = node_config.of_kind(project_resources(), "Project")[0]["metadata"]["name"]
        self.config = ProjectConfig(node=self.context.node, project_name=self.project)
        self.backend_api = build_backend_api(self.config)
        # The polls reach nexus-api through kubectl port-forward, which keeps the local socket open after uvicorn
        # closes an idle keep-alive connection (5 s): a poll after a longer pause then reads a dead connection.
        self.backend_api.session.headers["Connection"] = "close"
        # For fncli.run of a step command (verify-project, ...)
        self.step_args = ["--context", str(CONTEXT_FILE), "--project", self.project]

    def repo_config(self, entity: str):
        """The config of the dev project's trigger or results repository, as the node has it"""
        return load_repo_config(entity, self.context, self.project, self.backend_api)

    def secret_login(self, secret_name: str, user_key: str, password_key: str) -> tuple[str, str]:
        """A login from a Secret in the Keycloak namespace"""
        namespace = self.context.node.keycloak_namespace
        return (
            get_k8s_secret(secret_name=secret_name, namespace=namespace, key=user_key),
            get_k8s_secret(secret_name=secret_name, namespace=namespace, key=password_key),
        )

    @contextmanager
    def logged_in(self, login: tuple[str, str]):
        """fncli logs in as login inside the block, then as System again"""
        os.environ["FN_USERNAME"], os.environ["FN_PASSWORD"] = login
        try:
            yield
        finally:
            os.environ["FN_USERNAME"], os.environ["FN_PASSWORD"] = self.system_login

    def as_admin(self):
        """fncli logs in as the first Keycloak user (NodeAdmin) inside the block, to switch records on and off"""
        return self.logged_in(self.admin_login)

    def as_revoker(self):
        """fncli logs in as revoke_login inside the block, to revoke and restore"""
        return self.logged_in(self.revoke_login)

    def with_node(self, command, options: dict) -> dict:
        """The command's options, given the context and the dev project if it takes them and they are not given"""
        names = {param.name for param in command.params}
        node = {"context": self.context, "project": self.project}
        return {**{name: value for name, value in node.items() if name in names}, **options}

    def run(self, *args: str):
        """Run an fncli command as the CLI would, its output going straight to the terminal."""
        # Without standalone mode click returns a command's exit code (or its return value) instead of exiting
        code = cli.main(list(args), standalone_mode=False)
        assert not isinstance(code, int) or code == 0, f"fncli {' '.join(args)} exited {code}"

    def call(self, command, **options):
        """Run one command with its options, the unset ones at their defaults, and return what it returns. A non-zero exit fails the test."""
        with click.Context(command) as ctx:
            try:
                return ctx.invoke(command, **self.with_node(command, options))
            except click.exceptions.Exit as exit_:
                if exit_.exit_code:
                    pytest.fail(f"fncli {command.name} {options} exited {exit_.exit_code}")

    def exit_code(self, command, **options) -> int:
        """Run one command and return its exit code, for the tests that expect a failure."""
        with click.Context(command) as ctx:
            try:
                ctx.invoke(command, **self.with_node(command, options))
            except click.exceptions.Exit as exit_:
                return exit_.exit_code
        return 0

    def snapshot(self, project: str | None = None) -> dict:
        """The snapshot of the dev project, or of another one by name."""
        return snapshot(self.backend_api, project or self.project)

    def wait_for_state(self, what: str, timeout: float, check, project: str | None = None, interval: float = POLL_SECONDS):
        """Poll the project snapshot until check(snapshot) is truthy and return that. On timeout the failure carries the last snapshot of PRs, tasks and results."""
        last = {}

        def poll():
            last["snapshot"] = self.snapshot(project)
            return check(last["snapshot"])

        try:
            return wait_for(poll, timeout, what, interval)
        except pytest.fail.Exception as failure:
            pytest.fail(f"{failure.msg}\nLast snapshot: {json.dumps(summary(last['snapshot']), indent=2)}")

    def assert_counts(self, expected: tuple[int, int], what: str):
        """Fail with the snapshot unless the (PRs, tasks) counts are still `expected`."""
        snap = self.snapshot()
        assert counts(snap) == expected, f"{what}: counts {counts(snap)} != {expected}\n{json.dumps(summary(snap), indent=2)}"


@pytest.fixture(scope="module")
def fncli():
    return Fncli()


@pytest.fixture(scope="module")
def final_teardown(fncli):
    """After a suite's tests, tears the project down with E2E_TEARDOWN=1; otherwise it is kept for inspection."""
    yield
    if os.environ.get("E2E_TEARDOWN") == "1":
        for step in TEARDOWN_STEPS:
            step.values[0](fncli)


# --- Shared by the failure-path suites (test_failure_paths.py and test_failure_paths_long.py) ---------------

QUIET_TICKS = 5
TASK_TIMEOUT = int(os.environ.get("E2E_TASK_TIMEOUT", 600))  # a task that fails to start can sit in a pull back-off
STEP_TIMEOUT = 300
# A task that has not finished, and a result that is still being delivered, are work in flight
UNFINISHED_TASK = ["PENDING", "QUEUED", "RUNNING"]
SECOND_PROJECT = SECOND_PROJECTS[0]
# Every step a result can end at: a revoked result stays at REVOKED and is never delivered
SETTLED_STEPS = ["OPENED", "MERGED", "CLOSED", "REVOKED", "STALE"]
# The steps of a result that has been delivered
DELIVERED_STEPS = ["OPENED", "MERGED"]


def create_branch(fncli, flow, key):
    flow[f"{key}_branch"] = new_branch_name()
    fncli.call(create_gitea_branch_command, branch=flow[f"{key}_branch"])


def commit_file(fncli, flow, key, kind):
    fncli.call(commit_gitea_file_command, branch=flow[f"{key}_branch"], kind=kind, trigger_file=TRIGGER_FILE)


def create_pr(fncli, flow, key, kind):
    flow[f"{key}_pr"] = fncli.call(create_gitea_pr_command, branch=flow[f"{key}_branch"], kind=kind)["number"]


def merge_pr(fncli, flow, key):
    fncli.call(merge_gitea_pr_command, number=flow[f"{key}_pr"], watch=False, timeout=0)


def pr_of(snapshot, flow, key):
    return next((pr for pr in pull_requests(snapshot) if pr["number"] == flow[f"{key}_pr"]), None)


def trigger_resource(snapshot):
    return snapshot["trigger_resources"][0]


def tasks_finished(snapshot):
    return all(task["status"] not in UNFINISHED_TASK for task in snapshot["tasks"])


def drained(snapshot):
    return tasks_finished(snapshot) and all(r["step"] in SETTLED_STEPS for r in snapshot["results"])


def record_counts(fncli, flow, key):
    flow[key] = counts(fncli.snapshot())
    logger.info(f"{key}: (PRs, tasks) = {flow[key]}")


def grew_by_one(flow, key):
    prs, tasks = flow[key]
    return lambda snapshot: counts(snapshot) == (prs + 1, tasks + 1)


def merge_watched_pr(fncli, flow, key):
    create_branch(fncli, flow, key)
    commit_file(fncli, flow, key, "watched")
    create_pr(fncli, flow, key, "watched")
    merge_pr(fncli, flow, key)


def assert_no_new_task(fncli, flow, key, what):
    """After a few sensor ticks the project still has the tasks it had when the counts were taken."""
    quiet_wait(QUIET_TICKS)
    snapshot = fncli.snapshot()
    assert len(snapshot["tasks"]) == flow[key][1], f"{what}: a task was created\n{json.dumps(summary(snapshot), indent=2)}"


def record_stored(fncli, flow, key):
    """Records the counts and, for the resource that gets no trigger, how many pull requests the repository has stored."""
    record_counts(fncli, flow, key)
    flow[f"{key}_stored"] = stored_count(fncli.snapshot())


def stored_without_a_trigger(flow, key):
    """The pull request is stored (+1, read from the repository: the resource gets no trigger for it) and has no task."""
    return lambda snapshot: stored_count(snapshot) == flow[f"{key}_stored"] + 1 and counts(snapshot) == flow[key]


def results_of(snapshot, task_id):
    return [r for r in snapshot["results"] if r["task_id"] == task_id]


def task_has_status(flow, key, status):
    """The task of the group once it has the status. Failing at once if it FAILED when something else was waited for."""

    def check(snapshot):
        task = next((t for t in snapshot["tasks"] if t["id"] == flow[key]), None)
        if task and task["status"] == "FAILED" and status != "FAILED":
            pytest.fail(f"task {flow[key]} FAILED while waiting for {status}: {task}")
        return task if task and task["status"] == status else None

    return check


def result_with(flow, key, step, state=None):
    """The task's result once it is at the step (and in the state, when given)."""
    return lambda snapshot: next(
        (r for r in results_of(snapshot, flow[key]) if r["step"] == step and (state is None or r["state"] == state)), None
    )


def yielded_with_task(flow, key):
    def check(snapshot):
        pr = pr_of(snapshot, flow, key)
        return pr if pr and pr["state"] == "YIELDED" and pr["task_id"] else None

    return check


def merge_pr_with_task(fncli, flow, key):
    """A watched PR merged, its task created: the task id goes to flow[f"{key}_task"]."""
    merge_watched_pr(fncli, flow, key)
    pr = fncli.wait_for_state(f"PR #{flow[f'{key}_pr']} YIELDED with a task_id", STEP_TIMEOUT, yielded_with_task(flow, key))
    flow[f"{key}_task"] = pr["task_id"]
