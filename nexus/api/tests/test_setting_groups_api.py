"""/global/settings/groups: the groups node settings are checked on; built-in ones are never renamed or deleted."""
import pytest

from tests.conftest import claims_for

URL = "/global/settings/groups"


@pytest.fixture
def operator_headers(token_claims):
    token_claims["service_token"] = claims_for("id-svc", "svc", "Operator")
    return {"Authorization": "Bearer service_token", "Content-Type": "application/json"}


def create(client, headers, name):
    return client.post(URL, headers=headers, json={"name": name})


def test_the_built_in_groups_are_listed(client, admin_headers):
    groups = client.get(URL, headers=admin_headers).json()
    assert [(g["name"], g["builtin"]) for g in groups] == [("results", True), ("sensor", True), ("tasks", True)]


def test_a_built_in_group_is_not_deleted_or_renamed(client, admin_headers):
    sensor = next(g for g in client.get(URL, headers=admin_headers).json() if g["name"] == "sensor")
    assert client.delete(f"{URL}/{sensor['id']}", headers=admin_headers).status_code == 409
    assert client.patch(f"{URL}/{sensor['id']}", headers=admin_headers, json={"name": "other"}).status_code == 409


def test_the_creator_of_a_custom_group_grants_operate_on_it(client, admin_headers, basic_user):
    response = create(client, admin_headers, "lab")
    assert (response.status_code, response.json()["builtin"]) == (201, False)
    path = f"{URL}/{response.json()['id']}"
    body = {"relation": "operate", "subject_type": "user", "subject_id": basic_user["id"]}
    assert client.post(f"{path}/grants", headers=admin_headers, json=body).status_code == 201


def test_a_group_name_is_unique_and_has_no_dot(client, admin_headers):
    assert create(client, admin_headers, "sensor").status_code == 409
    assert create(client, admin_headers, "a.b").status_code == 422


def test_a_custom_group_with_settings_is_not_deleted_and_a_rename_moves_them(client, admin_headers, operator_headers):
    group = create(client, admin_headers, "lab").json()
    client.put("/global/settings/lab.x", headers=operator_headers, json={"value": 1})
    assert client.delete(f"{URL}/{group['id']}", headers=admin_headers).status_code == 409

    assert client.patch(f"{URL}/{group['id']}", headers=admin_headers, json={"name": "site"}).json()["name"] == "site"
    assert client.get("/global/settings/site.x", headers=admin_headers).json()["value"] == 1

    client.delete("/global/settings/site.x", headers=operator_headers)
    assert client.delete(f"{URL}/{group['id']}", headers=admin_headers).status_code == 204


def test_the_operator_renames_a_custom_group_but_cannot_delete_it(client, admin_headers, operator_headers):
    group = create(client, admin_headers, "lab").json()
    assert client.patch(f"{URL}/{group['id']}", headers=operator_headers, json={"name": "x"}).status_code == 200
    assert client.delete(f"{URL}/{group['id']}", headers=operator_headers).status_code == 409
