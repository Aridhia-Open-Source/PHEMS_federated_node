"""
Seeds the node settings from the chart's settings.seed, after the migrations (the db-migrations init container):
`python -m app.database.seed_settings <file>`. The file is a JSON object, setting name -> value. A missing setting is
inserted; one that exists is never overwritten, so a change made since stays. Each setting's name starts with an
existing setting group. No file, or an empty one, seeds nothing.
"""
import json
import logging
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.database.base_model import engine
from app.models.node_setting import NodeSetting
from app.models.setting_group import SettingGroup, group_name

logger = logging.getLogger("seed_settings")


def seed_settings(path: Path) -> int:
    """Inserts each setting of the file that is missing. Returns how many were inserted."""
    text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    seed = json.loads(text) if text else {}
    if not seed:
        return 0
    rows = [{"name": name, "value": value} for name, value in seed.items()]
    with engine.begin() as conn:
        groups = set(conn.scalars(select(SettingGroup.name)))
        unknown = sorted(name for name in seed if group_name(name) not in groups)
        if unknown:
            raise ValueError(f"Settings {unknown} are in no setting group")
        result = conn.execute(insert(NodeSetting.__table__).values(rows).on_conflict_do_nothing(index_elements=["name"]))
    return result.rowcount


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info(f"Seeded {seed_settings(Path(sys.argv[1]))} node settings from {sys.argv[1]}")
