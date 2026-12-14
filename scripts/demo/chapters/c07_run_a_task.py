"""Chapter 7: a researcher opens a pull request, the data controller merges it, the node runs the task and delivers the
results as a pull request the data controller reviews (storyboard section 7, GitHub). Read top to bottom like the script."""
import base64
import json
import subprocess
import time
import uuid

from scripts.demo import config, services
from scripts.demo import github_site as gh
from scripts.demo.capture.browser import Caption, Highlight, Hold
from scripts.demo.steps import action, browser, card, wait_until, wiki

NUMBER = 7
NAME = "run-a-task"
TITLE = "Run a task end to end"

TRIGGER = f"{gh.ORG}/phems-demo-trigger"
RESULTS = f"{gh.ORG}/phems-demo-results"


def api(*args, **options):
    return subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True, **options).stdout


def merge_open_results_prs(rec):
    """Leftover results pull requests of earlier runs, merged so the next one can open (the node opens one at a time)."""
    for number in gh.out("gh", "pr", "list", "-R", RESULTS, "--state", "open", "--json", "number", "--jq", ".[].number").split():
        gh.out("gh", "pr", "merge", number, "-R", RESULTS, "--squash")


def open_trigger_pr(rec):
    """A new branch with a new trigger file and a pull request for it; the number goes in rec.state["pr"]."""
    name = f"pr-{time.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    sha = api(f"repos/{TRIGGER}/git/ref/heads/main", "--jq", ".object.sha").strip()
    api(f"repos/{TRIGGER}/git/refs", "-f", f"ref=refs/heads/{name}", "-f", f"sha={sha}")
    api("-X", "PUT", f"repos/{TRIGGER}/contents/specs/{name}.json", "-f", f"message=Analysis request {name}", "-f", f"branch={name}",
        "-f", "content=" + base64.b64encode(services.TRIGGER_FILE.encode()).decode())
    url = gh.out("gh", "pr", "create", "-R", TRIGGER, "--head", name, "--base", "main", "--title", "Run the demo analysis",
                 "--body", "Please run the demo analysis.")
    rec.state["pr"] = url.rsplit("/", 1)[1]


def results_pr_opened(rec) -> bool:
    """True once the results pull request of the trigger pull request is open."""
    pulls = json.loads(gh.out("gh", "pr", "list", "-R", RESULTS, "--state", "open", "--json", "number,title"))
    opened = [p for p in pulls if f"PR{rec.state['pr']} - task" in p["title"]]
    if not opened:
        return False
    rec.state["results_pr"] = opened[0]["number"]
    return True


def results_pr_number(rec) -> str:
    """The open results pull request (the node opens one at a time), also when the run was resumed with --from."""
    return gh.out("gh", "pr", "list", "-R", RESULTS, "--state", "open", "--json", "number", "--jq", ".[0].number")


def run_row(job: str):
    """The row of the job's newest run in the Dagster runs list, found by its run id, resolved when the clip reaches
    it. The job name in the row is boxed: the whole row is wider than the screen at the page zoom."""
    return lambda: f"div[class*='RunsFeedRow_rowGrid']:has-text('{services.newest_run_id(job)[:8]}') >> text={job}"


ARCHITECTURE = "/home/georgeeddie/Development/Aridhia-Open-Source/PHEMS/PHEMS_federated_node/.claude/docs/demo-diagrams/0-architecture-task.png"

STEPS = [
    card("title", "Run a task end to end", "A pull request in, results out, nobody logs in to the node", seconds=3),
    card(
        "architecture", "", "Dagster reads the merged pull request and runs the task as a pod next to the data",
        seconds=6, image=ARCHITECTURE,
    ),
    wiki(
        "wiki",
        "The docs: what a researcher does",
        "Researcher-Guide",
        "2 Open and merge the pull request",
        highlight="[id^='2-open'] ~ ol",
    ),
    action("merge-old-results-prs", merge_open_results_prs),
    action("open-trigger-pr", open_trigger_pr),
    browser(
        "merge-trigger-pr",
        "A researcher's analysis request",
        lambda rec: f"https://github.com/{TRIGGER}/pull/{rec.state['pr']}",
        [Highlight("h1:visible"), Hold(3), Caption("The data controller approves it by merging")] + gh.merge_actions(title=False),
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    wait_until("task-runs", results_pr_opened, timeout=600),
    browser(
        "dagster-runs",
        "A few minutes later, Dagster shows what the node did",
        f"{config.DAGSTER}/runs",
        [
            Caption("Ingest"),
            Highlight(run_row("ingest_pull_requests_job")),
            Hold(3),
            Caption("Task run"),
            Highlight(run_row("k8s_pipes_job")),
            Hold(3),
            Caption("Results packaged"),
            Highlight(run_row("deliver_results_job")),
            Hold(3),
            Caption("Results pull request opened"),
            Highlight(run_row("open_results_pull_request_job")),
            Hold(3),
        ],
    ),
    browser(
        "task-success",
        "nexus-ui: the task succeeded",
        lambda rec: f"{config.NEXUS_UI}/projects/{config.project_id()}/tasks",
        [Highlight("tbody tr", -1), Hold(4)],
    ),
    browser(
        "results-pr",
        "The data controller reviews the output",
        lambda rec: f"https://github.com/{RESULTS}/pull/{results_pr_number(rec)}",
        [Highlight("h1:visible"), Hold(3), Caption("Merging releases the results")] + gh.merge_actions(title=False),
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    card("end", "That is the whole loop", "Request, approval, run, review, release", seconds=3),
]
