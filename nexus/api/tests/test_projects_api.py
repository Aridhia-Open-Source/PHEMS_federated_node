"""/projects API: CRUD, enabled and backfill semantics, resource gating (datasets, secrets), delete cascade."""
import inspect

import pytest
from fastapi.routing import APIRoute, RouteContext, iter_route_contexts

from app.database.base_model import db
from app.models.node_role import NodeRole
from app.models.project import Project
from app.models.project_dataset import ProjectDataset
from app.models.project_results_repository import ProjectResultsRepository
from app.models.project_secret import ProjectSecret
from app.models.project_trigger_repository import ProjectTriggerRepository


def create(client, admin_headers, **body):
    return client.post("/projects", json=body, headers=admin_headers)


def patch(client, admin_headers, pid, **body):
    return client.patch(f"/projects/{pid}", json=body, headers=admin_headers)


def refresh(obj):
    db.session.expire_all()
    return obj


# ---------------------------------------------------------------- create / get

def test_create_and_get_shape_defaults(client, admin_headers):
    created = create(client, admin_headers, name="Alpha", description="first")
    assert created.status_code == 201, created.json()
    assert set(created.json()) == {"id"}
    got = client.get(f"/projects/{created.json()['id']}", headers=admin_headers).json()
    assert set(got) == {"id", "name", "description", "enabled", "revoked", "default_dataset_id",
                        "created_at", "updated_at", "created_by", "owned_by"}
    assert (got["name"], got["description"], got["enabled"], got["revoked"], got["default_dataset_id"]) == \
        ("Alpha", "first", False, False, None)
    plain = create(client, admin_headers, name="Plain", enabled=True)
    plain_json = client.get(f"/projects/{plain.json()['id']}", headers=admin_headers).json()
    assert plain_json["description"] is None and plain_json["enabled"] is True


def test_create_duplicate_name_is_409(client, admin_headers, project):
    response = create(client, admin_headers, name=project.name)
    assert response.status_code == 409 and "error" in response.json()


@pytest.mark.parametrize("body", [
    {}, {"name": None}, {"name": ""}, {"name": "   "},  # missing, null, blank
    {"name": 123}, {"name": "x" * 300},  # non-string, overlong: 422 and never 500
    {"name": "Bad", "enabled": "yes"},
])
def test_create_invalid_is_422(client, admin_headers, body):
    assert create(client, admin_headers, **body).status_code == 422


def test_unknown_project_and_non_integer_id_are_404(client, admin_headers, global_secret):
    for pid in (9999, "abc"):
        for method, body in (("get", None), ("delete", None), ("patch", {"enabled": True})):
            response = client.request(method.upper(), f"/projects/{pid}", json=body, headers=admin_headers)
            assert response.status_code == 404 and "error" in response.json()
    assert client.put("/projects/9999/secrets/test-creds", json={}, headers=admin_headers).status_code == 404
    assert client.get("/projects/9999/secrets", headers=admin_headers).status_code == 404


# ---------------------------------------------------------------- patch

def test_patch_empty_is_400_and_changes_nothing(client, admin_headers, project):
    response = client.patch(f"/projects/{project.id}", json={}, headers=admin_headers)
    assert response.status_code == 400 and "error" in response.json()
    assert refresh(project).enabled is True


@pytest.mark.parametrize("body", [
    {"bogus": True}, {"name": "renamed"}, {"enabled": False, "name": "x"},  # unknown fields refused
    {"enabled": "true"}, {"enabled": 1}, {"enabled": None}, {"enabled": True, "backfill": 1},
])
def test_patch_invalid_is_422_and_changes_nothing(client, admin_headers, project, body):
    response = client.patch(f"/projects/{project.id}", json=body, headers=admin_headers)
    assert response.status_code == 422 and "error" in response.json()
    assert refresh(project).enabled is True


@pytest.mark.parametrize("body", [{"revoked": "true"}, {"revoked": 1}, {"revoked": None}])
def test_patch_revoked_must_be_a_boolean(client, admin_headers, project, body):
    response = client.patch(f"/projects/{project.id}", json=body, headers=admin_headers)
    assert response.status_code == 422 and "revoked" in response.json()["error"]
    assert refresh(project).revoked is False


def test_patch_revoked_is_admin_only_shows_in_the_dto_and_leaves_enabled_alone(
        client, admin_headers, post_json_user_header, project):
    url = f"/projects/{project.id}"
    refused = client.patch(url, json={"revoked": True}, headers=post_json_user_header)
    assert refused.status_code == 409
    assert refresh(project).revoked is False

    revoked = patch(client, admin_headers, project.id, revoked=True)
    assert revoked.status_code == 200, revoked.json()
    assert (revoked.json()["revoked"], revoked.json()["enabled"]) == (True, True)
    assert client.get(url, headers=admin_headers).json()["revoked"] is True
    listed = client.get("/projects", headers=admin_headers).json()["items"]
    assert [p["revoked"] for p in listed] == [True]

    # a re-grant is one call, clears the flag only, and a disabled project stays disabled
    assert patch(client, admin_headers, project.id, enabled=False).json()["revoked"] is True
    restored = patch(client, admin_headers, project.id, revoked=False)
    assert (restored.json()["revoked"], restored.json()["enabled"]) == (False, False)
    assert refresh(project).revoked is False


# Deny by default: every route needs a node role, except these (app.OPEN_ROUTERS); Cedar checks the record, and an
# unchecked route has a role gate of its own (test_unchecked_routes.py). FastAPI's docs and
# openapi routes are plain Starlette routes, not APIRoutes, so the walk skips them. An included router is one
# entry in app.routes; iter_route_contexts gives each of its routes with the include-time dependencies added.
OPEN_ROUTES = {
    ("GET", "/"), ("GET", "/ready_check"), ("GET", "/health_check"), ("POST", "/login"), ("POST", "/refresh_token"),
    ("PUT", "/global/users/reset-password"),
}


def needs_a_node_role(route: RouteContext) -> bool:
    return any(
        getattr(dep.dependency, "__name__", "") == "_require_role"
        and set(inspect.getclosurevars(dep.dependency).nonlocals["roles"]) == set(NodeRole)
        for dep in route.dependencies
    )


def test_every_route_outside_the_open_list_needs_a_node_role(client, post_json_user_header):
    routes = {(method, route.path): route for route in iter_route_contexts(client.app.routes)
              if isinstance(route.original_route, APIRoute) for method in route.methods}
    assert OPEN_ROUTES <= set(routes)
    assert [key for key, route in routes.items() if needs_a_node_role(route) == (key in OPEN_ROUTES)] == []

    # the temp-password flow stays reachable without admin
    response = client.put("/global/users/reset-password", json={}, headers=post_json_user_header)
    assert response.status_code not in (401, 403, 404)


def test_enable_and_disable_ignore_tasks_in_flight(client, admin_headers, project, make_task):
    make_task()  # pending
    off = patch(client, admin_headers, project.id, enabled=False)
    assert off.status_code == 200 and off.json()["enabled"] is False
    on = patch(client, admin_headers, project.id, enabled=True)
    assert on.status_code == 200 and on.json()["enabled"] is True


@pytest.mark.parametrize("body", [
    {"backfill": True},  # without enabled
    {"backfill": False},
    {"enabled": False, "backfill": True},
    {"enabled": False, "backfill": False},
])
def test_backfill_without_enabling_is_400(client, admin_headers, project, body):
    patch(client, admin_headers, project.id, enabled=False)
    response = client.patch(f"/projects/{project.id}", json=body, headers=admin_headers)
    assert response.status_code == 400 and "backfill" in response.json()["error"]
    assert refresh(project).enabled is False


@pytest.mark.parametrize("backfill", [True, False])
def test_backfill_on_an_enabled_project_is_400(client, admin_headers, project, backfill):
    response = patch(client, admin_headers, project.id, enabled=True, backfill=backfill)
    assert response.status_code == 400 and "backfill" in response.json()["error"]
    assert refresh(project).enabled is True


def test_enable_with_backfill_is_200_and_stores_no_backfill_field(client, admin_headers, project):
    patch(client, admin_headers, project.id, enabled=False)
    response = patch(client, admin_headers, project.id, enabled=True, backfill=True)
    assert response.status_code == 200 and response.json()["enabled"] is True and "backfill" not in response.json()
    assert "backfill" not in client.get(f"/projects/{project.id}", headers=admin_headers).json()


def test_disable_keeps_resources_and_the_repository_stays_pollable(
        client, admin_headers, enabled_project, assigned_trigger_repo, assigned_secret, assigned_dataset,
        global_trigger_repo):
    pid = enabled_project.id
    assert patch(client, admin_headers, pid, enabled=False).status_code == 200
    triggers = client.get(f"/projects/{pid}/repositories/triggers", headers=admin_headers).json()
    assert triggers[0]["trigger_repository"]["id"] == global_trigger_repo.id
    assert len(client.get(f"/projects/{pid}/secrets", headers=admin_headers).json()) == 1
    assert len(client.get(f"/projects/{pid}/datasets", headers=admin_headers).json()) == 1
    # polling ignores project resources: the repository is still polled
    polled = client.get("/global/repositories/triggers?pollable=true", headers=admin_headers).json()
    assert [r["id"] for r in polled] == [global_trigger_repo.id]


# ---------------------------------------------------------------- secret resources

def test_secret_resource_get_list_and_errors(client, admin_headers, project, other_project, global_secret):
    url = f"/projects/{project.id}/secrets/test-creds"
    resource = client.put(url, json={}, headers=admin_headers)
    assert resource.status_code == 201, resource.json()
    assert resource.json()["active"] is True and resource.json()["secret"]["label"] == "test-creds"
    assert client.get(url, headers=admin_headers).status_code == 200
    assert len(client.get(f"/projects/{project.id}/secrets", headers=admin_headers).json()) == 1
    assert client.put(f"/projects/{project.id}/secrets/nope", json={}, headers=admin_headers).status_code == 404
    assert client.put(url, json={"enabled": False}, headers=admin_headers).status_code == 200
    assert client.get(f"/projects/{other_project.id}/secrets/test-creds", headers=admin_headers).status_code == 404


def test_resource_changes_ignore_tasks_in_flight(client, admin_headers, project, assigned_secret, make_task):
    url = f"/projects/{project.id}/secrets/test-creds"
    make_task()  # in flight
    assert client.patch(url, json={"enabled": False}, headers=admin_headers).status_code == 200
    assert client.put(url, json={"enabled": True}, headers=admin_headers).status_code == 200
    assert client.delete(url, headers=admin_headers).status_code == 204
    assert client.get(url, headers=admin_headers).status_code == 404
    assert client.get(f"/projects/{project.id}/secrets", headers=admin_headers).json() == []


def test_assigning_a_trigger_repository_to_an_enabled_project_is_201(client, admin_headers, project, global_trigger_repo):
    response = client.put(f"/projects/{project.id}/repositories/triggers/{global_trigger_repo.id}",
                          json={"watch_dir": "triggers", "base_branch": "main"}, headers=admin_headers)
    assert response.status_code == 201


# ---------------------------------------------------------------- dataset resources and default dataset

def test_dataset_resource_get_list_and_errors(client, admin_headers, project, other_project, global_dataset):
    url = f"/projects/{project.id}/datasets/{global_dataset.id}"
    resource = client.put(url, json={}, headers=admin_headers)
    assert resource.status_code == 201, resource.json()
    assert resource.json()["active"] is True and resource.json()["dataset"]["id"] == global_dataset.id
    assert client.get(url, headers=admin_headers).status_code == 200
    assert len(client.get(f"/projects/{project.id}/datasets", headers=admin_headers).json()) == 1
    assert client.put(f"/projects/{project.id}/datasets/999", json={}, headers=admin_headers).status_code == 404
    assert client.put(url + "x", json={}, headers=admin_headers).status_code == 404
    assert client.put(f"/projects/{other_project.id}/datasets/{global_dataset.id}", json={"bogus": 1},
                      headers=admin_headers).status_code == 422
    assert client.get(f"/projects/{other_project.id}/datasets/{global_dataset.id}",
                      headers=admin_headers).status_code == 404


def test_dataset_resource_disable_unassign_and_default_dataset(
        client, admin_headers, project, assigned_dataset, global_dataset):
    url = f"/projects/{project.id}/datasets/{global_dataset.id}"
    assert client.get(f"/projects/{project.id}", headers=admin_headers).json()["default_dataset_id"] == global_dataset.id
    disabled = client.patch(url, json={"enabled": False}, headers=admin_headers)
    assert disabled.status_code == 200 and disabled.json()["active"] is False
    assert client.delete(url, headers=admin_headers).status_code == 204
    # unassigning the default dataset clears the project default
    assert client.get(f"/projects/{project.id}", headers=admin_headers).json()["default_dataset_id"] is None


# ---------------------------------------------------------------- delete

def test_delete_is_soft_hides_the_project_and_frees_name(client, admin_headers, project, other_project):
    deleted = client.delete(f"/projects/{project.id}", headers=admin_headers)
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.get(f"/projects/{project.id}", headers=admin_headers).status_code == 404
    assert client.delete(f"/projects/{project.id}", headers=admin_headers).status_code == 404
    assert client.patch(f"/projects/{project.id}", json={"enabled": True}, headers=admin_headers).status_code == 404
    assert client.get(f"/projects/{other_project.id}", headers=admin_headers).status_code == 200
    assert client.get("/projects", headers=admin_headers).json()["total"] == 1
    assert create(client, admin_headers, name=project.name).status_code == 201
    assert db.session.query(Project).execution_options(include_deleted=True).count() == 3  # the row is kept


def test_delete_with_a_task_in_flight_works_and_its_tasks_are_gone_from_the_api(
        client, admin_headers, project, make_task):
    task = make_task()
    assert client.delete(f"/projects/{project.id}", headers=admin_headers).status_code == 204
    assert client.get(f"/projects/{project.id}/tasks/{task.id}", headers=admin_headers).status_code == 404
    assert client.get(f"/projects/{project.id}/tasks", headers=admin_headers).status_code == 404


def test_delete_cascades_project_resources_but_keeps_global_resources(
        client, admin_headers, k8s_client, project, other_project, assigned_secret, assigned_dataset,
        assigned_trigger_repo, assigned_results_repo, global_secret, global_dataset, global_trigger_repo):
    assert client.put(f"/projects/{other_project.id}/secrets/test-creds", json={}, headers=admin_headers).status_code == 201
    assert client.delete("/global/secrets/test-creds", headers=admin_headers).status_code == 409
    assert client.delete(f"/projects/{project.id}", headers=admin_headers).status_code == 204
    assert client.get(f"/projects/{project.id}/secrets", headers=admin_headers).status_code == 404
    resources = (ProjectSecret, ProjectDataset, ProjectTriggerRepository, ProjectResultsRepository)
    for model in resources:  # soft deleted and revoked, not removed
        (row,) = db.session.query(model).filter_by(project_id=project.id).execution_options(include_deleted=True).all()
        assert row.deleted_at is not None and row.revoked is True
    # global resources (incl. the project's default dataset) survive; other projects keep their resources
    assert client.get(f"/global/datasets/{global_dataset.id}", headers=admin_headers).status_code == 200
    assert client.get(f"/global/repositories/triggers/{global_trigger_repo.id}", headers=admin_headers).status_code == 200
    assert client.get(f"/projects/{other_project.id}/secrets/test-creds", headers=admin_headers).status_code == 200
    # the dataset and trigger repo are free again, the secret still used by the other project
    assert client.delete(f"/global/datasets/{global_dataset.id}", headers=admin_headers).status_code == 204


def test_delete_hides_the_projects_pr_triggers_but_keeps_global_prs(
        client, admin_headers, system_headers, project, pr_trigger, global_trigger_repo, spec_raw):
    yielded = client.post(pr_trigger + "/task", json={"spec_raw": spec_raw}, headers=system_headers)  # task from a PR
    assert yielded.status_code == 201, yielded.json()
    assert client.delete(f"/projects/{project.id}", headers=admin_headers).status_code == 204
    assert client.get(f"/projects/{project.id}/tasks/{yielded.json()['id']}", headers=admin_headers).status_code == 404
    assert client.get(pr_trigger, headers=admin_headers).status_code == 404
    glob = client.get(f"/global/repositories/triggers/{global_trigger_repo.id}/pull_requests", headers=admin_headers)
    assert glob.status_code == 200 and glob.json()["total"] == 1
