"""Chapter 3: add a project, the third step: one command makes the project's repositories and writes the project to the
site repository; Flux applies it and it appears in the node. Read top to bottom like the script."""
from scripts.demo import config, prep
from scripts.demo.capture import browser as browser_capture
from scripts.demo.capture.browser import Caption, Highlight, Hold, WaitFor
from scripts.demo.steps import action, browser, card, term, wait_until

NUMBER = 3
NAME = "project"
TITLE = "Add a project"
LOGIN = False  # signs in itself, off camera, as the first step

SITE_FILES = f"{config.SITE_URL}/src/branch/main"
SECTION = "section.mb-10"


def open_resources(page):
    """From the project list to the Resources tab of the demo project."""
    page.locator("tbody tr", has_text=config.PROJECT).locator("a").first.click()
    page.wait_for_url("**/projects/*")
    page.goto(page.url.rstrip("/") + "/resources")


class Do:
    def __init__(self, fn):
        self.fn = fn

    def apply(self, page):
        self.fn(page)


STEPS = [
    action("port-forwards", prep.port_forwards),
    action("login", lambda rec: browser_capture.login()),
    card("title", TITLE, "A project is a git repository; one command adds it to the site", seconds=3),
    term(
        "add",
        "One command: the project's repositories, and the project in the site repository",
        [f"mise run flux project add {config.PROJECT} {config.PROJECT_SOURCE} --ref {config.PROJECT_REF}"],
        workdir=config.ROOT, tail=4,
    ),
    browser(
        "source",
        "The project's source, as config in the site repository",
        f"{SITE_FILES}/projects/{config.PROJECT}/source.yaml",
        [Highlight(".code-view"), Caption("Flux reads the project from its own git repository"), Hold(5)],
        state=config.SITE_STORAGE_STATE,
    ),
    browser(
        "global",
        "The repositories the node watches and delivers to",
        f"{SITE_FILES}/global",
        [WaitFor("#repo-files-table"), Highlight("#repo-files-table"), Caption("Their tokens are encrypted, never plain in git"), Hold(5)],
        state=config.SITE_STORAGE_STATE,
    ),
    browser(
        "repos",
        "The project's trigger repository: where researchers ask for analyses",
        f"{config.GITEA}/{config.GITEA_ADMIN}/{config.TRIGGER_REPO}",
        [Hold(4)],
        state=config.SITE_STORAGE_STATE,
    ),
    wait_until("project-visible", prep.project_visible, timeout=900),
    browser(
        "resources",
        "In the node: the project, its repositories and its dataset",
        f"{config.NEXUS_UI}/projects",
        [
            WaitFor("tbody tr"),
            Highlight(f"tbody tr:has-text('{config.PROJECT}')"),
            Hold(3),
            Do(open_resources),
            WaitFor(SECTION),
            Highlight(f"{SECTION}:has-text('Trigger repositories')"),
            Hold(3),
            Highlight(f"{SECTION}:has-text('Results repositories')"),
            Hold(3),
            Highlight(f"{SECTION}:has-text('Datasets')"),
            Hold(3),
        ],
    ),
]
