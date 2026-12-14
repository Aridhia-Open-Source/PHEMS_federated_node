"""The onboarding story (docs/demo/onboarding-story.yaml): chapters, slides and shots, read by the deck and the capture.
`python -m scripts.demo.story` checks that every shot waits for a step onboard.py really runs."""
import yaml

from scripts.demo import config

STORY = config.ROOT / "docs" / "demo" / "onboarding-story.yaml"


def load() -> list:
    return yaml.safe_load(STORY.read_text())["chapters"]


def shots() -> list:
    return [shot for chapter in load() for slide in chapter["slides"] for shot in slide["shots"]]


def main():
    from scripts.demo.onboard import STEPS  # not at the top: onboard imports this module for --shots

    steps = {step.id for step in STEPS}
    missing = sorted({shot["after"] for shot in shots()} - steps)
    if missing:
        raise SystemExit(f"shots wait for steps onboard.py does not have: {', '.join(missing)}")
    print(f"{len(shots())} shots, every one after a real step")


if __name__ == "__main__":
    main()
