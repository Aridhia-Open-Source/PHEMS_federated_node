"""The step kinds a chapter is written with. Each one has an id, runs itself against a Recording, and may add a clip.

    term(id, caption, commands)        commands typed into a terminal (VHS), in config.DEMO_DIR
    browser(id, caption, url, actions) a page in the browser, with the actions of capture/browser.py
    wiki(id, caption, page, heading)   a page of the 2.x docs scrolled to a heading, the section highlighted
    card(id, title, subtitle, seconds) a title card, or a still image with image=
    wait_until(id, check, ...)         polls off camera; the wait is logged and never recorded, so it is cut
    action(id, fn)                     does something off camera (e.g. opens a pull request)
"""
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from scripts.demo import config, health
from scripts.demo.capture import browser as browser_capture
from scripts.demo.capture import terminal as terminal_capture


class StepFailed(Exception):
    pass


@dataclass
class Recording:
    """What a chapter run keeps: values steps pass to each other, and the clips in order."""

    chapter: str
    state: dict = field(default_factory=dict)
    clips: list = field(default_factory=list)
    waits: list = field(default_factory=list)

    @property
    def manifest(self) -> Path:
        return config.CLIPS / self.chapter / "manifest.json"

    def save(self):
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps({"clips": self.clips, "waits": self.waits}, indent=2))


def resolve(value, rec: Recording):
    """A step argument is a value, or a function of the Recording for things only known mid-run (a PR number)."""
    return value(rec) if callable(value) else value


@dataclass
class Term:
    id: str
    caption: str
    commands: list
    seconds_per_command: float = 3.0
    tail: float = 1.0
    env: dict = field(default_factory=dict)
    workdir: object = None
    typing: int = 60
    secret: bool = False

    def run(self, rec: Recording):
        entry = terminal_capture.record(
            self.id, resolve(self.commands, rec), self.seconds_per_command, self.tail, self.workdir or config.DEMO_DIR,
            resolve(self.env, rec), self.typing, self.secret,
        )
        rec.clips.append({"id": self.id, "kind": "term", "caption": self.caption, **entry})


@dataclass
class Browser:
    id: str
    caption: str
    url: object
    actions: list
    state: object = None
    zoom: float = None
    signed_in: bool = True
    ready: str = None

    def run(self, rec: Recording):
        entry = browser_capture.record(
            self.id, resolve(self.url, rec), self.caption, self.actions, self.state, self.zoom, self.signed_in, self.ready
        )
        rec.clips.append({"id": self.id, "kind": "browser", "caption": self.caption, **entry})


@dataclass
class Card:
    id: str
    title: str
    subtitle: str = ""
    seconds: float = 3.0
    image: str = ""

    def run(self, rec: Recording):
        rec.clips.append(
            {"id": self.id, "kind": "card", "title": self.title, "subtitle": self.subtitle, "seconds": self.seconds,
             "image": self.image, "file": "", "trim": 0, "caption": ""}
        )


@dataclass
class WaitUntil:
    id: str
    check: Callable
    timeout: float = 600
    interval: float = 5

    def run(self, rec: Recording):
        start = time.time()
        rec.waits.append({"id": self.id, "event": "wait_start", "at": start})
        while not self.check(rec):
            health.check()
            if time.time() - start > self.timeout:
                raise TimeoutError(f"not ready after {self.timeout} s")
            time.sleep(self.interval)
        rec.waits.append({"id": self.id, "event": "wait_end", "at": time.time()})


@dataclass
class Action:
    id: str
    fn: Callable

    def run(self, rec: Recording):
        self.fn(rec)


def term(id, caption, commands, **options):
    return Term(id, caption, commands, **options)


def browser(id, caption, url, actions, **options):
    return Browser(id, caption, url, actions, **options)


def wiki(id, caption, page, heading, highlight="", hold=4):
    """A docs page scrolled to HEADING (its text), with HIGHLIGHT (a selector; the heading by default) boxed."""
    anchor = heading.lower().replace(" ", "-")
    target = highlight or f"h2#{anchor}"
    actions = [browser_capture.Center(target), browser_capture.Highlight(target), browser_capture.Hold(hold)]
    return Browser(id, caption, f"{config.DOCS}/{page}/#{anchor}", actions)


def card(id, title, subtitle="", seconds=3.0, image=""):
    return Card(id, title, subtitle, seconds, image)


def wait_until(id, check, **options):
    return WaitUntil(id, check, **options)


def action(id, fn):
    return Action(id, fn)


def run_chapter(chapter: str, steps: list, first: str = "") -> Recording:
    """Run the steps in order. With FIRST (a step id), the steps before it are not run: their clips are kept from the
    last recording of the chapter."""
    rec = Recording(chapter)
    if first:
        ids = [step.id for step in steps]
        previous = json.loads(rec.manifest.read_text())
        rec.clips = [clip for clip in previous["clips"] if clip["id"] in ids[: ids.index(first)]]
        steps = steps[ids.index(first):]
    for step in steps:
        print(f"[{chapter}] {step.id}", flush=True)
        try:
            step.run(rec)
        except Exception as error:
            rec.save()  # the clips so far, so a re-run can start at the failed step with --from
            raise StepFailed(f"{chapter}: step '{step.id}' failed: {error}") from error
    rec.save()
    return rec
