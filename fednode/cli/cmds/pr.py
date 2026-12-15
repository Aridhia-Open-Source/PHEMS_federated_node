"""
Commands that open a pull request in the trigger repo for the sensor to find. Each step is its own command, and
`fncli trigger --pr` (cmds/trigger.py) runs the same steps in order. The branch name is the one handle that ties the
steps together: the file and the PR title are derived from it. The file a pull request adds is a trigger file
(triggers/): the JSON the sensor ingests, `{"spec": {"image": ..., "env": ...}}`.
"""

import copy
import json
import logging
import posixpath
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

import click

from fednode.cli.cmds.common import (
    DagsterConfig,
    TriggerRepoConfig,
    build_backend_api,
    build_git_api,
    build_researcher_git_api,
    find_under,
)
from fednode.cli.cmds.target import context_option, step_project_option
from fednode.cli.cmds.node_project import find_project
from fednode.cli.cmds.repository import step_repo_config
from fednode.cli.cmds.sensor import SENSORS
from fednode.cli.cmds.verify import RUN_TO_TASK_STATUS, Links, Report, delivered, is_push_only, verify_task
from fednode.clients.nexus.models import TriggerState
from fednode.clients.dagster.client import DagsterClient
from fednode.http import ClientError

logger = logging.getLogger("pr")

# What the sensor makes of the pull request: a task (watched), no trigger at all (unwatched,
# the file is outside the watch_dir, so the backend fan-out skips the PR) or reject it (invalid,
# the spec does not validate). A failing PR is a valid spec whose task exits non-zero (the reference image
# exits with DEMO_FORCE_EXIT_CODE), so its task ends FAILED in seconds.
KINDS = ["watched", "unwatched", "invalid", "failing"]

POLL_SECONDS = 3
# Consecutive polls that may fail to connect (Dagster reloading, say) before --watch gives up.
MAX_CONNECTION_ERRORS = 10
# The run-status sensors tick every 10s, so the task trails its run by up to that long.
SETTLE_SECONDS = 30
# How long after a succeeded run its results may take to be delivered: the delivery sensor ticks and
# launches a run that zips and pushes them, then the results PR sensor ticks and launches a run that
# opens the PR.
DELIVERY_SECONDS = 180
# Dagster's run statuses that end a task's run.
RUN_DONE = ["SUCCESS", "FAILURE", "CANCELED"]


# The trigger file the step commands add when given none, relative to the repo root (the demo project's example)
DEFAULT_TRIGGER_FILE = Path("projects/demo/examples/specs/demo.json")


def load_trigger(path: Path) -> dict:
    """A trigger file: as given, else under the nearest triggers/ from here up"""
    return json.loads(find_under("triggers", path).read_text())


def resolve_trigger(ctx, param, value: Path) -> Path:
    return find_under("triggers", value)


trigger_option = click.option(
    "-t", "--trigger", "trigger_file", default=DEFAULT_TRIGGER_FILE, show_default=True,
    type=click.Path(dir_okay=False, path_type=Path), callback=resolve_trigger,
    help="The trigger file: a path, or one relative to the repo's triggers/ (found from here up).",
)


branch_option = click.option(
    "--branch", required=True, help="The PR's branch, as printed by create-gitea-branch."
)


def new_branch_name() -> str:
    """Unique per run, so every command can be re-run, even twice in one second."""
    return f"pr-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"


def file_for(config: TriggerRepoConfig, branch: str, kind: str, trigger: dict) -> tuple[str, str]:
    """The path and content of the one new file a PR of that kind carries: the trigger file, changed for the kinds that break it."""
    if kind == "unwatched":
        return f"docs/{branch}.md", f"# {branch}\n\nNot a spec: outside the watch_dir.\n"
    trigger = copy.deepcopy(trigger)
    spec = trigger["spec"]
    if kind == "failing":
        spec["env"] = {**spec.get("env", {}), "DEMO_FORCE_EXIT_CODE": "1"}
    if kind == "invalid":
        # The backend's PrSpecFile forbids unknown fields
        spec["unknown_field"] = True
    return posixpath.join(config.watch_dir, f"{branch}.json"), json.dumps(trigger, indent=2) + "\n"


def create_branch(config: TriggerRepoConfig, branch: str):
    build_researcher_git_api(config).create_branch(config.repo_path, branch, config.base_branch)
    logger.info(f"Created branch {branch}")


def commit_file(config: TriggerRepoConfig, branch: str, kind: str, trigger: dict):
    file_path, content = file_for(config, branch, kind, trigger)
    build_researcher_git_api(config).create_file(
        config.repo_path, file_path, content, message=f"Add {file_path}", branch=branch
    )
    logger.info(f"Committed {kind} file {file_path} to {branch}")


def create_pr(config: TriggerRepoConfig, branch: str, kind: str) -> dict:
    pr = build_researcher_git_api(config).create_pull_request(
        config.repo_path,
        head_branch=branch,
        base_branch=config.base_branch,
        title=f"{kind} {branch}",
        body=f"A {kind} pull request, opened by fncli",
    )
    logger.info(f"Opened PR #{pr['number']}: {pr['html_url']}")
    return pr


@click.command("create-gitea-branch")
@click.option("--branch", default=None, help="Branch name. Default: unique, from the time.")
@context_option
@step_project_option
def create_gitea_branch_command(branch, context, project):
    """Create a branch off the project's trigger repo's base branch."""
    create_branch(step_repo_config("trigger", context, project), branch or new_branch_name())


@click.command("commit-gitea-file")
@branch_option
@click.option("--kind", type=click.Choice(KINDS), default="watched", show_default=True)
@trigger_option
@context_option
@step_project_option
def commit_gitea_file_command(branch, kind, trigger_file, context, project):
    """Commit one new file to the branch, of a kind that decides what the sensor does. A watched one is the trigger file."""
    commit_file(step_repo_config("trigger", context, project), branch, kind, load_trigger(trigger_file))


@click.command("create-gitea-pr")
@branch_option
@click.option("--kind", type=click.Choice(KINDS), default="watched", show_default=True)
@context_option
@step_project_option
def create_gitea_pr_command(branch, kind, context, project):
    """Open a PR from the branch into the project's trigger repo's base branch."""
    return create_pr(step_repo_config("trigger", context, project), branch, kind)


def stuck_sensors(dagster_api: DagsterClient, stage: str) -> list[str]:
    """The sensors of the stage the PR is stuck at that are not running."""
    return [
        name
        for name in SENSORS[stage]
        if dagster_api.get_sensor_state(name)["status"] != "RUNNING"
    ]


def wait_for_delivery(backend_api, dagster_api: DagsterClient, project_id: int, task_id: int):
    """
    Print each change of the task's delivery step until it is delivered (its results PR is opened by the
    results PR sensor or, with that sensor stopped (a push-only node), the results are pushed) or fails
    (it records an error, from the push or from opening the PR), or the wait ends.
    """
    deadline = time.monotonic() + DELIVERY_SECONDS
    last = ""
    while time.monotonic() < deadline:
        results = backend_api.get_task_results(project_id, task_id)
        result = results[0] if results else None
        step = result.step if result else None
        error = result.error if result else None
        seen = f"{step}: {error}" if error else step
        if seen != last:
            last = seen
            logger.info(f"Delivery: {seen or 'waiting for the delivery sensor'}")
        if error or (result and delivered(result, is_push_only(backend_api))):
            return
        time.sleep(POLL_SECONDS)
    logger.info(f"Delivery not finished after {DELIVERY_SECONDS}s, last seen: {last or None}")
    logger.info(f"Sensors not running at the delivery stage: {stuck_sensors(dagster_api, 'delivery')}")


def watch_pr(config: TriggerRepoConfig, number: int, timeout: int):
    """
    Print each change of the PR in the backend, then of its task and the task's run, until
    one ends or the timeout. When the run ends, print the task verification report. Exits 1 on a
    REJECTED PR, a failed verification (which a failed or canceled run is) or a timeout.
    """
    backend_api = build_backend_api(config)
    dagster_url = DagsterConfig().dagster_url
    dagster_api = DagsterClient(dagster_url)
    project = find_project(config, backend_api)
    repo = backend_api.find_repository(config.repo_uri, project.id)
    links = Links(config.web_url, dagster_url, repo.repo_path, config.pulls_page)
    seen = {}
    stage = "ingest"
    deadline = time.monotonic() + timeout
    connection_errors = 0
    last_error = None
    while time.monotonic() < deadline:
        lines = {}
        run = None
        try:
            pr = next(
                (p for p in backend_api.get_pull_requests(project.id, repo.trigger_repository.id) if p.number == number), None
            )
            if pr is None:
                lines["pr"] = "PR: waiting for ingest"
            else:
                cause = f" ({pr.state_cause})" if pr.state_cause else ""
                lines["pr"] = f"PR: {pr.state.value}{cause}"
                stage = "evaluate"
            if pr and pr.state == TriggerState.YIELDED:
                stage = "launcher"
                task = backend_api.get_task(project.id, pr.task_id)
                lines["task"] = f"Task {task.id}: {task.status}"
                run = dagster_api.get_task_run(task.id)
                if run:
                    stage = "status"
                    lines["run"] = f"Run {run['runId']}: {run['status']}"
                    lines["run_link"] = f"Dagster run: {links.run(run['runId'])}"
        except ClientError as error:
            connection_errors += 1
            if connection_errors >= MAX_CONNECTION_ERRORS:
                logger.info(f"{connection_errors} connection errors in a row, giving up: {error}")
                raise click.exceptions.Exit(1)
            if str(error) != last_error:
                last_error = str(error)
                logger.info(f"connection error, retrying: {error}")
            time.sleep(POLL_SECONDS)
            continue
        connection_errors = 0
        for key, line in lines.items():
            if seen.get(key) != line:
                seen[key] = line
                logger.info(line)
        if pr and pr.state == TriggerState.REJECTED:
            raise click.exceptions.Exit(1)
        if run and run["status"] in RUN_DONE:
            settle_deadline = time.monotonic() + SETTLE_SECONDS
            while (
                backend_api.get_task(project.id, task.id).status != RUN_TO_TASK_STATUS[run["status"]]
                and time.monotonic() < settle_deadline
            ):
                time.sleep(POLL_SECONDS)
            if run["status"] == "SUCCESS":
                wait_for_delivery(backend_api, dagster_api, project.id, task.id)
            report = Report()
            verify_task(report, backend_api, dagster_api, links, project.id, repo.trigger_repository.id, number)
            report.echo()
            raise click.exceptions.Exit(int(report.failed > 0))
        time.sleep(POLL_SECONDS)
    logger.info(f"Timed out after {timeout}s, last seen: {list(seen.values())}")
    logger.info(f"Sensors not running at the {stage} stage: {stuck_sensors(dagster_api, stage)}")
    raise click.exceptions.Exit(1)


watch_option = click.option(
    "--watch", is_flag=True, help="After merging, follow the PR, its task and run until the end."
)
timeout_option = click.option(
    "--timeout", default=300, show_default=True, help="Seconds --watch waits before giving up."
)


def merge_pr(config: TriggerRepoConfig, number: int, watch: bool, timeout: int):
    build_researcher_git_api(config).merge_pull_request(config.repo_path, number)
    logger.info(f"Merged PR #{number}")
    if watch:
        watch_pr(config, number, timeout)


@click.command("merge-gitea-pr")
@click.option("--number", required=True, type=int, help="The PR's number.")
@watch_option
@timeout_option
@context_option
@step_project_option
def merge_gitea_pr_command(number, watch, timeout, context, project):
    """Merge a PR in the project's trigger repo, which is what makes the sensor pick it up."""
    merge_pr(step_repo_config("trigger", context, project), number, watch, timeout)


@click.command("merge-results-pr")
@click.option("--number", required=True, type=int, help="The results PR's number.")
@context_option
@step_project_option
def merge_results_pr_command(number, context, project):
    """Merge a results PR in the project's results repo, which the sync sensor then records as MERGED."""
    config = step_repo_config("results", context, project)
    build_git_api(config).merge_pull_request(config.repo_path, number)
    logger.info(f"Merged results PR #{number}")


COMMANDS = [
    create_gitea_branch_command,
    commit_gitea_file_command,
    create_gitea_pr_command,
    merge_gitea_pr_command,
    merge_results_pr_command,
]
