"""Stills for the onboarding story: one PNG per shot (docs/demo/onboarding-story.yaml) in .local/demo/shots/, taken
right after the onboard.py step the shot waits for. No caption or title is drawn: the pictures carry no text of their
own, only the highlight box round what the viewer clicks."""
import json
import re
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from scripts.demo import config, services, site
from scripts.demo.capture import browser as browser_capture
from scripts.demo.capture import terminal as terminal_capture

SHOTS = config.HOME / "shots"

# Only the highlight box of capture/browser.py's overlay: its `ensure` would also draw the caption bar.
BOX_JS = """
(() => {
  const ensure = () => {
    if (document.getElementById('demo-highlight')) return;
    const box = document.createElement('div');
    box.id = 'demo-highlight';
    box.style.cssText = 'position:fixed;display:none;z-index:2147483646;pointer-events:none;'
      + 'border:6px solid #ffd400;border-radius:10px;box-shadow:0 0 0 4px #111,0 0 30px 8px #ffd400;';
    document.documentElement.appendChild(box);
  };
  window.demoClearHighlight = () => { ensure(); document.getElementById('demo-highlight').style.display = 'none'; };
})();
"""

SITE_BRANCHES = {
    "install-federated-node": site.INSTALL,
    "global-node-config": site.GLOBAL,
    "demo-project": site.PROJECT,
    "disable-project": site.DISABLE,
}
PLACEHOLDER = re.compile(r"\{(project_id|pr:[\w-]+)\}")
TEMPLATE_URL = "https://github.com/Aridhia-Open-Source/phems-deployment-template"
TASK_POST = "#operations-tasks-post_tasks_projects__project_id__tasks_post"

logged_in = set()


def pr_for(key: str, rec) -> int:
    if key in SITE_BRANCHES:
        return site.pr_number(SITE_BRANCHES[key], "all")
    return rec.state[{"trigger": "pr", "results": "results_pr", "api-results": "api_results_pr"}[key]]


def fill_url(url: str, rec) -> str:
    def value(match):
        key = match.group(1)
        return str(config.project_id()) if key == "project_id" else str(pr_for(key.removeprefix("pr:"), rec))

    return PLACEHOLDER.sub(value, url)


def fill_clone_url(page):
    """The template's URL, and the name the site gives its repository (Gitea suggests the template's)."""
    page.fill("#clone_addr", TEMPLATE_URL)
    page.locator("#clone_addr").blur()  # Gitea fills the name in from the URL on change; ours replaces it
    page.fill("#repo_name", config.SITE_REPO)


def try_out_task_post(page):
    """The task API's page with the operation open and its body filled in (not executed)."""
    operation = page.locator(TASK_POST)
    operation.wait_for(state="visible", timeout=30000)
    if not page.locator(f"{TASK_POST}.is-open").count():
        operation.locator(".opblock-summary").click()
    operation.locator("button:has-text('Try it out')").click()
    operation.locator("input[placeholder='project_id']").fill(str(config.project_id()))
    body = operation.locator("textarea.body-param__text")
    body.fill(json.dumps(services.API_TASK, indent=2))
    # A short body box and no description: the heading (POST /projects/{project_id}/tasks) stays in view when the
    # highlight centres the Execute button
    body.evaluate("e => { e.style.height = '150px'; e.style.minHeight = '150px'; }")
    operation.locator(".opblock-description-wrapper").first.evaluate("e => e.style.display = 'none'")


PREPARE = {"template-migrate": fill_clone_url, "api-task-post": try_out_task_post}


def storage_state(shot: dict):
    """The saved browser state the shot's page needs: the site's Gitea and the node's have their own."""
    if shot["source"] == "gitea":
        return str(config.SITE_STORAGE_STATE if shot["url"].startswith(config.SITE_GITEA) else config.STORAGE_STATE)
    if shot["source"] == "dagster" or (shot["source"] == "nexus-ui" and shot.get("signed_in", True)):
        return str(config.STORAGE_STATE)
    return None


def log_in(shots: list):
    """Sign in off camera, once per run, to what these shots need (before a browser is open: login has its own)."""
    if "site" not in logged_in and any(s["source"] == "gitea" and s["url"].startswith(config.SITE_GITEA) for s in shots):
        browser_capture.login_site()
        logged_in.add("site")
    if "node" not in logged_in and any(storage_state(s) == str(config.STORAGE_STATE) for s in shots):
        browser_capture.login()
        logged_in.add("node")


def browser_still(browser, shot: dict, rec):
    context = browser.new_context(
        viewport={"width": config.WIDTH, "height": config.HEIGHT}, bypass_csp=True, storage_state=storage_state(shot)
    )
    context.add_init_script(BOX_JS)
    context.add_init_script(browser_capture.zoom_script(None))
    page = context.new_page()
    if shot["source"] == "nexus-ui" and shot.get("signed_in", True):
        browser_capture.sign_in_nexus_ui(page)
    goto(page, fill_url(shot["url"], rec))
    page.wait_for_load_state("load")  # Gitea and Dagster keep polling, so the network never goes idle
    if shot["source"] == "nexus-ui":
        browser_capture.Settle().apply(page)
    page.wait_for_timeout(1000)
    if shot["id"] in PREPARE:
        PREPARE[shot["id"]](page)
    if shot.get("scroll_to"):
        page.locator(shot["scroll_to"]).first.evaluate("e => e.scrollIntoView({block: 'start'})")
    if shot.get("highlight"):
        browser_capture.Highlight(shot["highlight"]).apply(page)
    page.screenshot(path=str(SHOTS / f"{shot['id']}.png"))
    context.close()


def goto(page, url: str):
    """Open URL; a port-forward that kubectl is reconnecting refuses for a few seconds, so that is tried again."""
    for _ in range(10):
        try:
            page.goto(url)
            return
        except PlaywrightError as error:
            if "ERR_CONNECTION_REFUSED" not in str(error):
                raise
            time.sleep(3)
    page.goto(url)


def take(shots: list, rec):
    """Take these shots now (the state is right: their step has just passed)."""
    if not shots:
        return
    SHOTS.mkdir(parents=True, exist_ok=True)
    log_in(shots)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for shot in shots:
            print(f"[shot] {shot['id']}", flush=True)
            if shot["source"] == "terminal":
                terminal_capture.still(shot["id"], shot["run"], config.ROOT, SHOTS / f"{shot['id']}.png")
            else:
                browser_still(browser, shot, rec)
        browser.close()
