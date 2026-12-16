"""The steps of the run: reset to "no deployment, no node", the setup commands, the node's
port-forwards, and the waits. Everything calls the repo's own scripts (mise run ...)."""
import json
import os
import subprocess
import time
import urllib.request

import requests
import yaml

from scripts.demo import config

FORWARDS = [
    ("fn", "dagster-webserver", "3000:80"),
    ("fn", "nexus-api", "5000:5000"),
    ("fn", "nexus-ui", "8088:80"),
]
CREDS_SECRETS = [f"demo-{kind}-creds" for kind in ("trigger", "results")]
GITEA_REPOS = [config.DEPLOYMENT_REPO, config.TRIGGER_REPO, config.RESULTS_REPO]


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
    """Every node config resource deleted while the operator still runs (Flux suspended, or it applies them again). purge keeps them (they are custom resources
    in kept namespaces), and the next install would sync the old project back into the new node."""
    if subprocess.run(["kubectl", "get", "namespace", "flux-system"], capture_output=True).returncode != 0:
        return
    run("flux", "suspend", "kustomization", "--all", "-n", "flux-system")  # the deployment's and every project's: they apply the config back
    kinds = subprocess.run(
        ["kubectl", "api-resources", "--api-group=fn.aridhia.com", "-o", "name"], check=True, capture_output=True, text=True
    ).stdout.split()
    run("kubectl", "delete", ",".join(kinds), "-A", "--all", "--timeout=5m")


def reset(rec):
    """Back to "the cluster, the images and the Docker Gitea only": port-forwards stopped, Flux and the releases removed
    with their data, and the deployment and the project's repositories deleted (flux deployment create refuses an existing deployment)."""
    for port in (3000, 5000, 8088):
        stop_port_forwards(port)
    remove_node_config()
    run("scripts/flux.sh", "purge")
    # purge leaves the Secrets that fncli wrote in fn-operator: they hold tokens of repositories that are gone
    run("kubectl", "delete", "secret", "-n", "fn-operator", *CREDS_SECRETS, "--ignore-not-found")
    for repo in GITEA_REPOS:
        response = requests.delete(f"{config.GITEA}/api/v1/repos/{config.GITEA_ADMIN}/{repo}", auth=config.deployment_auth())
        if response.status_code != 404:
            response.raise_for_status()
    config.FIRST_USER_PASSWORD_FILE.unlink(missing_ok=True)


def build(rec):
    run("mise", "run", "build")


def gitea_up(rec):
    run("mise", "run", "gitea", "up")


def keep_first_user_password(rec) -> bool:
    """The first user's password, which flux deployment create generates and prints once, read back from the deployment repository
    (the Secret is encrypted for the deployment's age key, as flux up --login reads it) into the state folder (the repo's
    .local, gitignored) for the sign-ins of the recording."""
    encrypted = requests.get(
        f"{config.GITEA}/api/v1/repos/{config.GITEA_ADMIN}/{config.DEPLOYMENT_REPO}/raw/secrets/sops/first-user-secret.yaml",
        auth=config.deployment_auth(),
    )
    if encrypted.status_code == 404:  # Gitea serves the new repository's files a moment after the push
        return False
    encrypted.raise_for_status()
    decrypted = subprocess.run(
        ["sops", "decrypt", "--input-type", "yaml", "--output-type", "yaml", "/dev/stdin"], cwd=config.ROOT, check=True,
        capture_output=True, text=True, input=encrypted.text, env={**os.environ, "SOPS_AGE_KEY_FILE": str(config.AGE_KEY_FILE)},
    ).stdout
    secret = next(d for d in yaml.safe_load_all(decrypted) if d["metadata"]["namespace"] == "keycloak")
    config.STATE.mkdir(parents=True, exist_ok=True)
    config.FIRST_USER_PASSWORD_FILE.write_text(secret["stringData"]["PASSWORD"])
    return True


def deployment_create(rec):
    run("mise", "run", "flux", "deployment", "create", config.DEPLOYMENT_URL, config.TEMPLATE_URL, "--overlay", config.DEPLOYMENT_OVERLAY,
        "--admin-email", config.ADMIN_EMAIL)


def flux_up(rec):
    run("mise", "run", "flux", "up", "--login")


def project_add(rec):
    run("mise", "run", "flux", "project", "add", config.PROJECT, config.PROJECT_SOURCE, "--ref", config.PROJECT_REF)


def project_run(rec):
    run("mise", "run", "project", "run", config.PROJECT, config.PROJECT_SPEC, "--to", "3")  # step 4 merges the results PR: the recording does that


def port_forwards(rec):
    """Port-forwards of the node's services, for the rest of the run (Docker Gitea has localhost:4000)."""
    for namespace, service, ports in FORWARDS:
        stop_port_forwards(int(ports.split(":")[0]))
        subprocess.Popen(
            ["kubectl", "port-forward", "-n", namespace, f"svc/{service}", ports],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    time.sleep(3)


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


def synced(rec, kind: str, names: list, namespace: str = "fn-operator") -> bool:
    """Every named operator resource is synced."""
    items = kubectl_json("get", kind, "-n", namespace)["items"]
    found = {i["metadata"]["name"] for i in items if i.get("status", {}).get("synced") is True}
    return set(names) <= found


def project_visible(rec) -> bool:
    """The Project resource is synced and nexus-api lists it by name."""
    if not synced(rec, "projects", [config.PROJECT]):
        return False
    try:
        config.project_id()
    except StopIteration:
        return False
    return True
