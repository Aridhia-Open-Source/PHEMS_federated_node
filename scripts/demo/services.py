"""Off-camera calls to the node and its git host: find the trigger and results pull requests of a project run, merge
the results one, and read the Dagster runs."""
import requests

from scripts.demo import config


def gitea_session() -> requests.Session:
    session = requests.Session()
    session.auth = config.site_auth()
    return session


def gitea_api(path: str) -> str:
    return f"{config.GITEA}/api/v1/repos/{config.GITEA_ADMIN}/{path}"


def trigger_pr_number() -> int:
    """The newest pull request of the trigger repository (the one mise run project run opened and merged)."""
    pulls = gitea_session().get(gitea_api(f"{config.TRIGGER_REPO}/pulls"), params={"state": "all"}).json()
    return pulls[0]["number"]


def results_pr_opened(rec) -> bool:
    """True once the results pull request of the trigger pull request is open; the numbers go in rec.state."""
    pr = trigger_pr_number()
    pulls = gitea_session().get(gitea_api(f"{config.RESULTS_REPO}/pulls"), params={"state": "open"}).json()
    opened = [p for p in pulls if f"PR{pr} - task" in p["title"]]
    if not opened:
        return False
    rec.state["pr"] = pr
    rec.state["results_pr"] = opened[0]["number"]
    return True


def results_pr_number() -> int:
    """The open results pull request (the node opens one at a time)."""
    pulls = gitea_session().get(gitea_api(f"{config.RESULTS_REPO}/pulls"), params={"state": "open"}).json()
    return pulls[0]["number"]


def newest_run_id(job: str) -> str:
    """The id of the newest Dagster run of the job."""
    query = '{runsOrError(filter: {pipelineName: "%s"}, limit: 1) {... on Runs {results {runId}}}}' % job
    response = requests.post(f"{config.DAGSTER}/graphql", json={"query": query}, timeout=30)
    response.raise_for_status()
    return response.json()["data"]["runsOrError"]["results"][0]["runId"]


def merge_results_pr(rec):
    """The data controller's merge of the trigger PR's results pull request; asserts it merged."""
    session = gitea_session()
    url = f"{gitea_api(config.RESULTS_REPO)}/pulls/{rec.state['results_pr']}"
    session.post(f"{url}/merge", json={"Do": "merge"}).raise_for_status()
    if not session.get(url).json()["merged"]:
        raise RuntimeError(f"results pull request {rec.state['results_pr']} did not merge")
