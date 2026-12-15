"""Playwright capture: one video clip per browser step, with a caption bar and a highlight box drawn into the page.

Logins happen off camera in `login()`; their storage state is reused by every clip.
"""
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from scripts.demo import config

# The page zoom of each kind of site, in one place: every Gitea page and the Dagster runs list read the same.
SITE_ZOOM = [
    ("https://github.com", 1.3),
    (config.SITE_GITEA, 1.3),
    (config.DAGSTER, 1.3),
    (config.NEXUS_UI, 1.4),
    (config.DOCS, 1.25),
]


def zoom_script(override) -> str:
    """An init script: every document load (a merge reloads the page) is zoomed from its first paint, by the clip's own
    zoom or else the site's."""
    sites = json.dumps(SITE_ZOOM)
    return (
        "(() => { const z = %s || (%s.find(([prefix]) => location.href.startsWith(prefix)) || [0, 0])[1];"
        "if (!z) return; const s = document.createElement('style'); s.textContent = 'body { zoom: ' + z + ' }';"
        "document.documentElement.appendChild(s); })();" % (json.dumps(override), sites)
    )


OVERLAY_JS = """
(() => {
  const ensure = () => {
    if (document.getElementById('demo-caption')) return;
    const bar = document.createElement('div');
    bar.id = 'demo-caption';
    bar.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:22px 48px;'
      + 'background:#111;color:#fff;font:600 34px/1.3 DejaVu Sans,sans-serif;border-top:6px solid #ffd400;';
    document.documentElement.appendChild(bar);
    const box = document.createElement('div');
    box.id = 'demo-highlight';
    box.style.cssText = 'position:fixed;display:none;z-index:2147483646;pointer-events:none;'
      + 'border:6px solid #ffd400;border-radius:10px;box-shadow:0 0 0 4px #111,0 0 30px 8px #ffd400;';
    document.documentElement.appendChild(box);
  };
  window.demoCaption = (text) => {
    ensure(); document.getElementById('demo-caption').textContent = text;
    try { sessionStorage.setItem('demoCaption', text); } catch (e) {}  // a new page in the same clip keeps the caption
  };
  document.addEventListener('DOMContentLoaded', () => {
    let text = null;
    try { text = sessionStorage.getItem('demoCaption'); } catch (e) {}
    if (text) window.demoCaption(text);
  });
  window.demoClearHighlight = () => { ensure(); document.getElementById('demo-highlight').style.display = 'none'; };
})();
"""


class Caption:
    """Changes the caption bar text."""

    def __init__(self, text: str):
        self.text = text

    def apply(self, page):
        page.evaluate("text => window.demoCaption(text)", self.text)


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
        locator.evaluate("e => e.scrollIntoView({block: 'center'})")  # clear of the caption bar
        page.wait_for_timeout(300)
        box = locator.bounding_box()
        page.evaluate(
            "b => { window.demoClearHighlight(); const h = document.getElementById('demo-highlight');"
            "Object.assign(h.style, {display:'block', left:(b.x-8)+'px', top:(b.y-8)+'px',"
            "width:(b.width+16)+'px', height:(b.height+16)+'px'}); }",
            box,
        )


class Hide:
    """Hides what matches the selector for the rest of the clip."""

    def __init__(self, selector: str):
        self.selector = selector

    def apply(self, page):
        page.add_style_tag(content=f"{self.selector} {{ display: none !important; }}")


class Center:
    """Scrolls the element to the middle of the screen."""

    def __init__(self, selector: str):
        self.selector = selector

    def apply(self, page):
        page.locator(self.selector).first.evaluate("e => e.scrollIntoView({block: 'center'})")
        page.wait_for_timeout(300)


class Click:
    """Clicks the element, then clears the highlight."""

    def __init__(self, selector: str, index: int = 0):
        self.selector = selector
        self.index = index

    def apply(self, page):
        page.locator(self.selector).nth(self.index).click(timeout=15000)
        page.wait_for_timeout(500)
        page.evaluate("window.demoClearHighlight()")


class Hold:
    """Stays on the page for some seconds so the viewer can read it."""

    def __init__(self, seconds: float):
        self.seconds = seconds

    def apply(self, page):
        page.wait_for_timeout(int(self.seconds * 1000))


class Goto:
    """Opens another page in the same clip."""

    def __init__(self, url):
        self.url = url

    def apply(self, page):
        page.goto(self.url() if callable(self.url) else self.url)
        page.wait_for_load_state("load")
        page.wait_for_timeout(1500)
        page.evaluate("window.demoClearHighlight()")


class Zoom:
    """Enlarges the page's text (after a Goto, which starts from the normal size)."""

    def __init__(self, factor: float):
        self.factor = factor

    def apply(self, page):
        page.evaluate("z => document.body.style.zoom = z", self.factor)
        page.wait_for_timeout(300)


class Settle:
    """Waits until the page has stopped loading: the network is idle and no spinner or loading text is left."""

    def apply(self, page):
        page.wait_for_load_state("networkidle")
        page.wait_for_function(
            "() => !document.body.innerText.includes('Loading') && !document.querySelector('[role=progressbar], .spinner')",
            timeout=30000,
        )
        page.wait_for_timeout(500)


class WaitFor:
    """Waits (inside the clip, so keep it short) until the selector is visible."""

    def __init__(self, selector: str):
        self.selector = selector

    def apply(self, page):
        page.locator(self.selector).first.wait_for(state="visible", timeout=30000)


def sign_in_nexus_ui(page):
    """The UI keeps its token per tab, so every clip that opens it signs in first (before the clip's start is trimmed)."""
    page.goto(f"{config.NEXUS_UI}/")
    page.fill("#username", config.first_user_email())
    page.fill("#password", config.first_user_password())
    page.keyboard.press("Enter")
    page.wait_for_url(f"{config.NEXUS_UI}/projects")


class SignIn:
    """Signs in to nexus-ui on the sign-in page; the password field shows dots."""

    def apply(self, page):
        page.fill("#username", config.first_user_email())
        page.fill("#password", config.first_user_password())
        page.wait_for_timeout(1200)
        page.keyboard.press("Enter")
        page.wait_for_url(f"{config.NEXUS_UI}/projects")
        page.evaluate("window.demoClearHighlight()")


def login_site():
    """Sign in to the site's git host (the Docker Gitea) off camera; it has its own browser state, as cookies do not
    tell ports apart."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": config.WIDTH, "height": config.HEIGHT})
        page = context.new_page()
        page.goto(f"{config.SITE_GITEA}/user/login")
        page.fill("#user_name", config.GITEA_ADMIN)
        page.fill("#password", config.site_password())
        page.click("form button.primary, form .ui.primary.button")
        page.wait_for_url(lambda url: "/user/login" not in url)
        context.storage_state(path=str(config.SITE_STORAGE_STATE))
        browser.close()


def login(gitea: bool = True):
    """Sign in to Gitea (unless gitea is False: a node with GitHub as its git host), nexus-ui and Dagster off camera and
    save the browser state."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": config.WIDTH, "height": config.HEIGHT})
        page = context.new_page()
        if gitea:
            page.goto(f"{config.GITEA}/user/login")
            page.fill("#user_name", config.GITEA_ADMIN)
            page.fill("#password", config.site_password())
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


def record(step_id: str, url: str, caption: str, actions: list, state=None, zoom=None, signed_in: bool = True, ready: str = None) -> dict:
    """Record the clip of one browser step; returns its manifest entry (the file and the seconds to trim at the start).
    state is the saved browser state to use, zoom (default: the site's, SITE_ZOOM) enlarges the page's text, signed_in False leaves nexus-ui at its
    sign-in page, ready is a selector the page must show before the clip starts (a page that fills in after it loads)."""
    out = config.CLIPS / step_id
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        size = {"width": config.WIDTH, "height": config.HEIGHT}
        context = browser.new_context(
            viewport=size, bypass_csp=True, record_video_dir=str(out), record_video_size=size, storage_state=str(state or config.STORAGE_STATE)
        )
        context.add_init_script(OVERLAY_JS)
        context.add_init_script(zoom_script(zoom))
        started = time.monotonic()
        page = context.new_page()
        if signed_in and url.startswith(config.NEXUS_UI):
            sign_in_nexus_ui(page)
        page.goto(url)
        page.wait_for_load_state("load")
        if ready:
            page.locator(ready).first.wait_for(state="visible", timeout=30000)
        page.wait_for_timeout(1500)
        page.evaluate("window.demoClearHighlight()")
        Caption(caption).apply(page)
        page.wait_for_timeout(400)
        trim = time.monotonic() - started
        for action in actions:
            action.apply(page)
        video = page.video
        context.close()
        path = Path(video.path())
        browser.close()
    return {"file": str(path), "trim": round(trim - 0.3, 2)}
