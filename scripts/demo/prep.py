"""Off-camera preparation: reset the cluster to "empty, Flux installed and pointed at the site repository", the node's
port-forwards, and what no pull request can do (the demo data, the task image, the trigger and results repositories
with their tokens). Everything calls the repo's own scripts."""
import json
import os
import subprocess
import time
import urllib.request

import requests

from scripts.demo import config

FORWARDS = [
    ("fn", "dagster-webserver", "3000:80"),
    ("fn", "nexus-api", "5000:5000"),
    ("fn", "nexus-ui", "8088:80"),
    ("fn", "gitea", f"{config.NODE_GITEA_PORT}:4000"),
]
CREDS_SECRETS = ["demo-trigger-repo-creds", "demo-results-repo-creds"]
GLOBAL_FILES = ["gitea.yaml", "demo-repositories.yaml", "demo-dataset.yaml"]


def run(*cmd, **options):
    subprocess.run([str(c) for c in cmd], cwd=config.ROOT, check=True, **options)


def kubectl_json(*args) -> dict:
    out = subprocess.run(["kubectl", *args, "-o", "json"], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def stop_port_forwards(port: int):
    """Stop the kubectl port-forward that holds a local port (only that one; other clusters' forwards stay)."""
    out = subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout
    pids = {line.split("pid=")[1].split(",")[0] for line in out.splitlines() if "kubectl" in line}
    for pid in pids:
        run("kill", pid)
    time.sleep(1)


def remove_node_config():
    """Every node config resource deleted while the operator still runs. purge keeps them (they are custom resources
    in kept namespaces), and the next install would sync the old project and datasets back into the new node."""
    if subprocess.run(["kubectl", "get", "namespace", "flux-system"], capture_output=True).returncode != 0:
        return
    run("flux", "suspend", "kustomization", config.SITE_REPO, "-n", "flux-system")
    kinds = subprocess.run(
        ["kubectl", "api-resources", "--api-group=fn.aridhia.com", "-o", "name"], check=True, capture_output=True, text=True
    ).stdout.split()
    if kinds:
        run("kubectl", "delete", ",".join(kinds), "-A", "--all", "--timeout=5m")


def reset(rec):
    """Remove Flux, the releases and their data; Docker Gitea up with a site repository whose main is only the CI
    checks; Flux installed and pointed at it; the chart in the local registry."""
    for port in (3000, 5000, 8088, config.NODE_GITEA_PORT, 4000):
        stop_port_forwards(port)
    run("scripts/gitea_bootstrap.sh")
    remove_node_config()
    run("scripts/flux.sh", "purge")
    # purge leaves the Secrets that fncli wrote in fn-operator: they hold tokens of a Gitea that is gone
    run("kubectl", "delete", "secret", "-n", "fn-operator", *CREDS_SECRETS, "--ignore-not-found")
    run("scripts/flux.sh", "up")
    # The chart's in-cluster Gitea takes its admin password from this Secret: the Docker Gitea admin's, as in
    # scripts/e2e_flux.sh, so one password serves both
    secret = subprocess.run(
        ["kubectl", "create", "secret", "generic", "gitea-admin", "-n", "fn", f"--from-literal=password={config.site_password()}",
         "--dry-run=client", "-o", "yaml"], check=True, capture_output=True, text=True,
    ).stdout
    run("kubectl", "apply", "-f", "-", input=secret, text=True)
    import_template()


def import_template():
    """fn-site as a site makes it: Gitea's import of the public template (flux up seeded it from the template and site-example/kind)."""
    auth = config.site_auth()
    requests.delete(config.SITE_API, auth=auth).raise_for_status()
    requests.post(
        f"{config.SITE_GITEA}/api/v1/repos/migrate",
        json={"clone_addr": config.TEMPLATE_URL, "repo_name": config.SITE_REPO, "repo_owner": config.GITEA_ADMIN,
              "service": "git", "private": True},
        auth=auth,
    ).raise_for_status()
    run("flux", "reconcile", "source", "git", config.SITE_REPO, "-n", "flux-system")


def port_forwards(rec):
    """Port-forwards of the node's services, for the rest of the run (Docker Gitea has localhost:4000)."""
    for namespace, service, ports in FORWARDS:
        stop_port_forwards(int(ports.split(":")[0]))
        subprocess.Popen(
            ["kubectl", "port-forward", "-n", namespace, f"svc/{service}", ports],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    time.sleep(3)


def node_data(rec):
    """The demo database, its Dataset, the task image, and the Gitea repositories with the Secrets holding their
    tokens (the NodeSecrets of the global pull request read them). Not pull requests: a node's own data and its git
    host's tokens are made where they live."""
    run("fncli", "project", "deploy", "--no-node-config")  # the dataset comes by the global pull request
    run("fncli", "project", "seed", "demo")
    tags = requests.get("http://localhost:5001/v2/demo-fn/tags/list")
    if tags.status_code != 200 or "latest" not in (tags.json().get("tags") or []):
        run("fncli", "project", "build", "demo")
    node_config = config.ROOT / "site-example" / "node-config"
    # Docker Gitea has localhost:4000, so fncli reaches the node's Gitea on its other port
    run("fncli", "gitea", "setup", *[arg for name in GLOBAL_FILES for arg in ("-f", node_config / name)],
        env={**os.environ, "NODE_GITEA_LOCAL_URL": config.GITEA})


def docs_serve(rec):
    """The 2.x docs served locally for the wiki clips (the docs' own mkdocs, in .venv-docs), left running."""
    def answers() -> bool:
        try:
            return urllib.request.urlopen(f"{config.DOCS}/", timeout=3).status == 200
        except OSError:
            return False

    if answers():
        return
    subprocess.Popen(
        [config.ROOT / ".venv-docs" / "bin" / "mkdocs", "serve", "-q", "-f", "docs/versions/2.x/mkdocs.yml", "-a", f"localhost:{config.DOCS_PORT}"],
        cwd=config.ROOT, env={**os.environ, "NO_MKDOCS_2_WARNING": "1"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    while not answers():
        time.sleep(2)


def helm_release_ready(rec) -> bool:
    conditions = kubectl_json("get", "helmrelease", "fn", "-n", "fn")["status"]["conditions"]
    return any(c["type"] == "Ready" and c["status"] == "True" for c in conditions)


def node_up(rec) -> bool:
    """HelmRelease Ready and every deployment Available."""
    if not helm_release_ready(rec):
        return False
    for namespace in ("fn", "keycloak", "fn-operator"):
        for item in kubectl_json("get", "deployment", "-n", namespace)["items"]:
            if (item["status"].get("availableReplicas") or 0) < 1:
                return False
    return True


def ui_up(rec) -> bool:
    """nexus-ui answers on its port-forward."""
    try:
        return urllib.request.urlopen(config.NEXUS_UI.removesuffix("/nexus-ui") + "/", timeout=3).status == 200
    except OSError:
        return False


def first_admin_login_works(rec) -> bool:
    """The first admin (made at install from the first-user Secret) can sign in: Keycloak is ready for the UI shots."""
    try:
        response = requests.post(
            f"{config.NEXUS_API}/login", data={"username": config.first_user_email(), "password": config.first_user_password()}
        )
    except requests.ConnectionError:
        return False
    return response.status_code == 200


def api_login_works(rec) -> bool:
    """The Keycloak user that the UI signs in as exists and its password works (they come after the pods are up)."""
    try:
        response = requests.post(f"{config.NEXUS_API}/login", data={"username": config.FN_USER, "password": config.fn_password()})
    except (subprocess.CalledProcessError, requests.RequestException):
        return False
    return response.status_code == 200


def synced(rec, kind: str, names: list, namespace: str = "fn-operator") -> bool:
    """Every named operator resource is synced."""
    items = kubectl_json("get", kind, "-n", namespace)["items"]
    found = {i["metadata"]["name"] for i in items if i.get("status", {}).get("synced") is True}
    return set(names) <= found


def global_config_synced(rec) -> bool:
    return (
        synced(rec, "gitproviders", ["gitea-local"])
        and synced(rec, "nodesecrets", ["demo-trigger-repo-creds", "demo-results-repo-creds"])
        and synced(rec, "repositories", ["demo-trigger-repo", "demo-results-repo"])
        and synced(rec, "nodesecrets", ["demo-db-dataset-creds"], namespace="projects")
        and synced(rec, "datasets", ["demo-db"], namespace="projects")
    )


def project_visible(rec) -> bool:
    """The Project resource is synced and nexus-api lists it."""
    if not synced(rec, "projects", [config.PROJECT]):
        return False
    token = requests.post(
        f"{config.NEXUS_API}/login", data={"username": config.first_user_email(), "password": config.first_user_password()}
    ).json()["token"]
    project = requests.get(f"{config.NEXUS_API}/projects/{config.PROJECT_ID}", headers={"Authorization": f"Bearer {token}"})
    return project.status_code == 200 and project.json()["name"] == config.PROJECT
