from unittest.mock import MagicMock

import pytest

from fednode.clients.nexus.client import BackendAPI
from fednode.clients.nexus.models import Dataset, ProjectTriggerRepository, ResultsRepository, TriggerRepository

SECRET = {"id": 3, "project_id": 1, "label": "l", "provider": "K8S", "key": "k", "namespace": "fn", "enabled": True}
PROVIDER = {
    "id": 1, "name": "gitea-gitea.fn.svc", "type": "gitea", "uri": "http://gitea.fn.svc", "api_uri": "http://gitea.fn.svc/api/v1",
    "enabled": True,
}
TRIGGER_REPOSITORY = {
    "id": 1, "uri": "http://gitea.fn.svc/gitea_admin/trigger", "repo_path": "gitea_admin/trigger", "provider": PROVIDER,
    "secret": SECRET, "enabled": True, "pr_cursor": "2026-01-01T00:00:00Z",
}
TRIGGER_ASSIGNMENT = {
    "id": 5, "project_id": 7, "trigger_repository": TRIGGER_REPOSITORY, "watch_dir": "specs/", "base_branch": "main",
    "pr_cursor": "2026-01-01T00:00:00Z", "enabled": True, "revoked": False, "active": True,
}
DATASET = {
    "id": 1, "secret": SECRET, "name": "cdm", "host": "db", "port": 5432,
    "type": "postgres", "slug": "cdm", "url": "https://db/cdm", "enabled": True,
}


def response(body, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body
    return resp


@pytest.fixture
def session():
    return MagicMock()


@pytest.fixture
def api(session):
    return BackendAPI(session=session, logger=MagicMock())


def test_create_dataset_body(api, session):
    session.post.return_value = response(DATASET)

    api.create_dataset(
        name="cdm", host="db", port=5432, db_type="postgres",
        secret_label="creds", read_schema="cdm",
    )

    assert session.post.call_args.args == ("/global/datasets",)
    assert session.post.call_args.kwargs["json"] == {
        "name": "cdm", "host": "db", "port": 5432, "type": "postgres",
        "secret_label": "creds", "read_schema": "cdm", "write_schema": None,
    }


ASSIGNMENT = {"id": 5, "project_id": 7, "dataset": DATASET, "enabled": True, "revoked": False, "active": True}


class TestProjectDatasets:
    def test_find_project_dataset_by_name_is_case_insensitive(self, api, session):
        session.get.return_value = response([ASSIGNMENT])

        assert api.find_project_dataset("CDM", 7).id == 5
        assert api.find_project_dataset("other", 7) is None
        assert session.get.call_args.args == ("/projects/7/datasets",)

    def test_get_or_assign_reuses_an_existing_assignment(self, api, session):
        session.get.return_value = response([ASSIGNMENT])
        dataset = api.find_project_dataset("cdm", 7).dataset

        assert api.get_or_assign_dataset(7, dataset).id == 5
        session.post.assert_not_called()

    def test_get_or_assign_assigns_when_missing(self, api, session):
        session.get.return_value = response([])
        session.put.return_value = response(ASSIGNMENT)
        dataset = Dataset(**DATASET)

        assert api.get_or_assign_dataset(7, dataset).project_id == 7
        assert session.put.call_args.args == ("/projects/7/datasets/1",)
        assert session.put.call_args.kwargs["json"] == {}


RESULTS_REPOSITORY = {
    "id": 2, "uri": "http://gitea.fn.svc:4000/fn/results", "repo_path": "fn/results",
    "provider": {
        **PROVIDER, "id": 2, "name": "gitea-gitea.fn.svc:4000", "uri": "http://gitea.fn.svc:4000",
        "api_uri": "http://gitea.fn.svc:4000/api/v1",
    },
    "secret": {
        "id": 1, "label": "creds", "description": None, "provider": "K8S", "key": "fn-creds", "namespace": None, "enabled": True,
        "created_at": "2026-01-01 00:00:00", "updated_at": "2026-01-01 00:00:00",
    },
    "enabled": True,
}
RESULTS_ASSIGNMENT = {
    "id": 5, "project_id": 7, "results_repository": RESULTS_REPOSITORY, "target_dir": "results", "base_branch": "main",
    "owned_by_federated_node": True, "enabled": True, "revoked": False, "active": True,
}


class TestResultsRepositories:
    def test_find_is_global_and_by_normalised_uri(self, api, session):
        session.get.return_value = response([RESULTS_REPOSITORY])

        assert api.find_results_repository("http://gitea.fn.svc:4000/fn/results.git").id == 2
        assert api.find_results_repository("gitea.fn.svc:4000/fn/other") is None
        assert session.get.call_args.args == ("/global/repositories/results",)

    def test_get_or_create_reuses_an_existing_repository(self, api, session):
        session.get.return_value = response([RESULTS_REPOSITORY])

        assert api.get_or_create_results_repository("gitea.fn.svc:4000/fn/results", provider_id=2, secret_label="creds").id == 2
        session.post.assert_not_called()

    def test_create_posts_no_project(self, api, session):
        session.get.return_value = response([])
        session.post.return_value = response(RESULTS_REPOSITORY)

        api.get_or_create_results_repository("gitea.fn.svc:4000/fn/other", provider_id=2, secret_label="creds")

        assert session.post.call_args.args == ("/global/repositories/results",)
        assert session.post.call_args.kwargs["json"] == {
            "provider_id": 2, "repo_path": "fn/other", "secret_label": "creds",
        }

    def test_assign_reuses_the_projects_assignment(self, api, session):
        session.get.return_value = response([RESULTS_ASSIGNMENT])

        assert api.get_or_assign_results_repository(7, ResultsRepository(**RESULTS_REPOSITORY), "results", "main").id == 5
        assert session.get.call_args.args == ("/projects/7/repositories/results",)
        session.post.assert_not_called()

    def test_assign_posts_to_the_project(self, api, session):
        session.get.return_value = response([])
        session.put.return_value = response(RESULTS_ASSIGNMENT)
        repository = ResultsRepository(**RESULTS_REPOSITORY)

        assert api.get_or_assign_results_repository(7, repository, "results", "main").project_id == 7
        assert session.put.call_args.args == ("/projects/7/repositories/results/2",)
        assert session.put.call_args.kwargs["json"] == {"target_dir": "results", "base_branch": "main"}


class TestGitProviders:
    def create(self, api):
        return api.get_or_create_git_provider(
            uri="http://gitea.fn.svc", name="gitea-gitea.fn.svc", type="gitea", api_uri="http://gitea.fn.svc/api/v1"
        )

    def test_an_existing_provider_is_reused_by_its_uri(self, api, session):
        session.get.return_value = response([PROVIDER])

        assert self.create(api).id == 1
        assert session.get.call_args.args == ("/global/providers",)
        session.post.assert_not_called()

    def test_a_missing_provider_is_created(self, api, session):
        session.get.return_value = response([{**PROVIDER, "uri": "http://other"}])
        session.post.return_value = response(PROVIDER)

        assert self.create(api).id == 1
        assert session.post.call_args.args == ("/global/providers",)
        assert session.post.call_args.kwargs["json"] == {
            "name": "gitea-gitea.fn.svc", "type": "gitea", "uri": "http://gitea.fn.svc",
            "api_uri": "http://gitea.fn.svc/api/v1",
        }

    def test_delete(self, api, session):
        api.delete_git_provider(1)

        assert session.delete.call_args.args == ("/global/providers/1",)


class TestTriggerRepositories:
    """The global repository (find or create) and the project's assignment of it (find or assign)."""

    def create(self, api, uri):
        return api.get_or_create_trigger_repository(uri=uri, provider_id=1, secret_label="l")

    @pytest.mark.parametrize("uri", [
        "http://gitea.fn.svc/gitea_admin/trigger",
        "https://gitea.fn.svc/gitea_admin/trigger/",
        "https://Gitea.FN.svc/gitea_admin/Trigger",
        "gitea.fn.svc/gitea_admin/trigger",
    ])
    def test_an_existing_repository_is_matched_with_the_scheme_stripped_and_lowercased(
        self, api, session, uri
    ):
        session.get.return_value = response([TRIGGER_REPOSITORY])

        repo = self.create(api, uri)

        assert repo.id == 1
        assert session.get.call_args.args == ("/global/repositories/triggers",)
        session.post.assert_not_called()

    def test_a_scheme_less_uri_with_a_port_is_matched(self, api, session):
        session.get.return_value = response([{**TRIGGER_REPOSITORY, "uri": "http://gitea.fn.svc:3000/gitea_admin/trigger"}])

        self.create(api, "gitea.fn.svc:3000/gitea_admin/trigger")

        session.post.assert_not_called()

    def test_a_different_uri_creates_a_global_repository(self, api, session):
        session.get.return_value = response([TRIGGER_REPOSITORY])
        session.post.return_value = response(TRIGGER_REPOSITORY)

        self.create(api, "http://gitea.fn.svc/gitea_admin/other")

        assert session.post.call_args.args == ("/global/repositories/triggers",)
        assert session.post.call_args.kwargs["json"] == {
            "provider_id": 1, "repo_path": "gitea_admin/other", "secret_label": "l",
        }

    def test_get_or_assign_reuses_the_projects_assignment(self, api, session):
        session.get.return_value = response([TRIGGER_ASSIGNMENT])

        assignment = api.get_or_assign_repository(
            7, ProjectTriggerRepository(**TRIGGER_ASSIGNMENT).trigger_repository, "specs/", "main"
        )

        assert assignment.id == 5
        assert session.get.call_args.args == ("/projects/7/repositories/triggers",)
        session.post.assert_not_called()

    def test_pull_requests_are_listed_under_the_assignment(self, api, session):
        session.get.return_value = response({"items": [], "total": 0})

        api.get_pull_requests(7, 5)

        assert session.get.call_args.args == ("/projects/7/repositories/triggers/5/pull_requests",)


def test_get_task_results_lists_the_tasks_deliveries(api, session):
    body = [{
        "id": 4, "type": "PR", "task_id": 9, "project_id": 1, "results_repository_id": 2, "step": "OPENED", "state": "DELIVERED",
        "attempts": 1,
        "branch": None, "commit_sha": "abc", "number": None, "url": None,
        "error": None, "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
    }]
    session.get.return_value = response(body)

    results = api.get_task_results(1, 9)

    session.get.assert_called_once_with("/projects/1/tasks/9/results")
    assert [(r.id, r.step, r.state, r.commit_sha) for r in results] == [(4, "OPENED", "DELIVERED", "abc")]


def test_settings_routes(api, session):
    session.get.return_value = response([
        {"name": "a", "value": False, "enabled": True}, {"name": "b", "value": {"x": 1}, "enabled": True},
        {"name": "c", "value": 1, "enabled": False},
    ])

    assert [setting["name"] for setting in api.list_settings()] == ["a", "b", "c"]
    session.get.assert_called_once_with("/global/settings", params=None)

    api.put_setting("a", True)
    session.put.assert_called_once_with("/global/settings/a", json={"value": True})

    api.delete_setting("a")
    session.delete.assert_called_once_with("/global/settings/a")


def test_list_settings_of_a_group_sends_the_group(api, session):
    session.get.return_value = response([])

    api.list_settings(group="sensor")

    session.get.assert_called_once_with("/global/settings", params={"group": "sensor"})


def test_create_setting_is_false_when_it_exists(api, session):
    session.post.return_value = response({"name": "sensor.a"}, status_code=201)
    assert api.create_setting("sensor.a", {}, True) is True
    session.post.assert_called_once_with(
        "/global/settings", json={"name": "sensor.a", "value": {}, "enabled": True}, raise_for_status=False
    )

    session.post.return_value = response({"error": "exists"}, status_code=409)
    assert api.create_setting("sensor.a", {}, True) is False


def test_get_setting_is_none_when_missing(api, session):
    session.get.return_value = response({"error": "Setting a does not exist"}, status_code=404)
    assert api.get_setting("a") is None

    session.get.return_value = response({"name": "a", "value": 1, "enabled": True})
    assert api.get_setting("a")["enabled"] is True
    session.get.assert_called_with("/global/settings/a", raise_for_status=False)


def test_grants_routes(api, session):
    session.post.return_value = response({"id": 5})

    api.add_grant("/projects/3", "read", "group", "/studies/uc1")
    api.delete_grant("/global/secrets/creds", 5)

    assert session.post.call_args.args == ("/projects/3/grants",)
    assert session.post.call_args.kwargs["json"] == {"relation": "read", "subject_type": "group", "subject_id": "/studies/uc1"}
    session.delete.assert_called_once_with("/global/secrets/creds/grants/5")
