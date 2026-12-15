"""Chapter 4: run a task, the fourth step: one command opens and merges a pull request in the trigger repository, the node
runs the task and delivers the results as a pull request, and the data controller merges it. Read top to bottom like the
script."""
from scripts.demo import config, services
from scripts.demo.capture.browser import Caption, Click, Highlight, Hold, WaitFor
from scripts.demo.steps import browser, card, term, wait_until

NUMBER = 4
NAME = "run"
TITLE = "Run a task end to end"

TRIGGER = f"{config.GITEA}/{config.GITEA_ADMIN}/{config.TRIGGER_REPO}"
RESULTS = f"{config.GITEA}/{config.GITEA_ADMIN}/{config.RESULTS_REPO}"
MERGE_BUTTON = "button:has-text('Create merge commit')"
CONFIRM_MERGE = "form button:has-text('Create merge commit')"


def run_row(job: str):
    """The row of the job's newest run in the Dagster runs list, found by its run id, resolved when the clip reaches
    it. The job name in the row is boxed: the whole row is wider than the screen at the page zoom."""
    return lambda: f"div[class*='RunsFeedRow_rowGrid']:has-text('{services.newest_run_id(job)[:8]}') >> text={job}"


def trigger_pr(rec) -> str:
    return f"{TRIGGER}/pulls/{services.trigger_pr_number()}"


def results_pr(rec) -> str:
    return f"{RESULTS}/pulls/{services.results_pr_number()}"


STEPS = [
    card("title", TITLE, "A pull request in, results out, nobody logs in to the node", seconds=3),
    term(
        "run",
        "One command: a researcher's analysis request, approved by merging it",
        [f"mise run project run {config.PROJECT} {config.PROJECT_SPEC}"],
        workdir=config.ROOT, tail=4,
    ),
    wait_until("results-pr-opened", services.results_pr_opened, timeout=600),
    browser(
        "trigger-pr",
        "The analysis request: a pull request in the trigger repository",
        trigger_pr,
        [Highlight("h1:visible"), Caption("Merged: the data controller's approval to run"), Hold(4)],
        state=config.SITE_STORAGE_STATE,
    ),
    browser(
        "dagster-runs",
        "Dagster shows what the node did",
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
        "The data controller reviews the output, then merges to release it",
        results_pr,
        [
            Highlight("h1:visible"),
            Hold(3),
            Caption("Merging releases the results"),
            Highlight(MERGE_BUTTON),
            Hold(1.5),
            Click(MERGE_BUTTON),
            Highlight(CONFIRM_MERGE),
            Hold(1.5),
            Click(CONFIRM_MERGE),
            WaitFor(".issue-state-label:has-text('Merged')"),
            Hold(2),
        ],
        state=config.SITE_STORAGE_STATE,
    ),
    card("end", "That is the whole loop", "Request, approval, run, review, release", seconds=3),
]
