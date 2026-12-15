"""The onboarding story (docs/demo/onboarding-story.yaml): sections, slides and screenshots, read by the deck and the
capture. `record.py --check` checks that every screenshot waits for a step record.py really runs."""
import yaml

from scripts.demo import config

STORY = config.ROOT / "docs" / "demo" / "onboarding-story.yaml"


def load() -> list:
    return yaml.safe_load(STORY.read_text())["chapters"]


def shots() -> list:
    return [shot for chapter in load() for slide in chapter["slides"] for shot in slide["shots"]]


def missing_steps(step_ids: set) -> list:
    """The `after` steps of the screenshots that are not in STEP_IDS."""
    return sorted({shot["after"] for shot in shots()} - step_ids)
