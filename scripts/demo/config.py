"""Paths, service addresses and where the demo gets its credentials (always from the cluster, never typed on camera)."""
import base64
import json
import os
import subprocess
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
BIN = HOME / "bin"
PYTHON = HOME / "venv" / "bin" / "python"
CLIPS = HOME / "clips"
CHAPTERS = HOME / "chapters"
STATE = HOME / "state"
FRAMES = HOME / "frames"
STORAGE_STATE = STATE / "browser.json"
SITE_STORAGE_STATE = STATE / "site-browser.json"
DEMO_DIR = Path("/tmp/demo-site")  # the clean working directory the terminal clips start in

WIDTH = 1920
HEIGHT = 1080
FPS = 30
HOLD_SECONDS = 1.5
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# The port-forwards of the node's services (prep.port_forwards). Localhost:4000 is Docker Gitea, the site's git host
# (it stands in for GitHub); the node's own Gitea, with the trigger and results repositories, is on 4001.
NODE_GITEA_PORT = 4001
GITEA = f"http://localhost:{NODE_GITEA_PORT}"
SITE_GITEA = "http://localhost:4000"
SITE_REPO = "fn-site"
# The public site template the site repository is imported from, and the published chart version the install runs
TEMPLATE_URL = "https://github.com/Aridhia-Open-Source/phems-deployment-template"
SITE_API = f"{SITE_GITEA}/api/v1/repos/gitea_admin/{SITE_REPO}"
NEXUS_UI = "http://localhost:8088/nexus-ui"
NEXUS_API = "http://localhost:5000"
DAGSTER = "http://localhost:3000"
DOCS_PORT = 8001
DOCS = f"http://localhost:{DOCS_PORT}/PHEMS_federated_node/docs/main"  # the 2.x docs, served by prep.docs_serve

GITEA_ADMIN = "gitea_admin"
FN_USER = "dagster"
PROJECT = "demo-gitea"
PROJECT_ID = 1
TRIGGER_REPO = "demo-trigger-repo"
RESULTS_REPO = "demo-results-repo"


def kubectl_secret(namespace: str, name: str, key: str) -> str:
    out = subprocess.run(
        ["kubectl", "get", "secret", name, "-n", namespace, "-o", "json"], check=True, capture_output=True, text=True
    ).stdout
    return base64.b64decode(json.loads(out)["data"][key]).decode()


def gitea_password() -> str:
    return kubectl_secret("fn", "gitea-admin", "password")


def fn_password() -> str:
    return kubectl_secret("keycloak", "dagster-keycloak-creds", "DAGSTER_KC_PASSWORD")


def site_password() -> str:
    """The Docker Gitea admin's password (scripts/gitea_bootstrap.sh)."""
    return (ROOT / ".local" / "gitea" / "admin-password").read_text().strip()


def site_auth() -> tuple:
    return (GITEA_ADMIN, site_password())


def dev_env(name: str) -> str:
    """A value of .dev.env, read the way the repo's scripts read it."""
    return subprocess.run(
        ["bash", "-c", f'source scripts/load_env.sh && printf %s "${{{name}}}"'], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def first_user_email() -> str:
    return dev_env("KEYCLOAK_FIRST_USER_EMAIL")


def first_user_password() -> str:
    return dev_env("KEYCLOAK_FIRST_USER_PASSWORD")


def project_id(name: str = PROJECT) -> int:
    """The id nexus-api gave the named project (it depends on how often the node was reset)."""
    token = requests.post(f"{NEXUS_API}/login", data={"username": first_user_email(), "password": first_user_password()}).json()["token"]
    projects = requests.get(f"{NEXUS_API}/projects", headers={"Authorization": f"Bearer {token}"}).json()
    return next(p["id"] for p in projects["items"] if p["name"] == name)


def chart_version() -> str:
    """The published chart version to install (a dagster-snapshot or release build on ghcr.io), from FN_DEMO_CHART_VERSION."""
    version = os.environ.get("FN_DEMO_CHART_VERSION")
    if not version:
        raise SystemExit("set FN_DEMO_CHART_VERSION to the published chart version to install, e.g. 2.0.0-dagster-snapshot.N")
    return version
