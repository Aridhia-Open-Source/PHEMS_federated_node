"""Chapter 6: add a project to the node by a pull request on the site repository, from GitHub (storyboard section 6).
The project's repositories and the node's GitHub App exist already (made once by an org admin). Read top to bottom like
the script."""
import subprocess

import requests

from scripts.demo import config, prep
from scripts.demo import github_site as gh
from scripts.demo.capture.browser import Goto, Highlight, Hold, WaitFor, login
from scripts.demo.steps import action, browser, term, wait_until

NUMBER = 6
NAME = "project"
TITLE = "Add a project"
LOGIN = False  # signs in itself, off camera, as the first step

FNCLI = config.ROOT / ".venv" / "bin" / "fncli"
BRANCH = "add-demo-project"
SITE = gh.CLONE
APP_ID = "6132557"
INSTALLATION_ID = "190836479"
APP_PAGE = f"https://github.com/organizations/{gh.ORG}/settings/apps/phems-demo-node"
TRIGGER = f"https://github.com/{gh.ORG}/phems-demo-trigger"
RESULTS = f"https://github.com/{gh.ORG}/phems-demo-results"
PEM = "$HOME/.phems-demo-node.pem"
APP_SECRET = "secrets/sops/demo-github-app-secret.yaml"
DB_SECRET = "secrets/sops/demo-db-login-secret.yaml"
HEADER = "apiVersion: fn.aridhia.com/v1alpha1"

FILES = {
    "node-config/github.yaml": f"""{HEADER}
kind: GitProvider
metadata: {{name: github, namespace: fn-operator}}
spec: {{type: github, uri: https://github.com}}
""",
    "node-config/demo-repositories.yaml": f"""{HEADER}
kind: NodeSecret
metadata: {{name: demo-github-app-creds, namespace: fn-operator}}
spec: {{fromSecret: {{name: demo-github-app}}}}
---
{HEADER}
kind: Repository
metadata: {{name: demo-trigger-repo, namespace: fn-operator}}
spec: {{type: trigger, uri: {TRIGGER}, secret: demo-github-app-creds}}
---
{HEADER}
kind: Repository
metadata: {{name: demo-results-repo, namespace: fn-operator}}
spec: {{type: results, uri: {RESULTS}, secret: demo-github-app-creds}}
""",
    "node-config/demo-dataset.yaml": f"""{HEADER}
kind: NodeSecret
metadata: {{name: demo-db-creds, namespace: fn-operator}}
spec: {{fromSecret: {{name: demo-db-login}}}}
---
{HEADER}
kind: Dataset
metadata: {{name: demo-db, namespace: fn-operator}}
spec: {{type: postgres, host: db-datasets.projects.svc, port: 5432, readSchema: cdm, writeSchema: results, secret: demo-db-creds}}
""",
    "node-config/demo-project.yaml": f"""{HEADER}
kind: Project
metadata: {{name: demo-project, namespace: fn-operator}}
spec:
  datasets: [demo-db]
  access: [{{group: /roles/admins, relation: read}}]
  repositories:
    triggers:
      - repository: demo-trigger-repo
        watchDir: specs/
        baseBranch: main
    results:
      repository: demo-results-repo
      targetDir: results/
      baseBranch: main
""",
    APP_SECRET: f"""# The GitHub App's values: the ids are not secret, the private key is read from its file.
apiVersion: v1
kind: Secret
metadata:
  name: demo-github-app
  namespace: fn-operator
type: Opaque
stringData:
  APP_ID: "{APP_ID}"
  INSTALLATION_ID: "{INSTALLATION_ID}"
  PRIVATE_KEY: REPLACE_ME
""",
}


def reset_site_to_install():
    """The site repository's main back to the install pull request's merge (a take of this chapter is repeatable), with no
    branch of this chapter, here or on GitHub."""
    install = gh.out("gh", "pr", "view", gh.pr_number(None), "-R", gh.SLUG, "--json", "mergeCommit", "--jq", ".mergeCommit.oid")
    head = gh.out("gh", "api", f"repos/{gh.SLUG}/branches/main", "--jq", ".commit.sha")
    if head != install:
        prep.run("git", "-C", SITE, "fetch", "-q", "origin", env=gh.git_env())
        prep.run("git", "-C", SITE, "push", "-q", f"--force-with-lease=main:{head}", "origin", f"{install}:refs/heads/main", env=gh.git_env())
    subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{gh.SLUG}/git/refs/heads/{BRANCH}"], capture_output=True)
    prep.run("git", "-C", SITE, "switch", "-q", "--detach", "origin/main", env=gh.git_env())
    prep.run("git", "-C", SITE, "branch", "-q", "-f", "main", "origin/main", env=gh.git_env())
    prep.run("git", "-C", SITE, "switch", "-q", "main", env=gh.git_env())
    subprocess.run(["git", "-C", str(SITE), "branch", "-q", "-D", BRANCH], capture_output=True)


def db_login_file() -> str:
    """The Secret of the demo database's login; the user name is read from the projects release's Secret, the password is
    typed on camera."""
    user = config.kubectl_secret("projects", "db-datasets-demo", "username")
    return f"""apiVersion: v1
kind: Secret
metadata:
  name: demo-db-login
  namespace: fn-operator
type: Opaque
stringData:
  USERNAME: {user}
  PASSWORD: REPLACE_ME
"""


def prepare(rec):
    """Off camera: the node's login, the demo database and the task image (a node's own data, not pull requests), and the
    site repository on main with the config files written but not yet added."""
    login(gitea=False)
    prep.run(FNCLI, "project", "deploy")
    prep.run(FNCLI, "project", "seed", "demo")
    reset_site_to_install()
    for path, text in FILES.items():
        (SITE / path).write_text(text)
    (SITE / DB_SECRET).write_text(db_login_file())


def open_pr_page(page):
    banner = page.get_by_role("link", name="Compare & pull request").first
    if banner.count():
        banner.click()
    else:
        page.goto(f"{gh.URL}/compare/main...{BRANCH}?expand=1")
    page.get_by_role("button", name="Create pull request").first.wait_for(timeout=30000)
    page.wait_for_timeout(2000)
    page.get_by_role("button", name="Create pull request").first.click()
    page.wait_for_url("**/pull/*", wait_until="commit")
    page.wait_for_timeout(2000)


def pr_number(rec) -> str:
    return gh.pr_number(rec, BRANCH)


def project_synced(rec) -> bool:
    """The Project resource is synced and nexus-api lists it by name."""
    if not prep.synced(rec, "projects", ["demo-project"]):
        return False
    token = requests.post(
        f"{config.NEXUS_API}/login", data={"username": config.first_user_email(), "password": config.first_user_password()}
    ).json()["token"]
    projects = requests.get(f"{config.NEXUS_API}/projects", headers={"Authorization": f"Bearer {token}"}).json()
    return "demo-project" in str(projects)


def open_resources(page):
    """From the project list to the Resources tab of the newest project (its id depends on how often the node was reset)."""
    page.locator("tbody tr").last.locator("a").first.click()
    page.wait_for_url("**/projects/*")
    page.goto(page.url.rstrip("/") + "/resources")


def row(name: str) -> str:
    """A permission of the App, in the expanded list on its permissions page."""
    return f"li.Box-row:has(strong:text-is('{name}'))"


class Do:
    def __init__(self, fn):
        self.fn = fn

    def apply(self, page):
        self.fn(page)


GIT_ENV = lambda rec: {**{k: v for k, v in gh.git_env().items() if k.startswith("GIT_")}, "GIT_PAGER": "cat"}  # noqa: E731


def diff(id: str, caption: str, file: str, first: bool = False):
    commands = [f"git add -N node-config && git diff {file}"]
    if first:
        commands.insert(0, f"git switch -c {BRANCH}")
    return term(id, caption, commands, workdir=SITE, env=GIT_ENV, seconds_per_command=6)


STEPS = [
    action("prepare", prepare),
    # 6.1
    browser(
        "repositories",
        "The project's trigger and results repositories",
        TRIGGER,
        [Highlight("span:text-is('Private')"), Hold(3), Goto(RESULTS), Highlight("span:text-is('Private')"), Hold(3)],
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    browser(
        "app",
        "A GitHub App for the node. It needs: Contents and Pull requests, read and write",
        APP_PAGE,
        [
            Highlight("text=App ID"),
            Hold(3),
            Goto(f"{APP_PAGE}/permissions"),
            Do(lambda page: page.get_by_text("Repository permissions").first.click()),
            Highlight(row("Contents")),
            Hold(3),
            Highlight(row("Pull requests")),
            Hold(3),
        ],
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    browser(
        "installation",
        "Installed on just those two repositories",
        f"https://github.com/organizations/{gh.ORG}/settings/installations/{INSTALLATION_ID}",
        [Highlight(".integrations-repository-picker"), Hold(4)],
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    # 6.2
    diff("git-provider", "The git host: GitHub", "node-config/github.yaml", first=True),
    diff("repositories-file", "The two repositories; the app's key is referenced by Secret name", "node-config/demo-repositories.yaml"),
    diff("dataset-file", "The dataset: the site's database", "node-config/demo-dataset.yaml"),
    diff("project-file", "The project and what it may use", "node-config/demo-project.yaml"),
    # 6.3
    term(
        "secrets",
        "The app's key and the database login, encrypted",
        lambda rec: [
            f"grep -v '^#' {APP_SECRET}",
            f'yq -i ".stringData.PRIVATE_KEY = load_str(\\"{PEM}\\")" {APP_SECRET}',
            f"grep -v '^#' {DB_SECRET}",
            f"set-password {DB_SECRET}\n{config.kubectl_secret('projects', 'db-datasets-demo', 'password')}",
            f"sops -e -i {APP_SECRET}",
            f"sops -e -i {DB_SECRET}",
            f"grep -v '^#' {APP_SECRET} | cut -c1-70",
            f"sed -i 's/- superuser-secret.yaml/&\\n  - demo-github-app-secret.yaml\\n  - demo-db-login-secret.yaml/' secrets/sops/kustomization.yaml",
            "git diff secrets/sops/kustomization.yaml",
        ],
        workdir=SITE, env=GIT_ENV, seconds_per_command=2.5, typing=25, secret=True,
    ),
    term(
        "kustomization",
        "Include the config in what Flux applies",
        [
            "sed -i 's|^  - helmrelease.yaml|&\\n  - node-config/github.yaml\\n  - node-config/demo-repositories.yaml\\n  - node-config/demo-dataset.yaml\\n  - node-config/demo-project.yaml|' kustomization.yaml",
            "git diff kustomization.yaml",
        ],
        workdir=SITE, env=GIT_ENV, seconds_per_command=5, typing=25,
    ),
    # 6.4
    term(
        "push",
        "The project, as a pull request",
        [f'git add -A && git commit -qm "Add the demo project"', f"git push -q -u origin {BRANCH}"],
        workdir=SITE, env=GIT_ENV, seconds_per_command=3,
    ),
    browser(
        "pull-request",
        "The project, as a pull request",
        gh.URL,
        [Do(open_pr_page), Hold(3)],
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    wait_until("checks", lambda rec: gh.checks_done(rec, BRANCH), timeout=300),
    browser(
        "merge",
        "Merged",
        lambda rec: f"{gh.URL}/pull/{pr_number(rec)}",
        gh.merge_actions(),
        state=gh.GITHUB_STATE, signed_in=False,
    ),
    wait_until("project-synced", project_synced, timeout=900),
    # 6.5
    browser(
        "resources",
        "Created by the nexus operator from the merged files",
        f"{config.NEXUS_UI}/projects",
        [
            WaitFor("tbody tr"),
            Highlight("tbody tr", -1),
            Hold(3),
            Do(open_resources),
            WaitFor("section.mb-10"),
            Highlight("section.mb-10:has-text('Trigger repositories')"),
            Hold(3),
            Highlight("section.mb-10:has-text('Results repositories')"),
            Hold(3),
            Highlight("section.mb-10:has-text('Datasets')"),
            Hold(3),
        ],
    ),
]
