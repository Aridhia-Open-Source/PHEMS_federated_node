"""Paths, service addresses and where the demo gets its credentials."""
import os
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
STATE = HOME / "state"
STORAGE_STATE = STATE / "browser.json"
DEPLOYMENT_STORAGE_STATE = STATE / "deployment-browser.json"

WIDTH = 1920
HEIGHT = 1080

# Localhost:4000 is the Docker Gitea (mise run gitea up): the deployment repository, and every project's trigger and results
# repositories, are in it. The port-forwards of the node's services are made by prep.port_forwards.
GITEA = "http://localhost:4000"
DEPLOYMENT_GITEA = GITEA
DEPLOYMENT_REPO = "fn-deployment"
DEPLOYMENT_URL = f"{DEPLOYMENT_GITEA}/gitea_admin/{DEPLOYMENT_REPO}"
# The public deployment template, its overlay for the kind cluster, and the project the demo adds (a git repository and the
# branch of it that has projects/demo)
TEMPLATE_URL = "https://github.com/Aridhia-Open-Source/phems-deployment-template"
DEPLOYMENT_OVERLAY = "deployment-example/kind"
ADMIN_EMAIL = "admin@fn.local"
FIRST_USER_PASSWORD_FILE = STATE / "first-user-password"
AGE_KEY_FILE = ROOT / "bootstrap" / "sops" / f"{DEPLOYMENT_REPO}.agekey"  # made by flux deployment create
PROJECT_SOURCE = os.environ.get("FN_DEMO_PROJECT_SOURCE", "https://github.com/Aridhia-Open-Source/PHEMS_federated_node")
PROJECT_REF = os.environ.get("FN_DEMO_PROJECT_REF", "dagster-snapshot")
PROJECT_SPEC = "projects/demo/examples/specs/demo.json"
NEXUS_UI = "http://localhost:8088/nexus-ui"
NEXUS_API = "http://localhost:5000"
DAGSTER = "http://localhost:3000"

GITEA_ADMIN = "gitea_admin"
PROJECT = "demo"
TRIGGER_REPO = "demo-trigger"
RESULTS_REPO = "demo-results"


def deployment_password() -> str:
    """The Docker Gitea admin's password (scripts/gitea_bootstrap.sh)."""
    return (ROOT / ".local" / "gitea" / "admin-password").read_text().strip()


def deployment_auth() -> tuple:
    return (GITEA_ADMIN, deployment_password())


def first_user_email() -> str:
    return ADMIN_EMAIL


def first_user_password() -> str:
    """The password flux deployment create generated for the first user (it prints it once; prep.keep_first_user_password keeps it)."""
    return FIRST_USER_PASSWORD_FILE.read_text().strip()


def project_id(name: str = PROJECT) -> int:
    """The id nexus-api gave the named project (it depends on how often the node was reset)."""
    token = requests.post(f"{NEXUS_API}/login", data={"username": first_user_email(), "password": first_user_password()}).json()["token"]
    projects = requests.get(f"{NEXUS_API}/projects", headers={"Authorization": f"Bearer {token}"}).json()
    return next(p["id"] for p in projects["items"] if p["name"] == name)
