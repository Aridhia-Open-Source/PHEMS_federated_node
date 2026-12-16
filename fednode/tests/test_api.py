import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from fednode.clients.nexus.client import BackendAPI
from fednode.clients.nexus.models import (
    Dataset, GitToken, ProjectDataset, ProjectTriggerRepository, PullRequestResultStep, PullRequestTrigger, ResultState, TaskResources, TriggerRepository,
)
from fednode.tests.samples import SAMPLE_SECRET, SAMPLE_DATASET, SAMPLE_PR, SAMPLE_REPOSITORY_OBJ, SAMPLE_TRIGGER_REPOSITORY, make_response





@pytest.fixture
def session():
    return MagicMock()


@pytest.fixture
def api(session):
    return BackendAPI(session=session, logger=MagicMock())


class TestLogin:
    def test_the_access_token_is_sent_not_the_refresh_token(self, api, session):
        session.post.return_value = make_response({"token": "t", "refresh_token": "r"})

        api.login("user", "pass")

        session.hold_token.assert_called_once_with("t")

    def test_an_answer_without_a_token_holds_none(self, api, session):
        session.post.return_value = make_response({})

        api.login("user", "pass")

        session.hold_token.assert_not_called()

    def test_credentials_are_form_encoded(self, api, session):
        session.post.return_value = make_response({"token": "t"})

        api.login("user", "pass")

        assert session.post.call_args.args[0] == "/login"
        assert session.post.call_args.kwargs["data"] == {
            "username": "user", "password": "pass",
        }

    def test_the_login_is_sent_without_a_token_and_does_not_sign_in_first(self, api, session):
        session.post.return_value = make_response({"token": "t"})

        api.login("user", "pass")

        assert session.post.call_args.kwargs["authenticated"] is False


class TestRepositories:
    def test_get_repositories(self, api, session):
        session.get.return_value = make_response([SAMPLE_REPOSITORY_OBJ])

        repos = api.get_project_trigger_repositories(4)

        assert [type(r) for r in repos] == [ProjectTriggerRepository]
        assert repos[0].repo_path == "org/repo"

    def test_get_active_repositories(self, api, session):
        session.get.return_value = make_response([SAMPLE_REPOSITORY_OBJ])

        api.get_project_trigger_repositories(4, active=True)

        session.get.assert_called_once_with("/projects/4/repositories/triggers", params={"active": "true"})

    def test_get_all_repositories_sends_no_filter(self, api, session):
        session.get.return_value = make_response([SAMPLE_REPOSITORY_OBJ])

        api.get_project_trigger_repositories(4)

        session.get.assert_called_once_with("/projects/4/repositories/triggers", params=None)

    def test_get_repository(self, api, session):
        session.get.return_value = make_response(SAMPLE_REPOSITORY_OBJ)

        assert api.get_project_trigger_repository(4, 1).trigger_repository.id == 1
        session.get.assert_called_once_with("/projects/4/repositories/triggers/1")

    def test_patch_repository(self, api, session):
        session.patch.return_value = make_response(SAMPLE_REPOSITORY_OBJ)

        api.patch_project_trigger_repository(4, 1, {"base_branch": "dev"})

        assert session.patch.call_args.args[0] == "/projects/4/repositories/triggers/1"
        assert session.patch.call_args.kwargs["json"] == {"base_branch": "dev"}

    def test_create_repository_is_global(self, api, session):
        session.post.return_value = make_response(SAMPLE_TRIGGER_REPOSITORY)

        repo = api.create_repository(1, "org/repo", "creds")

        assert type(repo) is TriggerRepository
        assert session.post.call_args.args == ("/global/repositories/triggers",)
        assert set(session.post.call_args.kwargs["json"]) == {"provider_id", "repo_path", "secret_label"}

    def test_assign_repository_puts_under_the_project(self, api, session):
        session.put.return_value = make_response(SAMPLE_REPOSITORY_OBJ)

        assignment = api.assign_repository(4, 1, "specs", "main")

        assert type(assignment) is ProjectTriggerRepository
        assert session.put.call_args.args == ("/projects/4/repositories/triggers/1",)
        assert session.put.call_args.kwargs["json"] == {"watch_dir": "specs", "base_branch": "main"}

    def test_delete_repository(self, api, session):
        api.delete_repository(3)

        session.delete.assert_called_once_with("/global/repositories/triggers/3")


class TestPullRequests:
    def _page(self, prs, total):
        return make_response({"items": prs, "total": total})

    def test_single_page(self, api, session):
        session.get.return_value = self._page([SAMPLE_PR], 1)

        prs = api.get_pull_requests(project_id=1, repository_id=1, state="UNKNOWN")

        assert [type(p) for p in prs] == [PullRequestTrigger]
        assert session.get.call_count == 1

    def test_pagination_follows_the_total(self, api, session):
        second = {**SAMPLE_PR, "number": 6}
        session.get.side_effect = [self._page([SAMPLE_PR], 2), self._page([second], 2)]

        prs = api.get_pull_requests(project_id=1, repository_id=1, state="UNKNOWN")

        assert [p.number for p in prs] == [5, 6]
        assert session.get.call_args_list[1].kwargs["params"]["page"] == 2

    def test_pagination_stops_on_an_empty_page(self, api, session):
        session.get.side_effect = [self._page([SAMPLE_PR], 99), self._page([], 99)]

        assert len(api.get_pull_requests(project_id=1, repository_id=1, state="UNKNOWN")) == 1

    def test_the_state_is_sent_as_a_query_param(self, api, session):
        session.get.return_value = self._page([], 0)

        api.get_pull_requests(project_id=1, repository_id=1, state="UNKNOWN")

        assert session.get.call_args.kwargs["params"]["state"] == "UNKNOWN"

    def test_get_task_trigger_reads_the_pull_request_and_its_repository(self, api, session):
        session.get.return_value = make_response({
            **SAMPLE_PR, "trigger_repository": {"id": 1, "repo_path": "org/repo", "uri": "github.com/org/repo"},
            "spec_raw": '{"spec": {"image": "a/b:1"}}',
        })

        trigger = api.get_task_trigger(1, 9)

        session.get.assert_called_once_with("/projects/1/tasks/9/trigger", raise_for_status=False)
        assert (trigger.number, trigger.trigger_repository.repo_path) == (SAMPLE_PR["number"], "org/repo")
        assert trigger.spec_raw == '{"spec": {"image": "a/b:1"}}'

    def test_get_task_trigger_is_none_for_a_task_requested_through_the_api(self, api, session):
        session.get.return_value = make_response({"detail": "no pull request trigger"}, status_code=404)

        assert api.get_task_trigger(1, 9) is None

    def test_get_task_config_reads_whether_the_task_configuration_is_current(self, api, session):
        body = {"current": False, "changes": ["image changed"], "config_hash": "abc"}
        session.get.return_value = make_response(body)

        assert api.get_task_config(1, 9) == body

        session.get.assert_called_once_with("/projects/1/tasks/9/config")

    def test_launch_task_posts_once_and_parses_the_decision(self, api, session):
        session.post.return_value = make_response({
            "outcome": "launch", "cause": None, "task": SAMPLE_TASK, "dataset": None,
        })

        decision = api.launch_task(1, 9)

        assert session.post.call_args.args[0] == "/projects/1/tasks/9/launch"
        assert (decision.outcome, decision.task.id, decision.dataset) == ("launch", SAMPLE_TASK["id"], None)

    def test_create_task_resources_posts_for_the_run_and_returns_the_names(self, api, session):
        session.post.return_value = make_response({"secret": "task-9-run-1", "config_map": None})

        resources = api.create_task_resources(1, 9, "run-1")

        assert session.post.call_args.args[0] == "/projects/1/tasks/9/runs/run-1/resources"
        assert (resources.secret, resources.config_map) == ("task-9-run-1", None)

    def test_a_sample_resources_response_of_the_backend_parses(self):
        """The sample is checked against the real response by nexus-api's tests/test_task_run_resources.py."""
        sample = json.loads((Path(__file__).parent / "contract" / "task_resources_response.json").read_text())

        resources = TaskResources.model_validate(sample)

        assert resources.secret == "task-1-5b1f8c2e-0d3a-4c57-9a5e-6f2d1c7b8a90"
        assert resources.config_map == resources.secret + "-config"

    def test_launch_task_of_a_task_no_longer_pending_is_none(self, api, session):
        session.post.return_value = MagicMock(status_code=409, text="not PENDING")

        assert api.launch_task(1, 9) is None

    def test_launch_task_raises_on_another_error(self, api, session):
        response = MagicMock(status_code=500)
        response.raise_for_status.side_effect = RuntimeError("boom")
        session.post.return_value = response

        with pytest.raises(RuntimeError):
            api.launch_task(1, 9)

    def test_batch_creation(self, api, session):
        session.post.return_value = make_response({"created": [1], "existing": [2]})

        result = api.create_pull_requests_batch(3, [{"number": 1}, {"number": 2}])

        assert session.post.call_args.args[0] == "/global/repositories/triggers/3/pull_requests"
        assert session.post.call_args.kwargs["json"] == {"pull_requests": [{"number": 1}, {"number": 2}]}
        assert result == {"created": [1], "existing": [2]}

    def test_batch_creation_is_capped(self, api):
        with pytest.raises(ValueError, match="Maximum 100"):
            api.create_pull_requests_batch(3, [{}] * 101)

    def test_patch_pull_request(self, api, session):
        session.patch.return_value = make_response(SAMPLE_PR)

        api.patch_pull_request(4, 1, 5, {"state": "REJECTED", "state_cause": "no spec"})

        assert session.patch.call_args.args[0] == "/projects/4/repositories/triggers/1/pull_requests/5"
        assert session.patch.call_args.kwargs["json"] == {"state": "REJECTED", "state_cause": "no spec"}

    @pytest.mark.parametrize("status_code,created", [(201, True), (200, False)])
    def test_create_task_for_pull_request(self, api, session, status_code, created):
        session.post.return_value = make_response(SAMPLE_TASK, status_code)

        task, was_created = api.create_task_for_pull_request(4, 1, 5, '{"spec": {"image": "a/b:1"}}')

        assert task.id == 9 and was_created is created
        assert session.post.call_args.args == ("/projects/4/repositories/triggers/1/pull_requests/5/task",)
        assert session.post.call_args.kwargs["json"] == {"spec_raw": '{"spec": {"image": "a/b:1"}}'}


class TestDatasets:
    def test_get_datasets_reads_every_page(self, api, session):
        session.get.side_effect = [
            make_response({"items": [SAMPLE_DATASET], "pages": 2}),
            make_response({"items": [SAMPLE_DATASET], "pages": 2}),
        ]

        datasets = api.get_datasets()

        assert [type(d) for d in datasets] == [Dataset, Dataset]

    def test_get_dataset(self, api, session):
        session.get.return_value = make_response(SAMPLE_DATASET)

        assert api.get_dataset(1).name == "cdm"
        session.get.assert_called_once_with("/global/datasets/1")

    def test_get_project_dataset_finds_the_assignment_by_dataset_id(self, api, session):
        assignment = {"project_id": 1, "dataset": SAMPLE_DATASET, "enabled": True, "revoked": False, "active": True}
        session.get.return_value = make_response(assignment)

        found = api.get_project_dataset(1, 1)

        assert isinstance(found, ProjectDataset) and found.dataset.id == 1
        session.get.assert_called_once_with("/projects/1/datasets/1")

    def test_create_dataset(self, api, session):
        session.post.return_value = make_response(SAMPLE_DATASET)

        api.create_dataset(
            name="cdm", host="db.host", port=5432, db_type="postgres",
            secret_label="cdm-creds", read_schema="cdm",
        )

        assert session.post.call_args.args == ("/global/datasets",)
        assert session.post.call_args.kwargs["json"] == {
            "name": "cdm", "host": "db.host", "port": 5432, "type": "postgres",
            "secret_label": "cdm-creds", "read_schema": "cdm", "write_schema": None,
        }


SAMPLE_PROJECT = {"id": 1, "name": "proj", "enabled": True, "default_dataset_id": 1}
SAMPLE_TASK = {
    "id": 9, "name": "t", "spec": {"image": "a/b:1", "dataset_id": 1, "env": {}}, "attempt": 1, "trigger_id": 4, "status": "PENDING", "requested_by": "u",
    "project_id": 1, "project_name": "proj", "dataset_name": None, "executor_run_id": None, "exit_code": None,
    "started_at": None, "completed_at": None,
}


def page(items, pages):
    return make_response({"items": items, "page": 1, "size": 100, "total": len(items), "pages": pages})


class TestProjects:
    def test_get_projects_follows_the_pages(self, api, session):
        second = {**SAMPLE_PROJECT, "id": 2, "enabled": False}
        session.get.side_effect = [page([SAMPLE_PROJECT], 2), page([second], 2)]

        projects = api.get_projects()

        assert [(p.id, p.enabled) for p in projects] == [(1, True), (2, False)]
        assert session.get.call_args_list[1].kwargs["params"]["page"] == 2

    def test_filters_are_sent_as_query_options(self, api, session):
        session.get.return_value = page([], 0)

        api.get_projects(enabled=True)

        assert session.get.call_args.kwargs["params"] == {"enabled": "true", "page": 1, "size": 100}

    def test_no_projects(self, api, session):
        session.get.return_value = page([], 0)

        assert api.get_projects() == []


class TestTasks:
    def test_get_tasks_lists_all_projects_in_a_status(self, api, session):
        session.get.return_value = page([SAMPLE_TASK], 1)

        tasks = api.get_tasks(status="PENDING")

        assert [t.id for t in tasks] == [9]
        assert session.get.call_args.args == ("/tasks",)
        assert session.get.call_args.kwargs["params"] == {
            "status": "PENDING", "project_enabled": "true", "page": 1, "size": 100,
        }

    def test_get_tasks_takes_several_statuses_and_any_project(self, api, session):
        session.get.return_value = page([SAMPLE_TASK], 1)

        api.get_tasks(status=["PENDING", "RUNNING"], project_enabled=False)

        assert session.get.call_args.kwargs["params"] == {"status": "PENDING,RUNNING", "page": 1, "size": 100}

    def test_get_tasks_follows_the_pages(self, api, session):
        second = {**SAMPLE_TASK, "id": 10}
        session.get.side_effect = [page([SAMPLE_TASK], 2), page([second], 2)]

        tasks = api.get_tasks(status="PENDING")

        assert [t.id for t in tasks] == [9, 10]
        assert session.get.call_args_list[1].kwargs["params"]["page"] == 2

    def test_patch_task_reads_the_run_fields(self, api, session):
        session.patch.return_value = make_response({**SAMPLE_TASK, "executor_run_id": "r1", "exit_code": 0})

        task = api.patch_task(1, 9, {"status": "QUEUED"})

        assert (task.executor_run_id, task.exit_code) == ("r1", 0)
        assert session.patch.call_args.args == ("/projects/1/tasks/9",)
        assert session.patch.call_args.kwargs["json"] == {"status": "QUEUED"}


class TestResults:
    RESULT = {"id": 9, "type": "PR", "task_id": 7, "project_id": 1, "results_repository_id": 5, "step": "UNKNOWN", "state": "IN_PROGRESS",
              "attempts": 0}

    ASSIGNMENT = {
        "project_id": 1,
        "results_repository": {
            "id": 2, "uri": "http://h/o/r", "repo_path": "o/r", "secret": SAMPLE_SECRET, "enabled": True,
            "provider": {
                "id": 1, "name": "gitea", "type": "gitea", "uri": "http://h", "api_uri": "http://h/api/v1", "enabled": True,
            },
        },
        "base_branch": "main", "target_dir": "results", "owned_by_federated_node": True, "enabled": True, "revoked": False, "active": True,
    }

    def test_a_global_results_repository_is_fetched_by_its_id(self, api, session):
        session.get.return_value = make_response(self.ASSIGNMENT["results_repository"])

        result = api.get_global_results_repository(2)

        session.get.assert_called_once_with("/global/repositories/results/2")
        assert (result.id, result.repo_path) == (2, "o/r")

    def test_the_results_repository_is_fetched_by_project_and_assignment_id(self, api, session):
        session.get.return_value = make_response(self.ASSIGNMENT)

        result = api.get_results_repository_by_id(1, 2)

        session.get.assert_called_once_with("/projects/1/repositories/results/2")
        assert result.results_repository.id == 2

    @pytest.mark.parametrize("kind,segment", [("trigger", "triggers"), ("results", "results")])
    def test_a_repository_token_is_posted_for_the_kind_the_repository_and_project(self, api, session, kind, segment):
        session.post.return_value = make_response({"token": "tok", "expires_at": "2026-01-01T01:00:00Z"})

        token = api.get_repository_token(kind, 2, 4)

        session.post.assert_called_once_with(f"/global/repositories/{segment}/2/token", json={"project_id": 4})
        assert token == GitToken(token="tok", expires_at="2026-01-01T01:00:00Z")

    def test_a_repository_token_without_a_project_sends_null(self, api, session):
        session.post.return_value = make_response({"token": "tok", "expires_at": "2026-01-01T01:00:00Z"})

        api.get_repository_token("trigger", 2)

        assert session.post.call_args.kwargs["json"] == {"project_id": None}

    def test_create_posts_the_task_and_repository(self, api, session):
        session.post.return_value = make_response(self.RESULT)

        api.create_result(1, 7, 5)

        session.post.assert_called_once_with("/projects/1/results", json={"task_id": 7, "results_repository_id": 5})

    def test_patch_and_list(self, api, session):
        session.patch.return_value = make_response({**self.RESULT, "step": "PUSHED"})
        session.get.return_value = make_response([self.RESULT])

        assert api.patch_result(1, 9, {"step": "PUSHED"}).step == PullRequestResultStep.PUSHED
        assert api.get_task_results(1, 7)[0].id == 9
        session.patch.assert_called_once_with("/projects/1/results/9", json={"step": "PUSHED"})
        session.get.assert_called_once_with("/projects/1/tasks/7/results")

    def test_list_by_step(self, api, session):
        session.get.return_value = make_response([{**self.RESULT, "step": "OPENED"}])

        (result,) = api.get_results_by_step(1, ["PUSHED", "OPENED"])

        assert result.step == PullRequestResultStep.OPENED
        session.get.assert_called_once_with("/projects/1/results", params={"step": ["PUSHED", "OPENED"]})

    def test_list_by_state(self, api, session):
        session.get.return_value = make_response([{**self.RESULT, "state": "FAILED"}])

        (result,) = api.get_results_by_state(1, "FAILED")

        assert result.state == ResultState.FAILED
        session.get.assert_called_once_with("/projects/1/results", params={"state": "FAILED"})

    def test_list_by_state_with_an_active_resource(self, api, session):
        session.get.return_value = make_response([])

        api.get_results_by_state(1, "FAILED", active_resource=True)

        session.get.assert_called_once_with("/projects/1/results", params={"state": "FAILED", "active_resource": "true"})


class TestDeletes:
    """Never forced (ADR 0032): a delete that would take a project's resources with it is refused with a 409"""

    @pytest.mark.parametrize("call, path", [
        (lambda api: api.delete_dataset(4), "/global/datasets/4"),
        (lambda api: api.delete_repository(3), "/global/repositories/triggers/3"),
        (lambda api: api.delete_results_repository(5), "/global/repositories/results/5"),
        (lambda api: api.delete_project_dataset(9, 4), "/projects/9/datasets/4"),
        (lambda api: api.delete_project_trigger_repository(9, 3), "/projects/9/repositories/triggers/3"),
        (lambda api: api.delete_project_results_repository(9, 5), "/projects/9/repositories/results/5"),
    ])
    def test_each_delete_calls_its_route_without_force(self, api, session, call, path):
        call(api)

        session.delete.assert_called_once_with(path)
