"""Take the demo screenshots on a cluster: reset, then the four steps (infrastructure, deployment, project, run) the way a
person does them with mise run, ending with the results pull request merged. Every step checks the real state and stops
the run if it is wrong; once a step has passed, the screenshots of docs/demo/onboarding-story.yaml that wait for it are
taken into .local/demo/shots/.

Usage (from the repo root, via `mise run demo-shots`):
    mise run demo-shots                    # reset, then every step and every screenshot
    mise run demo-shots --list             # the steps
    mise run demo-shots --from STEP        # start at this step (the earlier ones are not run again)
    mise run demo-shots --only STEP        # run this step and its screenshots only
    mise run demo-shots --check            # only check that every screenshot waits for a real step
"""
import argparse
from dataclasses import dataclass

from scripts.demo import prep, services, story
from scripts.demo.capture import stills
from scripts.demo.steps import StepFailed, action, run_steps, wait_until

STEPS = [
    action("gitea-up", prep.gitea_up),  # first: reset signs in to it, and a fresh worktree has no admin password yet
    action("reset", prep.reset),
    action("build", prep.build),
    action("deployment-create", prep.deployment_create),
    wait_until("first-user-password", prep.keep_first_user_password, timeout=120),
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
    """A step that, once it has passed, takes the shots that wait for it."""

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
    parser.add_argument("--from", dest="first", help="start at this step id")
    parser.add_argument("--only", help="run only this step id")
    parser.add_argument("--list", action="store_true", help="list the steps")
    parser.add_argument("--check", action="store_true", help="only check that every screenshot waits for a real step")
    args = parser.parse_args()
    ids = [s.id for s in STEPS]
    if args.list:
        print("\n".join(ids))
        return
    if args.check:
        missing = story.missing_steps(set(ids))
        if missing:
            raise SystemExit(f"screenshots wait for steps record.py does not have: {', '.join(missing)}")
        print(f"{len(story.shots())} screenshots, every one after a real step")
        return
    steps = STEPS
    if args.only:
        steps = [s for s in STEPS if s.id == args.only]
    elif args.first:
        steps = STEPS[ids.index(args.first):]
    shots = story.shots()
    try:
        run_steps([WithShots(s, [shot for shot in shots if shot["after"] == s.id]) for s in steps])
    except StepFailed as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
