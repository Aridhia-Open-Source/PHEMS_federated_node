from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests

from fednode.clients.dagster.client import LOCATION, REPOSITORY, DagsterClient
from fednode.http import DEFAULT_TIMEOUT, BaseSession, ClientError, ClientTimeout, RetryAdapter


def reply(data=None, errors=None, status_code=200):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.ok = status_code < 400
    resp.json.return_value = {k: v for k, v in {"data": data, "errors": errors}.items() if v is not None}
    return resp


@pytest.fixture
def session():
    """What every request goes through: `session.request` is the `requests.Session.request` the client sends with."""
    with patch("requests.Session.request") as request:
        yield SimpleNamespace(request=request)


@pytest.fixture
def dagster(session):
    return DagsterClient("http://dagster:3000/")


def sent(session, call=-1):
    return session.request.call_args_list[call].kwargs["json"]


def test_no_connection_is_reused(dagster):
    assert dagster.headers["Connection"] == "close"


def test_the_client_is_a_session_on_the_dagster_address(dagster):
    assert isinstance(dagster, BaseSession)
    assert isinstance(dagster.adapter, RetryAdapter)
    assert dagster.base_url == "http://dagster:3000"


def test_the_webserver_needs_no_auth_so_no_token_is_sent_and_nothing_signs_in(session, dagster):
    session.request.return_value = reply({"runsOrError": {"__typename": "Runs", "results": []}})

    dagster.get_task_run(7)

    assert dagster.auth_status_codes == frozenset()
    assert "Authorization" not in dagster.headers
    assert "headers" not in session.request.call_args.kwargs


def test_a_401_is_an_error_not_a_reason_to_sign_in(session, dagster):
    session.request.return_value = reply(status_code=401)
    session.request.return_value.json.return_value = {}

    with pytest.raises(ClientError, match="401"):
        dagster.list_sensors()

    session.request.assert_called_once()


def test_no_cookies_are_kept(dagster):
    assert dagster.cookies._policy.allowed_domains() == ()


def test_the_query_is_posted_to_graphql_with_the_default_timeout(session, dagster):
    session.request.return_value = reply({"runsOrError": {"__typename": "Runs", "results": []}})

    dagster.get_task_run(7)

    assert session.request.call_args.args == ("POST", "http://dagster:3000/graphql")
    assert dagster.timeout == dagster.adapter.timeout == DEFAULT_TIMEOUT


def test_the_timeout_can_be_overridden():
    client = DagsterClient("http://dagster:3000", timeout=(3, 30))

    assert client.timeout == client.adapter.timeout == (3, 30)


class TestErrors:
    def test_a_timeout_is_a_client_timeout(self, session, dagster):
        session.request.side_effect = requests.ReadTimeout("slow")

        with pytest.raises(ClientTimeout):
            dagster.list_sensors()

    def test_an_unreachable_dagster_is_a_client_error(self, session, dagster):
        session.request.side_effect = requests.ConnectionError("refused")

        with pytest.raises(ClientError, match="unreachable"):
            dagster.list_sensors()

    def test_a_status_error_is_a_client_error(self, session, dagster):
        resp = reply(status_code=503)
        resp.json.return_value = {}
        session.request.return_value = resp

        with pytest.raises(ClientError, match="503"):
            dagster.list_sensors()

    def test_an_answer_that_is_not_json_is_a_client_error(self, session, dagster):
        resp = reply(status_code=502)
        resp.json.side_effect = ValueError("not json")
        session.request.return_value = resp

        with pytest.raises(ClientError, match="502 without JSON"):
            dagster.list_sensors()

    def test_graphql_errors_are_a_client_error_with_the_first_message(self, session, dagster):
        session.request.return_value = reply(errors=[{"message": "bad query"}, {"message": "other"}])

        with pytest.raises(ClientError, match="bad query"):
            dagster.list_sensors()

    def test_an_error_type_is_a_client_error_with_its_message(self, session, dagster):
        session.request.return_value = reply({"startSensor": {"__typename": "SensorNotFoundError", "message": "no x"}})

        with pytest.raises(ClientError, match="SensorNotFoundError: no x"):
            dagster.start_sensor("x")


class TestSensors:
    def test_listing_gives_status_last_tick_and_the_ids_to_change_it(self, session, dagster):
        session.request.return_value = reply({"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [{
            "name": "repo",
            "location": {"name": "loc"},
            "sensors": [
                {"name": "ticked", "minIntervalSeconds": 30, "sensorState": {"id": "i1", "status": "RUNNING", "ticks": [
                    {"timestamp": 0, "status": "FAILURE"}]}},
                {"name": "fresh", "minIntervalSeconds": 5, "sensorState": {"id": "i2", "status": "STOPPED", "ticks": []}},
            ],
        }]}})

        sensors = dagster.list_sensors()

        assert sensors == [
            {
                "name": "ticked", "status": "RUNNING", "interval_seconds": 30, "last_tick": "1970-01-01T00:00:00+00:00", "error": True,
                "state_id": "i1",
                "selector": {"repositoryLocationName": "loc", "repositoryName": "repo", "sensorName": "ticked"},
            },
            {
                "name": "fresh", "status": "STOPPED", "interval_seconds": 5, "last_tick": None, "error": False, "state_id": "i2",
                "selector": {"repositoryLocationName": "loc", "repositoryName": "repo", "sensorName": "fresh"},
            },
        ]

    def test_reloading_the_code_location_names_it(self, session, dagster):
        session.request.return_value = reply({"reloadRepositoryLocation": {
            "__typename": "WorkspaceLocationEntry", "name": "dagster-fn"}})

        dagster.reload_location()

        assert sent(session)["variables"] == {"name": "dagster-fn"}

    def test_a_reload_dagster_refuses_is_an_error(self, session, dagster):
        session.request.return_value = reply({"reloadRepositoryLocation": {
            "__typename": "ReloadNotSupported", "message": "no"}})

        with pytest.raises(ClientError, match="ReloadNotSupported"):
            dagster.reload_location()

    def test_starting_a_listed_sensor_sends_its_own_selector(self, session, dagster):
        session.request.return_value = reply({"startSensor": {"__typename": "Sensor", "sensorState": {"status": "RUNNING"}}})
        sensor = {"selector": {"repositoryLocationName": "loc", "repositoryName": "repo", "sensorName": "s"}}

        dagster.set_sensor_status(sensor, "RUNNING")

        assert sent(session)["variables"] == {"selector": sensor["selector"]}

    def test_stopping_a_listed_sensor_sends_its_state_id(self, session, dagster):
        session.request.return_value = reply({"stopSensor": {
            "__typename": "StopSensorMutationResult", "instigationState": {"status": "STOPPED"}}})

        dagster.set_sensor_status({"state_id": "i1"}, "STOPPED")

        assert sent(session)["variables"] == {"id": "i1"}

    def test_a_sensor_is_selected_by_name_in_the_code_location(self, session, dagster):
        session.request.return_value = reply({"sensorOrError": {"__typename": "Sensor", "sensorState": {"id": "i1"}}})

        assert dagster.get_sensor_state("s") == {"id": "i1"}
        assert sent(session)["variables"] == {
            "selector": {"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY, "sensorName": "s"}
        }

    def test_ticks_are_asked_for_with_a_limit(self, session, dagster):
        session.request.return_value = reply({"sensorOrError": {
            "__typename": "Sensor", "sensorState": {"ticks": [{"id": "t1"}]}}})

        assert dagster.get_sensor_ticks("s", limit=5) == [{"id": "t1"}]
        assert sent(session)["variables"]["limit"] == 5

    def test_stopping_by_name_looks_up_the_state_id_first(self, session, dagster):
        session.request.side_effect = [
            reply({"sensorOrError": {"__typename": "Sensor", "sensorState": {"id": "i1"}}}),
            reply({"stopSensor": {"__typename": "StopSensorMutationResult", "instigationState": {"status": "STOPPED"}}}),
        ]

        assert dagster.stop_sensor("s") == "STOPPED"
        assert sent(session) == {"query": sent(session)["query"], "variables": {"id": "i1"}}

    def test_starting_by_name_returns_the_new_status(self, session, dagster):
        session.request.return_value = reply({"startSensor": {"__typename": "Sensor", "sensorState": {"status": "RUNNING"}}})

        assert dagster.start_sensor("s") == "RUNNING"


class TestTaskRun:
    def test_the_run_is_found_by_the_task_id_tag(self, session, dagster):
        run = {"runId": "r1", "status": "SUCCESS", "jobName": "job", "tags": []}
        session.request.return_value = reply({"runsOrError": {"__typename": "Runs", "results": [run]}})

        assert dagster.get_task_run(7) == run
        assert sent(session)["variables"] == {"filter": {"tags": [{"key": "fn/task_id", "value": "7"}]}}

    def test_a_task_without_a_run_has_none(self, session, dagster):
        session.request.return_value = reply({"runsOrError": {"__typename": "Runs", "results": []}})

        assert dagster.get_task_run(7) is None
