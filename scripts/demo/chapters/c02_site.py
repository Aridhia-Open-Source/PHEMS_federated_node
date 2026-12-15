"""Chapter 2: the site, the second step: one command makes the site repository from the template and installs the node in
it, then Flux brings the node up. Read top to bottom like the script."""
from scripts.demo import config, prep
from scripts.demo.capture.browser import Caption, Highlight, Hold, Settle, SignIn, WaitFor
from scripts.demo.steps import action, browser, card, term, wait_until

NUMBER = 2
NAME = "site"
TITLE = "Create the site"
LOGIN = False  # the node does not exist yet

SITE_FILES = f"{config.SITE_URL}/src/branch/main"

STEPS = [
    card("title", TITLE, "The whole node is one git repository, made from our template", seconds=3),
    term(
        "create",
        "One command: the site repository, with the first user's password generated",
        [f"mise run flux site create {config.SITE_URL} {config.TEMPLATE_URL} --overlay {config.SITE_OVERLAY} --admin-email {config.ADMIN_EMAIL}"],
        workdir=config.ROOT, tail=4,
    ),
    action("keep-password", prep.keep_first_user_password),
    browser(
        "repo",
        "The site repository: the node's chart version, values and secrets",
        config.SITE_URL,
        [WaitFor("#repo-files-table"), Highlight("#repo-files-table"), Hold(4)],
        state=config.SITE_STORAGE_STATE,
    ),
    browser(
        "secret",
        "Secrets are in git, but only encrypted",
        f"{SITE_FILES}/secrets/sops/first-user-secret.yaml",
        [Highlight(".code-view"), Caption("Only the cluster's key can read the values"), Hold(5)],
        state=config.SITE_STORAGE_STATE,
    ),
    term("flux", "Flux starts watching the site repository; the node comes up", ["mise run flux up --login", "mise run flux status"],
         workdir=config.ROOT, tail=4),
    wait_until("node-up", prep.node_up, timeout=1800),
    action("port-forwards", prep.port_forwards),
    wait_until("ui-up", prep.ui_up, timeout=120),
    wait_until("sign-in-works", prep.first_admin_login_works, timeout=300),
    browser(
        "sign-in",
        "The first user signs in",
        f"{config.NEXUS_UI}/",
        [SignIn(), Settle(), Caption("A new node: no projects yet"), Hold(4)],
        signed_in=False, zoom=1.4,
    ),
]
