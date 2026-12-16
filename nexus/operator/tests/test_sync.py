from types import SimpleNamespace
from unittest.mock import MagicMock, call

import kopf
import pytest

from nexus_operator import sync


def record(**fields):
    """A client model as the sync reads it: attributes plus model_dump()"""
    return SimpleNamespace(**fields, model_dump=lambda: fields)


@pytest.fixture
def api():
    api = MagicMock()
    api.get_secrets.return_value = [{"label": "creds"}]
    api.get_git_providers.return_value = [
        record(id=1, name="github", type="github", uri="https://github.com", api_uri="https://api.github.com"),
    ]
    return api


def test_provider_created_when_missing(api):
    api.get_git_providers.return_value = []
    api.get_or_create_git_provider.return_value = record(id=7)

    result = sync.sync_provider(api, "gitea", {"type": "gitea", "uri": "http://gitea:4000/", "apiUri": "http://gitea:4000/api/v1"})

    api.get_or_create_git_provider.assert_called_once_with("http://gitea:4000", "gitea", "gitea", "http://gitea:4000/api/v1")
    assert (result.nexus_id, result.changed) == (7, True)


def test_provider_patched_with_only_what_differs(api):
    result = sync.sync_provider(api, "github", {"type": "github", "uri": "https://github.com/", "apiUri": "https://api.github.com/"})
    assert not result.changed
    api.patch_git_provider.assert_not_called()

    sync.sync_provider(api, "gh", {"type": "github", "uri": "https://github.com"})
    api.patch_git_provider.assert_called_once_with(1, {"name": "gh"})



def test_secret_sent_only_when_a_source_changed(api):
    sources = {"db": ({"username": "u", "password": "p"}, "5")}
    spec = {"values": {
        "USERNAME": {"secretKeyRef": {"name": "db", "key": "username"}},
        "PASSWORD": {"secretKeyRef": {"name": "db", "key": "password"}},
    }}

    def read(namespace, name):
        return sources[name]

    result = sync.sync_secret(api, "creds", spec, "fn", read, {"db": "5"}, False)
    assert not result.changed
    api.upsert_secret.assert_not_called()

    result = sync.sync_secret(api, "creds", spec, "fn", read, {"db": "4"}, False)
    api.upsert_secret.assert_called_once_with("creds", {"USERNAME": "u", "PASSWORD": "p"})
    assert result.status == {"sourceVersions": {"db": "5"}}


def test_secret_sent_when_the_spec_changed_with_the_same_source(api):
    spec = {"values": {"TOKEN": {"secretKeyRef": {"name": "db", "key": "b"}}}}
    result = sync.sync_secret(api, "creds", spec, "fn", lambda ns, n: ({"a": "1", "b": "2"}, "5"), {"db": "5"}, True)
    api.upsert_secret.assert_called_once_with("creds", {"TOKEN": "2"})
    assert result.changed


def test_secret_made_by_hand_not_sent_while_its_source_is_unchanged(api):
    api.get_secrets.return_value = [{"label": "creds"}]
    sync.sync_secret(api, "creds", {"fromSecret": {"name": "app"}}, "fn", lambda ns, n: ({"APP_ID": "1"}, "3"), {"app": "3"}, False)
    api.upsert_secret.assert_not_called()


def test_secret_sent_when_the_record_is_missing(api):
    api.get_secrets.return_value = []
    sync.sync_secret(api, "creds", {"fromSecret": {"name": "app"}}, "fn", lambda ns, n: ({"APP_ID": "1"}, "3"), {"app": "3"}, False)
    api.upsert_secret.assert_called_once_with("creds", {"APP_ID": "1"})


def test_secret_waits_for_a_missing_key_and_names_no_value(api):
    spec = {"values": {"TOKEN": {"secretKeyRef": {"name": "db", "key": "token"}}}}
    with pytest.raises(kopf.TemporaryError, match="waiting for key token in Secret db") as error:
        sync.sync_secret(api, "creds", spec, "fn", lambda ns, n: ({"other": "s3cret"}, "5"), {}, True)
    assert "s3cret" not in str(error.value)
    api.upsert_secret.assert_not_called()


def test_secret_waits_for_an_empty_source(api):
    with pytest.raises(kopf.TemporaryError, match="waiting for keys in Secret app"):
        sync.sync_secret(api, "creds", {"fromSecret": {"name": "app"}}, "fn", lambda ns, n: ({}, "1"), {}, True)
    api.upsert_secret.assert_not_called()


def test_decode_secret():
    assert sync.decode_secret("app", {"APP_ID": "MTIz"}) == {"APP_ID": "123"}
    assert sync.decode_secret("app", None) == {}


def test_decode_secret_error_names_the_key_not_the_bytes():
    with pytest.raises(kopf.TemporaryError, match="key KEY of Secret app is not UTF-8 text") as error:
        sync.decode_secret("app", {"KEY": "/w=="})  # 0xff
    assert error.value.__cause__ is None and error.value.__suppress_context__


def test_repository_waits_for_its_provider_and_secret(api):
    api.get_secrets.return_value = []
    with pytest.raises(kopf.TemporaryError, match="a git provider on gitea:4000, secret creds"):
        sync.sync_repository(api, "r", {"type": "trigger", "uri": "http://gitea:4000/org/repo", "secret": "creds"})
    api.create_repository.assert_not_called()


def test_repository_adopted_and_patched(api):
    api.find_results_repository.return_value = record(id=3, provider=record(id=1), secret=record(label="old"))
    result = sync.sync_repository(api, "r", {"type": "results", "uri": "https://github.com/org/out", "secret": "creds"})
    api.patch_results_repository.assert_called_once_with(3, {"secret_label": "creds"})
    assert (result.nexus_id, result.changed) == (3, True)


def test_dataset_created(api):
    api.find_dataset.return_value = None
    api.create_dataset.return_value = record(id=4)
    sync.sync_dataset(api, "omop", {"type": "postgres", "host": "db", "port": 5432, "secret": "creds"})
    api.create_dataset.assert_called_once_with("omop", "db", 5432, "postgres", "creds", read_schema=None, write_schema=None)


REPOSITORY_URIS = {"in": "https://github.com/org/in", "out": "https://github.com/org/out"}


def repository_uri(name):
    if name not in REPOSITORY_URIS:
        raise kopf.TemporaryError(f"waiting for Repository {name}")
    return REPOSITORY_URIS[name]


PROJECT = {
    "datasets": ["omop"],
    "repositories": {
        "triggers": [{"repository": "in", "watchDir": "specs/", "baseBranch": "main"}],
        "results": {"repository": "out", "targetDir": "results", "baseBranch": "main"},
    },
}


def test_project_waits_for_what_it_names(api):
    api.find_dataset.return_value = None
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = None
    with pytest.raises(kopf.TemporaryError, match="dataset omop, results repository out"):
        sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)
    api.get_or_create_project.assert_not_called()


def test_project_uses_the_uri_of_the_repository_it_names(api):
    api.find_dataset.return_value = None
    with pytest.raises(kopf.TemporaryError):
        sync.resolve_project(api, PROJECT, repository_uri)
    api.find_trigger_repository.assert_called_once_with("https://github.com/org/in")
    api.find_results_repository.assert_called_once_with("https://github.com/org/out")


def test_project_fails_naming_a_repository_that_does_not_exist(api):
    spec = {**PROJECT, "repositories": {**PROJECT["repositories"], "triggers": [
        {"repository": "nope", "watchDir": "specs/", "baseBranch": "main"}]}}
    with pytest.raises(kopf.TemporaryError, match="waiting for Repository nope"):
        sync.sync_project(api, "cohort", spec, repository_uri=repository_uri)
    api.get_or_create_project.assert_not_called()


def test_new_project_created_disabled_then_enabled_last(api):
    dataset, trigger, results = record(id=4), record(id=2), record(id=3)
    api.find_dataset.return_value = dataset
    api.find_trigger_repository.return_value = trigger
    api.find_results_repository.return_value = results
    api.find_project.return_value = None
    api.get_or_create_project.return_value = record(id=9, enabled=False)
    api.get_project_datasets.return_value = []
    api.get_project_trigger_repositories.return_value = []
    api.get_project_results_repositories.return_value = []

    result = sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)

    api.get_or_assign_dataset.assert_called_once_with(9, dataset)
    api.put_project_trigger_repository.assert_called_once_with(9, 2, watch_dir="specs/", base_branch="main", enabled=True)
    api.put_project_results_repository.assert_called_once_with(9, 3, target_dir="results", base_branch="main", enabled=True)
    assert api.patch_project.call_args_list == [call(9, {"enabled": True})]
    assert (result.nexus_id, result.changed) == (9, True)


def test_live_project_only_patched_where_it_differs(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=3)
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_datasets.return_value = [record(dataset=record(id=4))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="dev", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results/", base_branch="main", enabled=True),
    ]

    result = sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)

    api.patch_project_trigger_repository.assert_called_once_with(9, 2, {"base_branch": "main"})
    api.put_project_results_repository.assert_not_called()
    api.patch_project_results_repository.assert_not_called()
    api.patch_project.assert_not_called()
    assert result.changed


def test_live_project_disabled_to_change_its_results_repository(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=5)
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_datasets.return_value = [record(dataset=record(id=4))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="main", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results", base_branch="main", enabled=True),
    ]

    sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)

    order = [c for c in api.mock_calls if c[0] in (
        "patch_project", "delete_project_results_repository", "put_project_results_repository",
    )]
    assert order == [
        call.patch_project(9, {"enabled": False}),
        call.delete_project_results_repository(9, 3),
        call.put_project_results_repository(9, 5, target_dir="results", base_branch="main", enabled=True),
        call.patch_project(9, {"enabled": True}),
    ]


def test_project_enabled_with_backfill_only_when_it_was_disabled(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=5)
    api.find_project.return_value = record(id=9, enabled=False)
    api.get_project_datasets.return_value = [record(dataset=record(id=4))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="main", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=5), target_dir="results", base_branch="main", enabled=True),
    ]

    sync.sync_project(api, "cohort", {**PROJECT, "backfill": True}, repository_uri=repository_uri)
    api.patch_project.assert_called_once_with(9, {"enabled": True, "backfill": True})

    # Live, and disabled only to swap its results repository: the re-enable never backfills
    api.patch_project.reset_mock()
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results", base_branch="main", enabled=True),
    ]
    sync.sync_project(api, "cohort", {**PROJECT, "backfill": True}, repository_uri=repository_uri)
    assert api.patch_project.call_args_list == [call(9, {"enabled": False}), call(9, {"enabled": True})]


def test_a_retry_after_a_swap_that_failed_halfway_never_backfills(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=5)
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_datasets.return_value = [record(dataset=record(id=4))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="main", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results", base_branch="main", enabled=True),
    ]
    api.put_project_results_repository.side_effect = RuntimeError("409 from nexus-api")
    spec = {**PROJECT, "backfill": True}

    with pytest.raises(RuntimeError):
        sync.sync_project(api, "cohort", spec, last_enabled=True, repository_uri=repository_uri)

    # The record is left disabled with no results repository; the retry still knows it was live
    api.find_project.return_value = record(id=9, enabled=False)
    api.get_project_results_repositories.return_value = []
    api.put_project_results_repository.side_effect = None
    api.patch_project.reset_mock()

    result = sync.sync_project(api, "cohort", spec, last_enabled=True, repository_uri=repository_uri)

    assert api.patch_project.call_args_list == [call(9, {"enabled": True})]
    assert result.status == {"enabled": True}


def test_project_made_by_hand_that_matches_is_left_alone(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=3)
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_datasets.return_value = [record(dataset=record(id=4))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="main", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results", base_branch="main", enabled=True),
    ]

    result = sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)

    api.patch_project.assert_not_called()
    assert not result.changed


def test_live_project_unassigns_what_the_spec_dropped(api):
    api.find_dataset.return_value = record(id=4)
    api.find_trigger_repository.return_value = record(id=2)
    api.find_results_repository.return_value = record(id=3)
    api.find_project.return_value = record(id=9, enabled=True)
    api.get_project_datasets.return_value = [record(dataset=record(id=4)), record(dataset=record(id=6))]
    api.get_project_trigger_repositories.return_value = [
        record(trigger_repository=record(id=2), watch_dir="specs", base_branch="main", enabled=True),
        record(trigger_repository=record(id=8), watch_dir="specs", base_branch="main", enabled=True),
    ]
    api.get_project_results_repositories.return_value = [
        record(results_repository=record(id=3), target_dir="results", base_branch="main", enabled=True),
    ]

    result = sync.sync_project(api, "cohort", PROJECT, repository_uri=repository_uri)

    api.delete_project_dataset.assert_called_once_with(9, 6)
    api.delete_project_trigger_repository.assert_called_once_with(9, 8)
    api.get_or_assign_dataset.assert_not_called()
    api.put_project_trigger_repository.assert_not_called()
    assert result.changed


def test_delete_never_forces(api):
    api.find_project.return_value = record(id=9)
    sync.delete_project(api, "cohort", PROJECT)
    api.delete_project.assert_called_once_with(9)


# Access

def grant(grant_id, relation, subject_id, subject_type="group"):
    return {"id": grant_id, "relation": relation, "subject_type": subject_type, "subject_id": subject_id}


def test_access_adds_missing_group_grants(api):
    api.get_grants.return_value = [grant(1, "manage", "/roles/operator"), grant(2, "read", "/studies/uc1")]

    changed, applied = sync.sync_access(
        api, "/projects/3",
        [{"group": "/studies/uc1", "relation": "read"}, {"group": "/studies/uc1", "relation": "execute"}], [],
    )

    api.add_grant.assert_called_once_with("/projects/3", "execute", "group", "/studies/uc1")
    api.delete_grant.assert_not_called()
    assert changed
    # read already existed, so the operator did not add it and status.access leaves it out
    assert applied == [{"group": "/studies/uc1", "relation": "execute"}]


def test_access_removes_only_what_it_applied(api):
    api.get_grants.return_value = [
        grant(1, "manage", "/roles/operator"),
        grant(2, "read", "/studies/uc1"),
        grant(3, "execute", "/studies/uc1"),  # an approved data access request, made at runtime
        grant(4, "read", "alice-id", subject_type="user"),
    ]

    changed, applied = sync.sync_access(api, "/global/datasets/12", [], [{"group": "/studies/uc1", "relation": "read"}])

    api.delete_grant.assert_called_once_with("/global/datasets/12", 2)
    api.add_grant.assert_not_called()
    assert (changed, applied) == (True, [])


def test_access_unchanged_sends_nothing(api):
    api.get_grants.return_value = [grant(2, "read", "/studies/uc1")]
    access = [{"group": "/studies/uc1", "relation": "read"}]

    assert sync.sync_access(api, "/projects/3", access, access) == (False, access)
    api.add_grant.assert_not_called()
    api.delete_grant.assert_not_called()


def test_a_grant_the_operator_did_not_add_is_never_deleted(api):
    """A group grant that already existed (an approved access request) stays, even when the spec named it and then drops it"""
    api.get_grants.return_value = [grant(2, "read", "/studies/uc1")]
    access = [{"group": "/studies/uc1", "relation": "read"}]

    changed, applied = sync.sync_access(api, "/projects/3", access, [])
    assert (changed, applied) == (False, [])
    api.add_grant.assert_not_called()

    assert sync.sync_access(api, "/projects/3", [], applied) == (False, [])
    api.delete_grant.assert_not_called()


def test_no_access_list_reads_no_grants(api):
    assert sync.sync_access(api, "/projects/3", [], []) == (False, [])
    api.get_grants.assert_not_called()


def test_access_already_removed_by_hand(api):
    api.get_grants.return_value = []

    changed, _ = sync.sync_access(api, "/projects/3", [], [{"group": "/studies/uc1", "relation": "read"}])

    assert not changed
    api.delete_grant.assert_not_called()


@pytest.mark.parametrize("plural, name, spec, nexus_id, path", [
    ("projects", "uc1", {}, 3, "/projects/3"),
    ("datasets", "cdm", {}, 12, "/global/datasets/12"),
    ("gitproviders", "gitea", {}, 1, "/global/providers/1"),
    ("nodesecrets", "creds", {}, None, "/global/secrets/creds"),
    ("repositories", "r", {"type": "trigger"}, 4, "/global/repositories/triggers/4"),
    ("repositories", "r", {"type": "results"}, 5, "/global/repositories/results/5"),
])
def test_record_path(plural, name, spec, nexus_id, path):
    assert sync.record_path(plural, name, spec, nexus_id) == path


SETTING = {"name": "sensor.task_launcher_sensor", "value": {"enabled": False, "interval_seconds": 10}}


def test_setting_written_when_missing(api):
    api.get_setting.return_value = None

    result = sync.sync_setting(api, "launcher", SETTING)

    api.get_setting.assert_called_once_with("sensor.task_launcher_sensor")
    api.put_setting.assert_called_once_with("sensor.task_launcher_sensor", value=SETTING["value"])
    assert (result.nexus_id, result.changed) == (None, True)


def test_setting_left_alone_when_it_already_has_its_value(api):
    api.get_setting.return_value = dict(SETTING)

    assert not sync.sync_setting(api, "launcher", SETTING).changed
    api.put_setting.assert_not_called()


def test_setting_written_when_its_value_differs(api):
    api.get_setting.return_value = {"name": SETTING["name"], "value": {"enabled": True, "interval_seconds": 10}}

    assert sync.sync_setting(api, "launcher", SETTING).changed
    api.put_setting.assert_called_once_with("sensor.task_launcher_sensor", value=SETTING["value"])


def test_setting_sends_enabled_when_the_resource_sets_it(api):
    api.get_setting.return_value = {"name": SETTING["name"], "value": SETTING["value"], "enabled": True}

    assert sync.sync_setting(api, "launcher", {**SETTING, "enabled": False}).changed
    api.put_setting.assert_called_once_with("sensor.task_launcher_sensor", value=SETTING["value"], enabled=False)


def test_setting_with_only_enabled_leaves_the_value_alone(api):
    spec = {"name": SETTING["name"], "enabled": False}
    api.get_setting.return_value = {"name": SETTING["name"], "value": {"x": 1}, "enabled": True}

    assert sync.sync_setting(api, "launcher", spec).changed
    api.put_setting.assert_called_once_with("sensor.task_launcher_sensor", enabled=False)

    api.put_setting.reset_mock()
    api.get_setting.return_value = {"name": SETTING["name"], "value": {"x": 1}, "enabled": False}
    assert not sync.sync_setting(api, "launcher", spec).changed
    api.put_setting.assert_not_called()


def test_setting_deleted_only_when_it_exists(api):
    api.get_setting.return_value = None
    sync.delete_setting(api, "launcher", SETTING)
    api.delete_setting.assert_not_called()

    api.get_setting.return_value = dict(SETTING)
    sync.delete_setting(api, "launcher", SETTING)
    api.delete_setting.assert_called_once_with("sensor.task_launcher_sensor")


def test_setting_record_path_is_its_name():
    assert sync.record_path("settings", "launcher", SETTING, None) == "/global/settings/sensor.task_launcher_sensor"
