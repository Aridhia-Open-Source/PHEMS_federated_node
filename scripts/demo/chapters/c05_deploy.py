"""Chapter 5: deploy a node with Flux, from GitHub (storyboard section 5). Flux is connected to the site repository
first (the template deploys nothing), then the install is a pull request that deploys the node. Read top to bottom like
the script."""
import os
import shutil

from scripts.demo import config, prep
from scripts.demo import github_site as gh
from scripts.demo.capture.browser import Highlight, Hold, Settle, WaitFor
from scripts.demo.steps import action, browser, term, wait_until

NUMBER = 5
NAME = "deploy"
TITLE = "Deploy a node with Flux"
LOGIN = False  # the node does not exist yet

VERSION = "2.0.0-sandbox.151"
SITE = gh.CLONE
KEY_FILE = config.ROOT / "bootstrap" / "sops" / "kind-fn.agekey"
FIRST_USER = "secrets/sops/first-user-secret.yaml"
SUPERUSER = "secrets/sops/superuser-secret.yaml"


class Do:
    """Runs a function on the page (for the clicks and form fields only this chapter has)."""

    def __init__(self, fn):
        self.fn = fn

    def apply(self, page):
        self.fn(page)


def reset(rec):
    """Off camera: the node and Flux removed and the site repository back to the template."""
    for port in (3000, 5000, 8088, prep.config.NODE_GITEA_PORT, 4000):
        prep.stop_port_forwards(port)
    prep.remove_node_config()
    # SITE_REPO_URL set: flux.sh purge does not look for the Docker Gitea site repository
    prep.run("scripts/flux.sh", "purge", env={**os.environ, "SITE_REPO_URL": "none"})
    prep.run("kubectl", "delete", "secret", "-n", "fn-operator", *prep.CREDS_SECRETS, "--ignore-not-found")
    # a namespace still Terminating makes the next flux install fail
    prep.run("kubectl", "wait", "--for=delete", "namespace/flux-system", "--timeout=300s")
    gh.reset_site_repo(None)
    shutil.rmtree(config.DEMO_DIR, ignore_errors=True)
    config.DEMO_DIR.mkdir()


def public_key(rec) -> str:
    return gh.out("age-keygen", "-y", KEY_FILE)


def secret_commands(rec):
    """The first user's email and password, then the superuser's, then both encrypted. The password lines are typed at
    the prompt of set-password, which shows a dot for each character."""
    return [
        f"sed -i 's/EMAIL: REPLACE_ME/EMAIL: {config.first_user_email()}/' {FIRST_USER}",
        f"grep -v '^#' {FIRST_USER}",
        f"set-password {FIRST_USER}\n{config.first_user_password()}",
        f"sed -i 's/USERNAME: REPLACE_ME/USERNAME: {config.dev_env('KEYCLOAK_SUPERUSER_USERNAME')}/' {SUPERUSER}",
        f"set-password {SUPERUSER}\n{config.dev_env('KEYCLOAK_SUPERUSER_PASSWORD')}",
        f"sops -e -i {FIRST_USER}",
        f"sops -e -i {SUPERUSER}",
        f"grep ENC {FIRST_USER} | cut -c1-70",
    ]


def template_page(page):
    page.locator("h1, article.markdown-body").first.scroll_into_view_if_needed()
    page.locator("article.markdown-body").first.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.wait_for_timeout(2500)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1200)
    page.get_by_role("button", name="Use this template").click()
    page.wait_for_timeout(1000)
    page.get_by_role("menuitem", name="Create a new repository").click()
    page.wait_for_load_state("load")
    page.locator("#repository-name-input").wait_for(timeout=30000)
    # the repository is reused between recordings, so GitHub says the name is taken: not shown
    page.add_style_tag(content="[id^=RepoNameInput] { display: none !important }"
                       " #repository-name-input { border-color: #3d444d !important; outline: none !important }")
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="Choose an owner").click()
    page.wait_for_timeout(800)
    page.get_by_role("menuitemradio", name=gh.ORG).click()
    page.wait_for_timeout(600)
    page.locator("#repository-name-input").press_sequentially("phems-site-demo", delay=90)
    page.wait_for_timeout(1500)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(4500)


def open_pr_page(page):
    banner = page.get_by_role("link", name="Compare & pull request").first
    if banner.count():
        banner.click()
    else:  # GitHub offers the banner only for a branch without an earlier pull request
        page.goto(f"{gh.URL}/compare/main...{gh.BRANCH}?expand=1")
    page.get_by_role("button", name="Create pull request").first.wait_for(timeout=30000)
    page.wait_for_timeout(2000)
    page.get_by_role("button", name="Create pull request").first.click()
    page.wait_for_url("**/pull/*", wait_until="commit")
    page.wait_for_timeout(2000)


def sign_in(page):
    page.fill("#username", config.first_user_email())
    page.wait_for_timeout(600)
    page.fill("#password", config.first_user_password())  # a password field: dots
    page.wait_for_timeout(1500)
    page.keyboard.press("Enter")
    page.wait_for_url(f"{config.NEXUS_UI}/projects")


def diff_row(file: str, text: str) -> str:
    """The row of a pull request's diff (GitHub's split view) with TEXT, in the file's section."""
    return f"div[role=region]:has(h3:has-text('{file}')) tr[class*=diffLineRow]:has-text('{text}')"


def show_file(file: str):
    """Opens a file of the pull request from the file tree (the diff of the others is not drawn until they scroll in)."""
    return Do(lambda page: (page.locator("li[role=treeitem]", has_text=file).locator("a").first.click(),
                            page.wait_for_timeout(1500)))


GIT_ENV = lambda rec: {**{k: v for k, v in gh.git_env().items() if k.startswith("GIT_")}, "GIT_PAGER": "cat"}  # noqa: E731

STEPS = [
    action("reset", reset),
    # 5.1
    browser(
        "template",
        "A new site repository from the public template",
        f"https://github.com/{gh.TEMPLATE}",
        [Do(template_page)],
        state=gh.GITHUB_STATE,
        signed_in=False,
    ),
    # 5.2
    term(
        "flux",
        "The cluster gets its own encryption key, and Flux starts watching the site repository",
        [
            "mise run flux sops-key",
            f"mise run flux connect --repo {gh.URL}",
            "mise run flux status",
        ],
        workdir=config.ROOT,
        seconds_per_command=3,
        tail=3,
    ),
    # 5.3
    term(
        "clone",
        "Clone the site repository and start a branch",
        [f"gh repo clone {gh.SLUG}", "cd phems-site-demo", f"git switch -c {gh.BRANCH}", "ls"],
        env=GIT_ENV,
    ),
    # 5.4
    term(
        "version",
        "The chart version this site runs",
        [f"sed -i 's/REPLACE_ME/{VERSION}/' helmrelease.yaml", "git diff"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=4,
    ),
    # 5.5
    term(
        "values",
        "The site's settings: hostname, node id",
        ["sed -i -e 's/node.example.org/phems-federatednode.net/' -e 's/my-node/dev-node/' values.yaml", "git diff values.yaml", "git add values.yaml"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=4,
    ),
    term(
        "values-laptop",
        "Laptop-only settings for this demo cluster",
        [
            "sed -i 's|^    - https://phems-federatednode.net|&\\n    - http://localhost:8088|' values.yaml",
            "cat >> values.yaml <<EOF\n\n# Laptop only: local storage and an in-cluster database\nlocal_development: true\ncreate_db_deployment: true\nfnDagster:\n  createDB: true\n"
            "db:\n  host: db.fn.svc\nstorage:\n  capacity: 1Gi\n  local:\n    dbpath: /data/db\n    artifacts: /data/dagster/artifacts\nEOF",
            "sed -i 's|^dagster:|&\\n  postgresql:\\n    postgresqlHost: db.fn.svc|' values.yaml",
            "git diff -U1 values.yaml",
        ],
        workdir=SITE, env=GIT_ENV, seconds_per_command=5, typing=30,
    ),
    # 5.6
    term(
        "sops",
        "Encrypt for this cluster: its public key",
        lambda rec: [f"sed -i 's/AGE_PUBLIC_KEY/{public_key(rec)}/' .sops.yaml", "git diff .sops.yaml"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=4, typing=25,
    ),
    # 5.7
    term(
        "secrets",
        "The first user's login, encrypted before it is committed",
        secret_commands,
        workdir=SITE, env=GIT_ENV, seconds_per_command=2.5, typing=25, secret=True,
    ),
    # 5.8
    term(
        "kustomization",
        "Include the node and its Secrets in what Flux applies",
        ["sed -i -e 's/# - helmrelease/- helmrelease/' -e 's/# - secrets/- secrets/' kustomization.yaml", "git diff kustomization.yaml"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=4,
    ),
    # 5.9
    term(
        "push",
        "The install, as a pull request",
        [f'git add -A && git commit -qm "{gh.TITLE}"', f"git push -q -u origin {gh.BRANCH}"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=3,
    ),
    browser(
        "pull-request",
        "The install, as a pull request",
        gh.URL,
        [
            Do(open_pr_page),
            Hold(1),
            Do(lambda page: page.goto(page.url.split("#")[0].rstrip("/") + "/files")),
            WaitFor("div[role=region] h3"),
            Hold(2),
            Highlight(diff_row("helmrelease.yaml", VERSION)),
            Hold(3),
            show_file("values.yaml"),
            Highlight(diff_row("values.yaml", "dev-node")),
            Hold(3),
            show_file("first-user-secret.yaml"),
            Highlight(diff_row("first-user-secret.yaml", "ENC[")),
            Hold(3),
            show_file("kustomization.yaml"),
            Highlight(diff_row("kustomization.yaml", "- secrets/sops")),
            Hold(3),
        ],
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    wait_until("checks", gh.checks_done, timeout=300),
    browser(
        "merge-pr",
        "Merged: Flux installs the node",
        lambda rec: f"{gh.URL}/pull/{gh.pr_number(rec)}",
        gh.merge_actions(),
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    wait_until("node-up", gh.node_ready, timeout=1800),
    action("port-forwards", prep.port_forwards),
    wait_until("ui-up", prep.ui_up, timeout=120),
    wait_until("sign-in-works", gh.sign_in_works, timeout=300),
    term("installed", "A few minutes later: installed", ["mise run flux status"], workdir=config.ROOT, tail=3),
    browser(
        "sign-in",
        "The first user signs in",
        f"{config.NEXUS_UI}/",
        [Do(sign_in), Settle(), Hold(4)],
        state=gh.GITHUB_STATE, signed_in=False, zoom=1.4,
    ),
]
