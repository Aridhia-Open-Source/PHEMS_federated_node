"""Playwright helpers for the screenshots: the sign-ins (their browser state is reused by every shot), the page zoom,
the highlight box and the wait for a page to settle."""
import json

from playwright.sync_api import sync_playwright

from scripts.demo import config

# The page zoom of each kind of site, in one place: every Gitea page and the Dagster runs list read the same.
SITE_ZOOM = [
    ("https://github.com", 1.3),
    (config.DEPLOYMENT_GITEA, 1.3),
    (config.DAGSTER, 1.3),
    (config.NEXUS_UI, 1.4),
]


def zoom_script(override) -> str:
    """An init script: every document load is zoomed from its first paint, by the override or else the site's."""
    sites = json.dumps(SITE_ZOOM)
    return (
        "(() => { const z = %s || (%s.find(([prefix]) => location.href.startsWith(prefix)) || [0, 0])[1];"
        "if (!z) return; const s = document.createElement('style'); s.textContent = 'body { zoom: ' + z + ' }';"
        "document.documentElement.appendChild(s); })();" % (json.dumps(override), sites)
    )


class Highlight:
    """Draws the highlight box round the index-th element matching a CSS selector (or a Playwright text= selector). The
    selector may be a function, resolved when the action runs (for what is only known then)."""

    def __init__(self, selector: str, index: int = 0):
        self.selector = selector
        self.index = index

    def apply(self, page):
        selector = self.selector() if callable(self.selector) else self.selector
        locator = page.locator(selector).nth(self.index)
        locator.wait_for(state="visible", timeout=15000)
        locator.evaluate("e => e.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(300)
        box = locator.bounding_box()
        page.evaluate(
            "b => { window.demoClearHighlight(); const h = document.getElementById('demo-highlight');"
            "Object.assign(h.style, {display:'block', left:(b.x-8)+'px', top:(b.y-8)+'px',"
            "width:(b.width+16)+'px', height:(b.height+16)+'px'}); }",
            box,
        )


class Settle:
    """Waits until the page has stopped loading: the network is idle and no spinner or loading text is left."""

    def apply(self, page):
        page.wait_for_load_state("networkidle")
        page.wait_for_function(
            "() => !document.body.innerText.includes('Loading') && !document.querySelector('[role=progressbar], .spinner')",
            timeout=30000,
        )
        page.wait_for_timeout(500)


def sign_in_nexus_ui(page):
    """The UI keeps its token per tab, so every shot that opens it signs in first."""
    page.goto(f"{config.NEXUS_UI}/")
    page.fill("#username", config.first_user_email())
    page.fill("#password", config.first_user_password())
    page.keyboard.press("Enter")
    page.wait_for_url(f"{config.NEXUS_UI}/projects")


def login_deployment():
    """Sign in to the deployment's git host (the Docker Gitea); it has its own browser state, as cookies do not
    tell ports apart."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": config.WIDTH, "height": config.HEIGHT})
        page = context.new_page()
        page.goto(f"{config.DEPLOYMENT_GITEA}/user/login")
        page.fill("#user_name", config.GITEA_ADMIN)
        page.fill("#password", config.deployment_password())
        page.click("form button.primary, form .ui.primary.button")
        page.wait_for_url(lambda url: "/user/login" not in url)
        context.storage_state(path=str(config.DEPLOYMENT_STORAGE_STATE))
        browser.close()


def login(gitea: bool = True):
    """Sign in to Gitea (unless gitea is False), nexus-ui and Dagster, and save the browser state."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": config.WIDTH, "height": config.HEIGHT})
        page = context.new_page()
        if gitea:
            page.goto(f"{config.GITEA}/user/login")
            page.fill("#user_name", config.GITEA_ADMIN)
            page.fill("#password", config.deployment_password())
            page.click("form button.primary, form .ui.primary.button")
            page.wait_for_url(lambda url: "/user/login" not in url)
        sign_in_nexus_ui(page)
        page.goto(f"{config.DAGSTER}/runs")
        page.wait_for_timeout(5000)
        skip = page.get_by_role("button", name="Skip")  # Dagster's community pop-up, shown to some first visits only
        if skip.count():
            skip.click()
        context.storage_state(path=str(config.STORAGE_STATE))
        browser.close()
