"""app/database/seed_settings.py: the chart's settings.seed inserts the missing settings and overwrites none."""
import pytest

from app.database.seed_settings import seed_settings
from app.models.node_setting import NodeSetting


def test_missing_settings_are_inserted_and_existing_ones_kept(client, tmp_path, admin_headers):
    NodeSetting(name="sensor.kept", value="changed").add()
    path = tmp_path / "settings.json"
    path.write_text('{"sensor.kept": "seeded", "sensor.new": {"enabled": true, "interval_seconds": 30}}')

    assert seed_settings(path) == 1
    assert seed_settings(path) == 0

    values = {s["name"]: s["value"] for s in client.get("/global/settings", headers=admin_headers).json()}
    assert values == {"sensor.kept": "changed", "sensor.new": {"enabled": True, "interval_seconds": 30}}
    assert NodeSetting.query.filter_by(name="sensor.new").one().updated_by_id is None


def test_a_setting_in_no_group_is_refused(client, tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"nogroup.x": 1}')
    with pytest.raises(ValueError, match="no setting group"):
        seed_settings(path)


def test_no_file_or_an_empty_one_seeds_nothing(client, tmp_path):
    assert seed_settings(tmp_path / "missing.json") == 0
    (tmp_path / "empty.json").write_text("")
    assert seed_settings(tmp_path / "empty.json") == 0
    (tmp_path / "null.json").write_text("{}")
    assert seed_settings(tmp_path / "null.json") == 0
