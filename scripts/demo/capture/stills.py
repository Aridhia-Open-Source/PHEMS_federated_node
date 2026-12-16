"""The screenshots of the onboarding story: one PNG per shot (docs/demo/onboarding-story.yaml) in .local/demo/shots/,
taken right after the record.py step the shot waits for. No caption or title is drawn: the pictures carry no text of their
own, only the highlight box round what the viewer clicks."""
import html
import os
import re
import subprocess
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from scripts.demo import config
from scripts.demo.capture import browser as browser_capture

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

PLACEHOLDER = re.compile(r"\{(project_id|pr:[\w-]+)\}")

logged_in = set()


def pr_for(key: str, rec) -> int:
    return rec.state[{"trigger": "pr", "results": "results_pr"}[key]]


def fill_url(url: str, rec) -> str:
    def value(match):
        key = match.group(1)
        return str(config.project_id()) if key == "project_id" else str(pr_for(key.removeprefix("pr:"), rec))

    return PLACEHOLDER.sub(value, url)


def storage_state(shot: dict):
    """The saved browser state the shot's page needs: the Docker Gitea has its own (cookies do not tell ports apart)."""
    if shot["source"] == "gitea":
        return str(config.DEPLOYMENT_STORAGE_STATE)
    if shot["source"] == "dagster" or (shot["source"] == "nexus-ui" and shot.get("signed_in", True)):
        return str(config.STORAGE_STATE)
    return None


def log_in(shots: list):
    """Sign in once per run, to what these shots need (before a browser is open: login has its own)."""
    if "deployment" not in logged_in and any(s["source"] == "gitea" for s in shots):
        browser_capture.login_deployment()
        logged_in.add("deployment")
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


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TERMINAL_PAGE = """<body style="margin:0;background:#1e1e2e"><pre style="margin:0;padding:40px;color:#e6e6f0;
font:30px/1.35 DejaVu Sans Mono,monospace;white-space:pre-wrap">{text}</pre></body>"""


def terminal_still(browser, shot: dict):
    """The commands run in the repo root and drawn as a terminal: the command after a prompt, then what it printed."""
    text = ""
    for command in shot["run"]:
        done = subprocess.run(
            command, shell=True, cwd=config.ROOT, capture_output=True, text=True, env={**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
        )
        text += f"$ {command}\n{ANSI.sub('', done.stdout + done.stderr)}\n"
    page = browser.new_page(viewport={"width": config.WIDTH, "height": config.HEIGHT})
    page.set_content(TERMINAL_PAGE.format(text=html.escape(text.rstrip())))
    page.screenshot(path=str(SHOTS / f"{shot['id']}.png"))
    page.close()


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
                terminal_still(browser, shot)
            else:
                browser_still(browser, shot, rec)
        browser.close()
