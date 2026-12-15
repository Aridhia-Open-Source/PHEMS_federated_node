"""Off-camera calls to the node: make a trigger pull request, and poll for the task and its results pull request."""
import base64
import json
import time
import uuid

import requests

from scripts.demo import config

TRIGGER_FILE = '{"spec": {"image": "localhost:5001/demo-fn:latest", "env": {}}}'
# The task API takes the trigger file's spec plus a name (a pull request's task is named <project>:PR#<number>)
API_TASK = {**json.loads(TRIGGER_FILE)["spec"], "name": "demo-analysis"}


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


def first_admin_session() -> requests.Session:
    """nexus-api signed in as the first admin, who holds execute on the demo project and dataset (site repository)."""
    token = requests.post(
        f"{config.NEXUS_API}/login", data={"username": config.first_user_email(), "password": config.first_user_password()}
    ).json()["token"]
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {token}"
    return session


def submit_api_task(rec):
    """POST the trigger file's spec to the task API, as the first admin; the task id goes in rec.state["api_task"]."""
    response = first_admin_session().post(
        f"{config.NEXUS_API}/projects/{config.project_id()}/tasks", json=API_TASK
    )
    if response.status_code != 201:
        raise RuntimeError(f"the task API refused the demo spec: {response.status_code} {response.text}")
    rec.state["api_task"] = response.json()["id"]


def api_task_delivered(rec) -> bool:
    """True once the API task is SUCCESS and its results pull request is open with spec.json ({"spec": ...}) and
    run.json (trigger null) under <target_dir>/api/<task id>/."""
    task_id = rec.state["api_task"]
    task = first_admin_session().get(f"{config.NEXUS_API}/projects/{config.project_id()}/tasks/{task_id}").json()
    if task["status"] in ("FAILED", "ERROR", "CANCELLED"):
        raise RuntimeError(f"API task {task_id} ended {task['status']}")
    if task["status"] != "SUCCESS":
        return False
    session = gitea_session()
    repo = gitea_api(config.RESULTS_REPO)
    pulls = session.get(f"{repo}/pulls", params={"state": "open"}).json()
    folder = f"results/api/{task_id}/"
    for pull in pulls:
        files = [f["filename"] for f in session.get(f"{repo}/pulls/{pull['number']}/files").json()]
        if any(name.startswith(folder) for name in files):
            branch = pull["head"]["ref"]
            spec = json.loads(session.get(f"{repo}/raw/{folder}spec.json", params={"ref": branch}).text)
            run_record = json.loads(session.get(f"{repo}/raw/{folder}run.json", params={"ref": branch}).text)
            if "spec" not in spec or run_record.get("trigger") is not None:
                raise RuntimeError(f"API task {task_id}: spec.json or run.json is not an API task's: {spec} {run_record}")
            rec.state["api_results_pr"] = pull["number"]
            return True
    return False


def merge_results_pr(rec):
    """The data controller's merge of the trigger PR's results pull request; asserts it merged."""
    session = gitea_session()
    url = f"{gitea_api(config.RESULTS_REPO)}/pulls/{rec.state['results_pr']}"
    session.post(f"{url}/merge", json={"Do": "merge"}).raise_for_status()
    if not session.get(url).json()["merged"]:
        raise RuntimeError(f"results pull request {rec.state['results_pr']} did not merge")


def project_disabled(rec) -> bool:
    """True once nexus-api has the demo project switched off."""
    project = first_admin_session().get(f"{config.NEXUS_API}/projects/{config.project_id()}").json()
    return project["enabled"] is False
