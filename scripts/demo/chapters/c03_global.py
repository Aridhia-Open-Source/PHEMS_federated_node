"""Chapter 3: the node is connected to its git host and the repositories by a pull request on the site repository.
Read top to bottom like the script."""
from scripts.demo import config, prep, site
from scripts.demo.capture.browser import Caption, Click, Hide, Highlight, Hold, WaitFor
from scripts.demo.steps import action, browser, card, wait_until, wiki

NUMBER = 3
NAME = "global"
TITLE = "Connect the node to git"

ARCHITECTURE = "/home/georgeeddie/Development/Aridhia-Open-Source/PHEMS/PHEMS_federated_node/.claude/docs/demo-diagrams/0-architecture-global.png"
MERGE_BUTTON = "button:has-text('Create merge commit')"
CONFIRM_MERGE = "form button:has-text('Create merge commit')"
SITE = f"{config.SITE_GITEA}/{config.GITEA_ADMIN}/{config.SITE_REPO}"
# the pull request check cannot pull the chart on the dev runner, so its result is left off the screen
HIDE_CHECK = Hide(".merge-section > .commit-status-toggle, .merge-section > .item:nth-child(2)")


def file_line(file: str, text: str) -> str:
    return f".diff-file-box:has(.file-link:has-text('{file}')) tr:has-text('{text}')"


def open_pr(rec):
    site.open_global_pr(rec)
    rec.state["pr"] = site.pr_number(site.GLOBAL)


def pr_files(rec):
    return f"{SITE}/pulls/{rec.state['pr']}/files"


def pr_page(rec):
    return f"{SITE}/pulls/{rec.state['pr']}"


def merge_in_gitea(rec):
    site.reconcile()


STEPS = [
    card("title", TITLE, "The node's git host and repositories are config in git", seconds=3),
    action("node-data", prep.node_data),
    action("site-pr", open_pr),
    card(
        "architecture", "", "The node's operator reads this config from git and applies it to the node",
        seconds=6, image=ARCHITECTURE,
    ),
    wiki(
        "wiki",
        "The docs: what the operator does with this config",
        "Node-Config",
        "How it works",
        highlight="h2#how-it-works ~ ul",
    ),
    browser(
        "files",
        "The site's git host: the pull request's files",
        pr_files,
        [
            Caption("The repositories the node watches and delivers to"),
            Highlight(file_line("demo-repositories.yaml", "kind: Repository")),
            Hold(4),
            Caption("Tokens never go in git: the secret is referenced by name"),
            Highlight(file_line("demo-repositories.yaml", "fromSecret")),
            Hold(6),
        ],
        state=config.SITE_STORAGE_STATE,
    ),
    browser(
        "merge",
        "Merging is the change",
        pr_page,
        [
            HIDE_CHECK,
            Highlight("#issue-title-display"),
            Hold(2),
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
    action("reconcile", merge_in_gitea),
    wait_until("global-synced", prep.global_config_synced, timeout=600),
    browser(
        "providers",
        "Moments later, in the node's UI: the git provider",
        f"{config.NEXUS_UI}/global/providers",
        [WaitFor("tbody tr"), Highlight("tbody tr"), Caption("The git host, applied from the pull request"), Hold(4)],
    ),
    browser(
        "repositories",
        "And the trigger and results repositories",
        f"{config.NEXUS_UI}/global/repositories/triggers",
        [WaitFor("tbody tr"), Highlight("tbody tr"), Caption("Where researchers ask for analyses"), Hold(4)],
    ),
    browser(
        "results-repositories",
        "And where the results are delivered",
        f"{config.NEXUS_UI}/global/repositories/results",
        [WaitFor("tbody tr"), Highlight("tbody tr"), Caption("Where results come back for review"), Hold(4)],
    ),
    card("end", "Connected by one pull request", "Every change is in git history", seconds=3),
]
