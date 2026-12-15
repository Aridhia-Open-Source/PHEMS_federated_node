"""Chapter 1: the infrastructure, the first of the four steps: a cluster, the images and chart, and a git host. Read top
to bottom like the script."""
from scripts.demo import config, prep
from scripts.demo.capture import browser as browser_capture
from scripts.demo.capture.browser import Caption, Hold
from scripts.demo.steps import action, browser, card, term

NUMBER = 1
NAME = "infrastructure"
TITLE = "Set up the infrastructure"
LOGIN = False  # the node does not exist yet

STEPS = [
    card("title", TITLE, "A cluster, the images, and a git host for the site", seconds=3),
    term("cluster", "A local cluster", ["mise run cluster up", "kubectl get nodes"], workdir=config.ROOT, tail=3),
    term("build", "Build the images and the chart into the local registry", ["mise run build"], workdir=config.ROOT, tail=3),
    term("gitea", "A git host for the site, with its CI runner", ["mise run gitea up"], workdir=config.ROOT, tail=3),
    action("reset", prep.reset),  # off camera: no site, no node, no project repositories
    action("login-gitea", lambda rec: browser_capture.login_site()),
    browser(
        "gitea",
        "The site's git host, on this machine",
        config.GITEA,
        [Caption("Empty: the site repository comes next"), Hold(4)],
        state=config.SITE_STORAGE_STATE,
    ),
]
