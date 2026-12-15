"""The step kinds the recording is written with. Each one has an id and runs itself against a Recording.

    action(id, fn)                     does something (runs a command, opens a pull request)
    wait_until(id, check, ...)         polls until the check passes; fails fast when the deploy breaks
"""
import time
from dataclasses import dataclass, field
from typing import Callable

from scripts.demo import health


class StepFailed(Exception):
    pass


@dataclass
class Recording:
    """What a run keeps: values steps pass to each other (a pull request number)."""

    state: dict = field(default_factory=dict)


@dataclass
class WaitUntil:
    id: str
    check: Callable
    timeout: float = 600
    interval: float = 5

    def run(self, rec: Recording):
        start = time.time()
        while not self.check(rec):
            health.check()
            if time.time() - start > self.timeout:
                raise TimeoutError(f"not ready after {self.timeout} s")
            time.sleep(self.interval)


@dataclass
class Action:
    id: str
    fn: Callable

    def run(self, rec: Recording):
        self.fn(rec)


def wait_until(id, check, **options):
    return WaitUntil(id, check, **options)


def action(id, fn):
    return Action(id, fn)


def run_steps(steps: list) -> Recording:
    """Run the steps in order; a failing step stops the run with its id."""
    rec = Recording()
    for step in steps:
        print(f"[{step.id}]", flush=True)
        try:
            step.run(rec)
        except Exception as error:
            raise StepFailed(f"step '{step.id}' failed: {error}") from error
    return rec
