"""Off-camera calls to the node: make a trigger pull request, and poll for the task and its results pull request."""
import base64
import time
import uuid

import requests

from scripts.demo import config

TRIGGER_FILE = '{"spec": {"image": "localhost:5001/demo-fn:latest", "env": {}}}'


def gitea_session() -> requests.Session:
    session = requests.Session()
    session.auth = (config.GITEA_ADMIN, config.gitea_password())
    return session


def gitea_api(path: str) -> str:
    return f"{config.GITEA}/api/v1/repos/{config.GITEA_ADMIN}/{path}"


def open_trigger_pr(rec):
    """A new branch with a new trigger file and a pull request for it; the number goes in rec.state["pr"]."""
    session = gitea_session()
    name = f"pr-{time.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    repo = gitea_api(config.TRIGGER_REPO)
    main_sha = session.get(f"{repo}/branches/main").json()["commit"]["id"]
    session.post(f"{repo}/branches", json={"new_branch_name": name, "old_ref_name": main_sha}).raise_for_status()
    created = session.post(
        f"{repo}/contents/specs/{name}.json",
        json={"branch": name, "content": base64.b64encode(TRIGGER_FILE.encode()).decode(), "message": f"Analysis request {name}"},
    )
    created.raise_for_status()
    pr = session.post(
        f"{repo}/pulls",
        json={"title": "Run the demo analysis", "head": name, "base": "main", "body": "Please run the demo analysis."},
    )
    pr.raise_for_status()
    rec.state["pr"] = pr.json()["number"]


def merge_trigger_pr(rec):
    """The data controller's merge of the trigger pull request (the chapter does it in the browser)."""
    session = gitea_session()
    session.post(
        f"{gitea_api(config.TRIGGER_REPO)}/pulls/{rec.state['pr']}/merge", json={"Do": "merge"}
    ).raise_for_status()


def results_pr_opened(rec) -> bool:
    """True once the task of the trigger PR is SUCCESS and its results pull request is open."""
    pr = rec.state["pr"]
    session = gitea_session()
    pulls = session.get(gitea_api(f"{config.RESULTS_REPO}/pulls"), params={"state": "open"}).json()
    opened = [p for p in pulls if f"PR{pr} - task" in p["title"]]
    if not opened:
        return False
    rec.state["results_pr"] = opened[0]["number"]
    return True


def merge_open_results_prs(rec):
    """Leftover results pull requests of earlier runs, merged so the next one can open (the node opens one at a time)."""
    session = gitea_session()
    repo = gitea_api(config.RESULTS_REPO)
    for pull in session.get(f"{repo}/pulls", params={"state": "open"}).json():
        session.post(f"{repo}/pulls/{pull['number']}/merge", json={"Do": "merge"}).raise_for_status()


def newest_run_id(job: str) -> str:
    """The id of the newest Dagster run of the job."""
    query = '{runsOrError(filter: {pipelineName: "%s"}, limit: 1) {... on Runs {results {runId}}}}' % job
    response = requests.post(f"{config.DAGSTER}/graphql", json={"query": query}, timeout=30)
    response.raise_for_status()
    return response.json()["data"]["runsOrError"]["results"][0]["runId"]
