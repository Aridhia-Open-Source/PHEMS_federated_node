"""The site repository on GitHub (Aridhia-Open-Source/phems-site-demo, private) and the checks the deploy chapter waits
on. The chapter films each step; this module does only what happens off camera: putting the repository back to the
template, and polling. Nothing here prints a password or token."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

from scripts.demo import config
from scripts.demo.capture.browser import Click, Highlight, Hold
from scripts.demo.prep import helm_release_ready, kubectl_json, run

ORG = "Aridhia-Open-Source"
TEMPLATE = f"{ORG}/phems-deployment-template"
SLUG = f"{ORG}/phems-site-demo"
URL = f"https://github.com/{SLUG}"
BRANCH = "install"
TITLE = "Install the Federated Node"
CLONE = config.DEMO_DIR / "phems-site-demo"
GITHUB_STATE = config.STATE / "github.json"


def out(*cmd) -> str:
    return subprocess.run([str(c) for c in cmd], check=True, capture_output=True, text=True).stdout.strip()


def git_env() -> dict:
    """git signing in through gh's credential helper, so no token is typed or shown."""
    return {
        **os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "!gh auth git-credential",
        "GIT_AUTHOR_NAME": "site-admin", "GIT_COMMITTER_NAME": "site-admin",
        "GIT_AUTHOR_EMAIL": "site-admin@example.org", "GIT_COMMITTER_EMAIL": "site-admin@example.org",
    }


def reset_site_repo(rec):
    """Back to the template as it is now: open pull requests closed, every other branch deleted, and main force-pushed
    (with lease) to the template's files as one fresh initial commit. The repository itself is kept."""
    for number in out("gh", "pr", "list", "-R", SLUG, "--state", "open", "--json", "number", "--jq", ".[].number").split():
        run("gh", "pr", "close", number, "-R", SLUG)
    for branch in out("gh", "api", f"repos/{SLUG}/branches", "--paginate", "--jq", ".[].name").split():
        if branch != "main":
            run("gh", "api", "-X", "DELETE", f"repos/{SLUG}/git/refs/heads/{branch}")
    head = out("gh", "api", f"repos/{SLUG}/branches/main", "--jq", ".commit.sha")
    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "site"
        run("gh", "repo", "clone", TEMPLATE, fresh, "--", "-q")
        shutil.rmtree(fresh / ".git")
        for command in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "Site repository from the template"],
                        ["push", "-q", f"--force-with-lease=main:{head}", URL, "main"]):
            run("git", "-C", fresh, *command, env=git_env())


def pr_number(rec, branch=BRANCH) -> str:
    return out("gh", "pr", "list", "-R", SLUG, "--head", branch, "--state", "all", "--json", "number", "--jq", ".[0].number")


def checks_done(rec, branch=BRANCH) -> bool:
    """The pull request's checks have all finished (passed or not); rec.state["checks"] records which."""
    result = subprocess.run(["gh", "pr", "checks", pr_number(rec, branch), "-R", SLUG, "--json", "state", "--jq", ".[].state"],
                            capture_output=True, text=True)
    states = result.stdout.split()
    if not states or any(s in ("PENDING", "QUEUED", "IN_PROGRESS") for s in states):
        return False
    rec.state["checks"] = "pass" if all(s in ("SUCCESS", "SKIPPED", "NEUTRAL") for s in states) else "fail"
    return True


MERGE_BUTTON = "button:is(:has-text('Squash and merge'), :has-text('Merge pull request'), :has-text('Create a merge commit'))"
CONFIRM_BUTTON = "button:has-text('Confirm')"


class WaitMerged:
    """Waits for GitHub to say the pull request is merged."""

    def apply(self, page):
        page.locator("text=Pull request successfully merged").first.wait_for(timeout=60000)


def merge_actions(title: bool = True) -> list:
    """The data controller's green button on a pull request page: shown, clicked, confirmed (after the title, if TITLE)."""
    lead = [Highlight("h1:visible"), Hold(2)] if title else []
    return lead + [Highlight(MERGE_BUTTON), Hold(2), Click(MERGE_BUTTON), Highlight(CONFIRM_BUTTON), Hold(1.5),
                   Click(CONFIRM_BUTTON), WaitMerged(), Hold(4)]


def node_ready(rec) -> bool:
    """The HelmRelease is Ready and every deployment Available (false until Flux has made the HelmRelease)."""
    try:
        released = helm_release_ready(rec)
    except subprocess.CalledProcessError:
        return False
    return released and all(
        (item["status"].get("availableReplicas") or 0) >= 1
        for namespace in ("fn", "keycloak", "fn-operator")
        for item in kubectl_json("get", "deployment", "-n", namespace)["items"]
    )


def sign_in_works(rec) -> bool:
    """The first user's email and password sign in to nexus-api."""
    try:
        response = requests.post(
            f"{config.NEXUS_API}/login", data={"username": config.first_user_email(), "password": config.first_user_password()}
        )
    except requests.RequestException:
        return False
    return response.status_code == 200
