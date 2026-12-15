"""Paths, service addresses and where the demo gets its credentials (always from the cluster, never typed on camera)."""
import os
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

# Localhost:4000 is the Docker Gitea (mise run gitea up): the site repository, and every project's trigger and results
# repositories, are in it. The port-forwards of the node's services are made by prep.port_forwards.
GITEA = "http://localhost:4000"
SITE_GITEA = GITEA
SITE_REPO = "fn-site"
SITE_URL = f"{SITE_GITEA}/gitea_admin/{SITE_REPO}"
# The public site template, its overlay for the kind cluster, and the project the demo adds (a git repository and the
# branch of it that has projects/demo)
TEMPLATE_URL = "https://github.com/Aridhia-Open-Source/phems-deployment-template"
SITE_OVERLAY = "site-example/kind"
ADMIN_EMAIL = "admin@fn.local"
FIRST_USER_PASSWORD_FILE = STATE / "first-user-password"
AGE_KEY_FILE = ROOT / "bootstrap" / "sops" / f"{SITE_REPO}.agekey"  # made by flux site create
PROJECT_SOURCE = os.environ.get("FN_DEMO_PROJECT_SOURCE", "https://github.com/Aridhia-Open-Source/PHEMS_federated_node")
PROJECT_REF = os.environ.get("FN_DEMO_PROJECT_REF", "main")
PROJECT_SPEC = "projects/demo/examples/specs/demo.json"
NEXUS_UI = "http://localhost:8088/nexus-ui"
NEXUS_API = "http://localhost:5000"
DAGSTER = "http://localhost:3000"
DOCS_PORT = 8001
DOCS = f"http://localhost:{DOCS_PORT}/PHEMS_federated_node/docs/main"  # the 2.x docs, served by prep.docs_serve

GITEA_ADMIN = "gitea_admin"
PROJECT = "demo"
TRIGGER_REPO = "demo-trigger"
RESULTS_REPO = "demo-results"


def site_password() -> str:
    """The Docker Gitea admin's password (scripts/gitea_bootstrap.sh)."""
    return (ROOT / ".local" / "gitea" / "admin-password").read_text().strip()


def site_auth() -> tuple:
    return (GITEA_ADMIN, site_password())


def first_user_email() -> str:
    return ADMIN_EMAIL


def first_user_password() -> str:
    """The password flux site create generated for the first user (it prints it once; prep.keep_first_user_password keeps it)."""
    return FIRST_USER_PASSWORD_FILE.read_text().strip()


def project_id(name: str = PROJECT) -> int:
    """The id nexus-api gave the named project (it depends on how often the node was reset)."""
    token = requests.post(f"{NEXUS_API}/login", data={"username": first_user_email(), "password": first_user_password()}).json()["token"]
    projects = requests.get(f"{NEXUS_API}/projects", headers={"Authorization": f"Bearer {token}"}).json()
    return next(p["id"] for p in projects["items"] if p["name"] == name)
