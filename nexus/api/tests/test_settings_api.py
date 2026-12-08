"""/global/settings: node settings, checked on their group: read by admins, the operator and Dagster; changed by the
operator, or by a caller with a grant on the group."""
import pytest

from tests.conftest import claims_for

URL = "/global/settings"
GROUPS = "/global/settings/groups"


@pytest.fixture
def operator_headers(token_claims):
    token_claims["service_token"] = claims_for("id-svc", "svc", "Operator")
    return {"Authorization": "Bearer service_token", "Content-Type": "application/json"}


@pytest.fixture
def su_headers(token_claims):
    token_claims["su_token"] = claims_for("id-su", "su", "SuperUser")
    return {"Authorization": "Bearer su_token", "Content-Type": "application/json"}


def put(client, headers, name, value, **body):
    return client.put(f"{URL}/{name}", headers=headers, json={"value": value, **body})


def group_id(client, headers, name):
    return next(g["id"] for g in client.get(GROUPS, headers=headers).json() if g["name"] == name)


def grant(client, headers, name, relation, user):
    body = {"relation": relation, "subject_type": "user", "subject_id": user}
    return client.post(f"{GROUPS}/{group_id(client, headers, name)}/grants", headers=headers, json=body)


def test_put_creates_then_replaces_a_setting(client, admin_headers, operator_headers):
    response = put(client, operator_headers, "sensor.task_launcher_sensor", {"enabled": False, "interval_seconds": 10})
    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["value"]) == ("sensor.task_launcher_sensor", {"enabled": False, "interval_seconds": 10})
    assert body["updated_by"] == {"id": "id-svc", "username": "svc"}
    assert body["enabled"] is True

    response = put(client, operator_headers, "sensor.task_launcher_sensor", {"enabled": True})
    assert response.json()["value"] == {"enabled": True}
    assert client.get(URL, headers=admin_headers).json() == [response.json()]


def test_put_can_change_only_enabled_of_an_existing_setting(client, admin_headers, operator_headers):
    put(client, operator_headers, "sensor.x", {"a": 1})
    response = client.put(f"{URL}/sensor.x", headers=operator_headers, json={"enabled": False})
    assert response.status_code == 200
    assert (response.json()["value"], response.json()["enabled"]) == ({"a": 1}, False)
    assert client.put(f"{URL}/sensor.new", headers=operator_headers, json={"enabled": False}).status_code == 422


def test_any_json_value_is_kept_as_given(client, admin_headers, operator_headers):
    value = {"a": [1, "two", None], "b": {"c": 1.5}}
    put(client, operator_headers, "sensor.anything", value)
    assert client.get(f"{URL}/sensor.anything", headers=admin_headers).json()["value"] == value


def test_list_is_sorted_by_name(client, admin_headers, operator_headers):
    for name in ("sensor.b", "sensor.a", "tasks.c"):
        put(client, operator_headers, name, 1)
    assert [s["name"] for s in client.get(URL, headers=admin_headers).json()] == ["sensor.a", "sensor.b", "tasks.c"]


def test_delete_removes_a_setting(client, admin_headers, operator_headers):
    put(client, operator_headers, "sensor.x", 1)
    assert client.delete(f"{URL}/sensor.x", headers=operator_headers).status_code == 204
    assert client.get(f"{URL}/sensor.x", headers=admin_headers).status_code == 404
    assert client.delete(f"{URL}/sensor.x", headers=operator_headers).status_code == 404


def test_put_needs_a_value_for_a_new_setting(client, admin_headers, operator_headers):
    assert client.put(f"{URL}/sensor.x", headers=operator_headers, json={}).status_code == 422
    assert client.put(f"{URL}/sensor.x", headers=operator_headers, json={"value": 1, "other": 2}).status_code == 422


def test_dagster_reads_settings_but_cannot_change_them(client, admin_headers, operator_headers, system_headers):
    put(client, operator_headers, "sensor.x", 1)
    assert client.get(URL, headers=system_headers).status_code == 200
    assert client.get(f"{URL}/sensor.x", headers=system_headers).json()["value"] == 1
    assert put(client, system_headers, "sensor.x", 2).status_code == 409
    assert client.delete(f"{URL}/sensor.x", headers=system_headers).status_code == 409


def test_users_can_neither_read_nor_change_settings(client, admin_headers, operator_headers):
    put(client, operator_headers, "sensor.x", 1)
    headers = {"Authorization": "Bearer user_token", "Content-Type": "application/json"}
    assert client.get(URL, headers=headers).json() == []
    assert client.get(f"{URL}/sensor.x", headers=headers).status_code == 409
    assert put(client, headers, "sensor.x", 2).status_code == 409
    assert client.delete(f"{URL}/sensor.x", headers=headers).status_code == 409
    assert client.get(f"{URL}/sensor.x", headers=admin_headers).json()["value"] == 1


def test_an_admin_without_a_grant_reads_but_cannot_change_sensor_settings(client, admin_headers, operator_headers):
    put(client, operator_headers, "sensor.x", 1)
    assert client.get(f"{URL}/sensor.x", headers=admin_headers).json()["value"] == 1
    assert put(client, admin_headers, "sensor.x", 2).status_code == 409
    assert put(client, admin_headers, "sensor.new", 2).status_code == 409
    assert client.delete(f"{URL}/sensor.x", headers=admin_headers).status_code == 409


def test_an_operate_grant_switches_a_sensor_and_changes_its_value_but_adds_nothing(
    client, admin_headers, operator_headers, su_headers, admin_user
):
    put(client, operator_headers, "sensor.x", {"enabled": True})
    assert grant(client, su_headers, "sensor", "operate", admin_user["id"]).status_code == 201

    assert put(client, admin_headers, "sensor.x", {"enabled": False}).json()["value"] == {"enabled": False}
    assert put(client, admin_headers, "sensor.x", {"enabled": False}, enabled=False).json()["enabled"] is False
    assert put(client, admin_headers, "sensor.new", 1).status_code == 409
    assert client.delete(f"{URL}/sensor.x", headers=admin_headers).status_code == 409
    assert put(client, admin_headers, "tasks.x", 1).status_code == 409


def test_the_operator_changes_any_group(client, operator_headers):
    for name in ("sensor.x", "results.x", "tasks.x"):
        assert put(client, operator_headers, name, 1).status_code == 200
        assert put(client, operator_headers, name, 2).json()["value"] == 2
        assert client.delete(f"{URL}/{name}", headers=operator_headers).status_code == 204


def test_a_setting_in_no_group_is_refused(client, operator_headers):
    assert put(client, operator_headers, "nogroup.x", 1).status_code == 404
    assert put(client, operator_headers, "x", 1).status_code == 404


def test_a_grant_reads_a_group_for_a_user(client, operator_headers, su_headers, basic_user):
    put(client, operator_headers, "sensor.x", 1)
    put(client, operator_headers, "tasks.x", 1)
    headers = {"Authorization": "Bearer user_token", "Content-Type": "application/json"}
    assert grant(client, su_headers, "tasks", "read", basic_user["id"]).status_code == 201
    assert [s["name"] for s in client.get(URL, headers=headers).json()] == ["tasks.x"]


def test_superuser_may_change_settings(client, su_headers):
    headers = su_headers
    assert put(client, headers, "sensor.x", 1).status_code == 200


def test_the_group_parameter_keeps_one_group(client, operator_headers):
    for name in ("sensor.x", "tasks.x", "results.x"):
        put(client, operator_headers, name, 1)
    assert [s["name"] for s in client.get(URL, headers=operator_headers).json()] == ["results.x", "sensor.x", "tasks.x"]
    assert [s["name"] for s in client.get(f"{URL}?group=sensor", headers=operator_headers).json()] == ["sensor.x"]
    assert client.get(f"{URL}?group=nogroup", headers=operator_headers).json() == []


def test_the_group_parameter_keeps_to_the_groups_the_caller_may_read(client, operator_headers, su_headers, basic_user):
    put(client, operator_headers, "sensor.x", 1)
    put(client, operator_headers, "tasks.x", 1)
    headers = {"Authorization": "Bearer user_token", "Content-Type": "application/json"}
    assert grant(client, su_headers, "tasks", "read", basic_user["id"]).status_code == 201
    assert client.get(f"{URL}?group=sensor", headers=headers).json() == []
    assert [s["name"] for s in client.get(f"{URL}?group=tasks", headers=headers).json()] == ["tasks.x"]


def test_post_creates_a_setting_and_a_second_post_is_a_409(client, operator_headers):
    response = client.post(URL, headers=operator_headers, json={"name": "sensor.x", "value": {}, "enabled": False})
    assert response.status_code == 201
    assert (response.json()["name"], response.json()["value"], response.json()["enabled"]) == ("sensor.x", {}, False)

    again = client.post(URL, headers=operator_headers, json={"name": "sensor.x", "value": {}, "enabled": True})
    assert again.status_code == 409
    assert client.get(f"{URL}/sensor.x", headers=operator_headers).json()["enabled"] is False


def test_post_in_no_group_is_a_404(client, operator_headers):
    assert client.post(URL, headers=operator_headers, json={"name": "nogroup.x", "value": {}}).status_code == 404


def test_dagster_creates_no_settings(client, token_claims, operator_headers):
    token_claims["dagster_token"] = claims_for("id-dagster", "dagster", "System")
    headers = {"Authorization": "Bearer dagster_token", "Content-Type": "application/json"}
    assert client.get(f"{URL}?group=sensor", headers=headers).status_code == 200
    assert client.post(URL, headers=headers, json={"name": "sensor.x", "value": {}, "enabled": True}).status_code == 409
    assert client.post(URL, headers=headers, json={"name": "results.x", "value": {}}).status_code == 409
