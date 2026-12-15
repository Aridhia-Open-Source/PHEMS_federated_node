"""Chapter 8: a tour of the node's UI, signed in (storyboard section 8). The UI has the projects, each project's tabs, and
the node-wide secrets, git providers, repositories and datasets; it has no users or settings pages. Read top to bottom."""
from scripts.demo import config
from scripts.demo.capture.browser import Caption, Goto, Hold, Settle
from scripts.demo.steps import browser

NUMBER = 8
NAME = "ui-tour"
TITLE = "A tour of the node's UI"

PROJECT = lambda: f"{config.NEXUS_UI}/projects/{config.project_id()}"
PAGES = [
    (f"{config.NEXUS_UI}/projects", "The node's projects"),
    (PROJECT, "One project: its record, as the operator wrote it"),
    (lambda: f"{PROJECT()}/resources", "The project's resources: its dataset and repositories"),
    (lambda: f"{PROJECT()}/health", "Is the project healthy?"),
    (lambda: f"{PROJECT()}/triggers", "The project's triggers: what it watches"),
    (lambda: f"{PROJECT()}/tasks", "The project's tasks"),
    (lambda: f"{PROJECT()}/results", "The project's results"),
    (f"{config.NEXUS_UI}/global/providers", "Git providers: where repositories live"),
    (f"{config.NEXUS_UI}/global/repositories/triggers", "Trigger repositories: where analyses are requested"),
    (f"{config.NEXUS_UI}/global/repositories/results", "Results repositories: where results are delivered"),
    (f"{config.NEXUS_UI}/global/datasets", "Datasets: the data a project may use"),
    (f"{config.NEXUS_UI}/global/secrets", "Secrets: names only, never values"),
]


def tour():
    actions = []
    for url, caption in PAGES[1:]:
        actions += [Hold(4), Goto(url), Settle(), Caption(caption)]
    return actions + [Hold(4)]


STEPS = [
    browser("tour", PAGES[0][1], PAGES[0][0], tour(), ready="tbody tr"),
]
