"""The site repository (fn-site on Docker Gitea, which stands in for GitHub) as a site changes it: a clone, a branch, a
pull request, a merge. Flux applies what is merged into main. Each step finds its pull request by branch name."""
import base64
import os
import shutil
import subprocess
import time
from pathlib import Path

import requests

from scripts.demo import config
from scripts.demo.prep import GLOBAL_FILES, run

CLONE = config.HOME / "site"
NODE_CONFIG_TEMPLATE = config.ROOT / "scripts" / "demo" / "node-config"
INSTALL = "install-federated-node"
GLOBAL = "global-node-config"
PROJECT = "demo-project"
GLOBAL_TITLE = "Connect the node's git host and repositories"
PROJECT_TITLE = "Add the demo project"
TOP_KUSTOMIZATION = CLONE / "kustomization.yaml"
NODE_CONFIG = CLONE / "node-config"


def git_settings() -> dict:
    """The git settings that sign this site's admin in and set the commit author, as git's own GIT_CONFIG_* variables,
    so a terminal on camera can run plain `git clone` and `git push` and no credential is ever typed or shown."""
    user, password = config.site_auth()
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    settings = {
        "http.extraHeader": f"Authorization: Basic {token}",
        "user.name": "site-admin",
        "user.email": "site-admin@example.org",
    }
    env = {"GIT_CONFIG_COUNT": str(len(settings))}
    for index, (key, value) in enumerate(settings.items()):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


def git(*args):
    run("git", "-C", CLONE, *args, env={**os.environ, **git_settings()})


def clone(rec):
    """A local clone of the site repository (main holds only the pull request checks)."""
    shutil.rmtree(CLONE, ignore_errors=True)
    CLONE.parent.mkdir(parents=True, exist_ok=True)
    CLONE.mkdir()
    run("git", "-C", CLONE, "init", "-q", "-b", "main")
    run("git", "-C", CLONE, "remote", "add", "origin", f"{config.SITE_GITEA}/{config.GITEA_ADMIN}/{config.SITE_REPO}.git")
    git("pull", "-q", "origin", "main")


def new_branch(branch: str):
    git("fetch", "-q", "origin", "main")
    git("checkout", "-q", "-B", branch, "origin/main")


def push(branch: str, message: str):
    git("add", "-A", ".")
    git("commit", "-q", "-m", message)
    git("push", "-q", "--force-with-lease", "-u", "origin", branch)


def open_pr(branch: str, title: str, body: str):
    """Open the pull request; one left open from a failed run of the chapter is closed first, so a re-run starts clean."""
    auth = config.site_auth()
    for pull in requests.get(f"{config.SITE_API}/pulls", params={"state": "open"}, auth=auth).json():
        if pull["head"]["ref"] == branch:
            requests.patch(f"{config.SITE_API}/pulls/{pull['number']}", json={"state": "closed"}, auth=auth).raise_for_status()
    response = requests.post(
        f"{config.SITE_API}/pulls", json={"title": title, "body": body, "head": branch, "base": "main"}, auth=config.site_auth()
    )
    response.raise_for_status()


def pr_number(branch: str, state: str = "open") -> int:
    """The number of the pull request from BRANCH; state "all" also finds closed and merged ones."""
    pulls = requests.get(f"{config.SITE_API}/pulls", params={"state": state, "base": "main"}, auth=config.site_auth()).json()
    return next(p["number"] for p in pulls if p["head"]["ref"] == branch)


def reconcile():
    """Have Flux fetch main now rather than at its next interval."""
    run("flux", "reconcile", "kustomization", config.SITE_REPO, "-n", "flux-system", "--with-source")


def merge_pr(branch: str):
    """Merge the open pull request of BRANCH, then have Flux fetch main now rather than at its next interval."""
    auth = config.site_auth()
    number = pr_number(branch)
    requests.post(
        f"{config.SITE_API}/pulls/{number}/merge", json={"Do": "merge", "MergeMessageField": "Merge pull request"}, auth=auth
    ).raise_for_status()
    while not requests.get(f"{config.SITE_API}/pulls/{number}", auth=auth).json()["merged"]:
        time.sleep(2)
    reconcile()


# site-example/kind's values without its dev image pins (the images are then the published chart's, at its appVersion),
# the sections that leaves empty, and with the node's own Gitea on
SITE_VALUES = (
    'del(.. | select(tag == "!!map" and has("image") and (.image | tag) == "!!str" and (.image | test("^localhost:5001/")))'
    ' | (.image, .tag))'
    ' | del(.. | select(tag == "!!map" and length == 0)) | del(.. | select(tag == "!!map" and length == 0))'
    ' | .gitea.enabled = true'
    ' | . head_comment = "This site\'s values: a kind cluster with the node\'s own Postgres and Gitea."'
)


def site_values() -> str:
    """This site's values: site-example/kind's (the kind cluster: in-cluster Postgres and Gitea, local storage), less its
    dev image pins."""
    return subprocess.run(
        ["yq", SITE_VALUES, config.ROOT / "site-example" / "kind" / "values.yaml"], check=True, capture_output=True, text=True
    ).stdout


def prepare_template(dest: Path):
    """The template in DEST set up for this site, as its install pull request: the published chart version, this
    site's values, the cluster's age key, the first user and the superuser as SOPS-encrypted Secrets, and the release
    and Secrets listed for Flux."""
    release = dest / "helmrelease.yaml"
    release.write_text(release.read_text().replace('version: "REPLACE_ME"', f'version: "{config.chart_version()}"'))
    (dest / "values.yaml").write_text(site_values())
    kustomization = dest / "kustomization.yaml"
    kustomization.write_text(
        kustomization.read_text().replace("  # - helmrelease.yaml\n", "  - helmrelease.yaml\n").replace("  # - secrets/sops\n", "  - secrets/sops\n")
    )
    public_key = subprocess.run(
        ["age-keygen", "-y", config.ROOT / "bootstrap" / "sops" / "kind-fn.agekey"], check=True, capture_output=True, text=True
    ).stdout.strip()
    sops_config = dest / ".sops.yaml"
    sops_config.write_text(sops_config.read_text().replace("AGE_PUBLIC_KEY", public_key))
    secrets = dest / "secrets" / "sops"
    for name, user, password in (
        ("first-user-secret.yaml", config.first_user_email(), config.first_user_password()),
        ("superuser-secret.yaml", config.dev_env("KEYCLOAK_SUPERUSER_USERNAME"), config.dev_env("KEYCLOAK_SUPERUSER_PASSWORD")),
    ):
        fields = ("EMAIL", "PASSWORD") if name.startswith("first") else ("USERNAME", "PASSWORD")
        run("yq", "-i", f".stringData.{fields[0]} = strenv(A) | .stringData.{fields[1]} = strenv(B)", secrets / name,
            env={**os.environ, "A": user, "B": password})
        run("sops", "--config", sops_config, "encrypt", "-i", secrets / name)


def copy_template(rec):
    """The prepared template in the clone, on the install branch."""
    new_branch(INSTALL)
    prepare_template(CLONE)  # the clone is of main: the imported template


INSTALL_TITLE = "Install the Federated Node"
INSTALL_BODY = "The node, its Keycloak and Dagster, from the chart in the registry."


def open_install_pr(rec):
    push(INSTALL, INSTALL_TITLE)
    open_pr(INSTALL, INSTALL_TITLE, INSTALL_BODY)


def merge_install_pr(rec):
    merge_pr(INSTALL)


def list_in_kustomization(path, entry: str, after: str):
    text = path.read_text()
    path.write_text(text.replace(after, after + f"  - {entry}\n"))


def open_global_pr(rec):
    """The node's own config, not any project's: the git provider, the trigger and results repositories, their NodeSecrets."""
    new_branch(GLOBAL)
    NODE_CONFIG.mkdir(exist_ok=True)  # the template has an example gitea.yaml, which this one replaces
    for name in GLOBAL_FILES:
        shutil.copy(NODE_CONFIG_TEMPLATE / name, NODE_CONFIG / name)
    (NODE_CONFIG / "kustomization.yaml").write_text(
        "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n"
        + "".join(f"  - {name}\n" for name in GLOBAL_FILES)
    )
    list_in_kustomization(TOP_KUSTOMIZATION, "node-config", "  - secrets/sops\n")
    push(GLOBAL, GLOBAL_TITLE)
    open_pr(GLOBAL, GLOBAL_TITLE, "Gitea as the git provider, and the trigger and results repositories. Tokens are not in git: each repository names its Secret.")


def merge_global_pr(rec):
    merge_pr(GLOBAL)


def open_project_pr(rec):
    new_branch(PROJECT)
    shutil.copy(NODE_CONFIG_TEMPLATE / "demo-project.yaml", NODE_CONFIG / "demo-project.yaml")
    list_in_kustomization(NODE_CONFIG / "kustomization.yaml", "demo-project.yaml", "resources:\n")
    push(PROJECT, PROJECT_TITLE)
    open_pr(PROJECT, PROJECT_TITLE, "A project with the demo dataset and the two repositories.")


def merge_project_pr(rec):
    merge_pr(PROJECT)


DISABLE = "disable-demo-project"


def open_disable_pr(rec):
    """One line: the demo project's enabled false."""
    new_branch(DISABLE)
    path = NODE_CONFIG / "demo-project.yaml"  # one added line in the diff: yq would realign the comments
    path.write_text(path.read_text().replace("\nspec:\n", "\nspec:\n  enabled: false\n", 1))
    push(DISABLE, "Switch the demo project off")
    open_pr(DISABLE, "Switch the demo project off", "The node stops watching it; its tasks and results stay.")


def merge_disable_pr(rec):
    merge_pr(DISABLE)
