"""Headless run of the onboarding path, and its happy-path test: reset, then the four steps (infrastructure, site,
project, run) the way a person does them with mise run, ending with the results pull request merged. Every step checks
the real state and stops the run if it is wrong.

Usage (from the repo root):
    .local/demo/venv/bin/python -m scripts.demo.onboard [--from STEP] [--only STEP] [--shots]
"""
import argparse
from dataclasses import dataclass

from scripts.demo import prep, services, story
from scripts.demo.capture import stills
from scripts.demo.steps import StepFailed, action, run_chapter, wait_until

STEPS = [
    action("reset", prep.reset),
    action("build", prep.build),
    action("gitea-up", prep.gitea_up),
    action("site-create", prep.site_create),
    action("flux-up", prep.flux_up),
    wait_until("node-up", prep.node_up, timeout=1800),
    action("port-forwards", prep.port_forwards),
    wait_until("ui-up", prep.ui_up, timeout=120),
    wait_until("sign-in-works", prep.first_admin_login_works, timeout=300),
    action("project-add", prep.project_add),
    wait_until("project-visible", prep.project_visible, timeout=600),
    action("project-run", prep.project_run),
    wait_until("results-pr-opened", services.results_pr_opened, timeout=420),
    action("merge-results-pr", services.merge_results_pr),
]


@dataclass
class WithShots:
    """A step that, once it has passed, takes the story's shots that wait for it."""

    step: object
    shots: list

    @property
    def id(self):
        return self.step.id

    def run(self, rec):
        self.step.run(rec)
        stills.take(self.shots, rec)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="first", help="start at this step id (state of earlier steps is rebuilt where cheap)")
    parser.add_argument("--only", help="run only this step id")
    parser.add_argument("--check-story", action="store_true", help="only check that every story shot waits for a real step")
    parser.add_argument("--shots", action="store_true", help="after each step, take the story's shots for it into .local/demo/shots/")
    args = parser.parse_args()
    if args.check_story:
        missing = story.missing_steps({step.id for step in STEPS})
        if missing:
            raise SystemExit(f"shots wait for steps onboard.py does not have: {', '.join(missing)}")
        print(f"{len(story.shots())} shots, every one after a real step")
        return
    steps = STEPS
    ids = [s.id for s in STEPS]
    if args.only:
        steps = [s for s in STEPS if s.id == args.only]
    elif args.first:
        steps = STEPS[ids.index(args.first):]
    if args.shots:
        shots = story.shots()
        steps = [WithShots(s, [shot for shot in shots if shot["after"] == s.id]) for s in steps]
    try:
        run_chapter("onboard", steps)
    except StepFailed as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
