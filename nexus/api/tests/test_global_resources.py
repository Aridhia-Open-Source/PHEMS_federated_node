"""
Global resources (ADR 0006): /global/datasets, /global/secrets and the trigger/results
repositories. One table-driven test per resource kind and failure class, not per value.
"""
import pytest

from app.database.base_model import db
from app.models.dataset import Dataset
from app.models.results_repository import ResultsRepository
from app.models.trigger_repository import TriggerRepository
from tests.conftest import claims_for

DS = "/global/datasets"
SEC = "/global/secrets"
TRIG = "/global/repositories/triggers"
RES = "/global/repositories/results"
PROV = "/global/providers"
REPO_KINDS = [(TRIG, "global_trigger_repo"), (RES, "global_results_repo")]


def repo_body(git_provider, **fields):
    return {
        "provider_id": git_provider.id, "repo_path": "org/new", "secret_label": "test-creds", **fields
    }


def ds_body(**fields):
    return {"name": "NewDs", "host": "db", "port": 5432, "secret_label": "test-creds", **fields}


def secret_body(**fields):
    return {"label": "new-creds", "provider": "K8S", "values": {"TOKEN": "t"}, **fields}


def assert_error(response, status):
    assert response.status_code == status, response.json()
    assert isinstance(response.json().get("error"), str) and response.json()["error"]


def disable_secret(make_global_secret, label="off-creds"):
    secret = make_global_secret(label=label)
    secret.enabled = False
    db.session.commit()


# ---------------------------------------------------------------- repositories: create

@pytest.mark.parametrize("base,raw", [
    (TRIG, "Org/NEW.git"),  # case and .git are normalised away
    (RES, "  /org/new/  "),
])
def test_repo_path_normalised_on_create(client, admin_headers, global_secret, git_provider, base, raw):
    response = client.post(base, json=repo_body(git_provider, repo_path=raw), headers=admin_headers)
    assert response.status_code == 201, response.json()
    assert response.json()["repo_path"] == "org/new"
    assert response.json()["uri"] == "https://github.com/org/new"  # derived from the provider
    assert response.json()["provider"] == {
        "id": git_provider.id, "name": "github-github.com", "type": "github", "uri": "https://github.com",
        "api_uri": "https://api.github.com", "enabled": True, "revoked": False,
    }
    assert response.json()["enabled"] is True


@pytest.mark.parametrize("base,variant", [(TRIG, "ORG/NEW.git"), (RES, " org/new/ ")])
def test_repo_duplicate_is_409_after_normalisation(client, admin_headers, global_secret, git_provider, base, variant):
    assert client.post(base, json=repo_body(git_provider), headers=admin_headers).status_code == 201
    assert_error(client.post(base, json=repo_body(git_provider, repo_path=variant), headers=admin_headers), 409)


@pytest.mark.parametrize("base", [TRIG, RES])
def test_same_repo_path_on_another_provider_is_a_different_repo(
        client, admin_headers, global_secret, git_provider, make_provider, base):
    gitea = make_provider("git.example.com", type="gitea")
    assert client.post(base, json=repo_body(git_provider), headers=admin_headers).status_code == 201
    other = client.post(base, json=repo_body(gitea), headers=admin_headers)
    assert other.status_code == 201
    assert other.json()["uri"] == "https://git.example.com/org/new"


@pytest.mark.parametrize("base,body", [
    (TRIG, {"repo_path": "org"}),  # no repo name
    (RES, {"repo_path": "a/b/c"}),
    (RES, {"repo_path": "https://github.com/org/new"}),  # a uri, not a path
    (RES, {"repo_path": "   "}),
])
def test_repo_create_invalid_path_is_422(client, admin_headers, global_secret, git_provider, base, body):
    assert_error(client.post(base, json=repo_body(git_provider, **body), headers=admin_headers), 422)


@pytest.mark.parametrize("base,body", [
    (RES, {"provider_id": 999999}),  # no such provider
    (TRIG, {"secret_label": "nope"}),
])
def test_repo_create_invalid(client, admin_headers, global_secret, git_provider, base, body):
    assert_error(client.post(base, json=repo_body(git_provider, **body), headers=admin_headers), 400)


@pytest.mark.parametrize("base", [TRIG, RES])
@pytest.mark.parametrize("body", [
    {"secret_label": 5}, {"enabled": "yes"}, {"provider": "github"}, {"bogus": "x"},  # the request model refuses them
    {"repo_path": 123},
    {"repo_path": "org/" + "a" * 5000},  # absurdly long, still a clean error
    {"provider_id": "1"},
    {"secret_label": ""},
    {"uri": "github.com/org/new"},  # the old fields are refused, not ignored
    {"api_uri": "https://api.github.com"},
    {"username": "u"},
])
def test_repo_create_malformed_is_422(client, admin_headers, global_secret, git_provider, base, body):
    assert_error(client.post(base, json=repo_body(git_provider, **body), headers=admin_headers), 422)


@pytest.mark.parametrize("field", ["project_id", "watch_dir", "base_branch"])
def test_trigger_repo_create_names_the_project_fields_it_does_not_take(client, admin_headers, global_secret, git_provider, field):
    response = client.post(TRIG, json=repo_body(git_provider, **{field: "x"}), headers=admin_headers)
    assert_error(response, 422)
    assert "are global" in response.json()["error"]


@pytest.mark.parametrize("base", [TRIG, RES])
def test_repo_create_missing_field_is_422(client, admin_headers, global_secret, git_provider, base):
    for missing in ("provider_id", "repo_path", "secret_label"):
        body = repo_body(git_provider)
        del body[missing]
        response = client.post(base, json=body, headers=admin_headers)
        assert_error(response, 422)
        assert missing in response.json()["error"]


# ---------------------------------------------------------------- repositories: patch

@pytest.mark.parametrize("body", [{}, {"provider_id": 999999}, {"secret_label": "nope"}])  # nothing to update, not found
def test_repo_patch_invalid(client, admin_headers, global_trigger_repo, body):
    assert_error(client.patch(f"{TRIG}/{global_trigger_repo.id}", json=body, headers=admin_headers), 400)


@pytest.mark.parametrize("body", [
    {"bogus": 1}, {"repo_path": "org/other"}, {"uri": "github.com/org/other"},  # unknown and immutable fields
    {"provider": "github"}, {"api_uri": "https://api.github.com"},
    {"provider_id": "x"}, {"provider_id": None}, {"enabled": "false"}, {"secret_label": ""},
])
def test_repo_patch_malformed_is_422(client, admin_headers, global_trigger_repo, body):
    assert_error(client.patch(f"{TRIG}/{global_trigger_repo.id}", json=body, headers=admin_headers), 422)


@pytest.mark.parametrize("base,make", REPO_KINDS)
def test_repo_patch_provider_id(client, admin_headers, request, make_provider, base, make):
    repo = request.getfixturevalue(make)
    gitea = make_provider("git.example.com", type="gitea")
    moved = client.patch(f"{base}/{repo.id}", json={"provider_id": gitea.id}, headers=admin_headers)
    assert moved.status_code == 200, moved.json()
    assert moved.json()["provider"]["id"] == gitea.id and moved.json()["uri"] == f"https://git.example.com/{moved.json()['repo_path']}"


@pytest.mark.parametrize("base,make", REPO_KINDS)
def test_repo_patch_provider_id_onto_a_taken_repo_path_is_409(
        client, admin_headers, request, make_provider, base, make):
    repo = request.getfixturevalue(make)
    gitea = make_provider("git.example.com", type="gitea")
    assert client.post(
        base, json={"provider_id": gitea.id, "repo_path": repo.repo_path, "secret_label": "test-creds"}, headers=admin_headers
    ).status_code == 201
    assert_error(client.patch(f"{base}/{repo.id}", json={"provider_id": gitea.id}, headers=admin_headers), 409)


@pytest.mark.parametrize("base,make", REPO_KINDS)
def test_repo_patch_enabled_secret_and_disabled_own_secret(
        client, admin_headers, request, make_global_secret, base, make):
    repo = request.getfixturevalue(make)
    url = f"{base}/{repo.id}"
    assert client.patch(url, json={"enabled": False}, headers=admin_headers).json()["enabled"] is False
    make_global_secret(label="other-creds")
    moved = client.patch(url, json={"enabled": True, "secret_label": "other-creds"}, headers=admin_headers)
    assert moved.status_code == 200 and moved.json()["secret"]["label"] == "other-creds"
    # keeping the repo's own secret is fine even once that secret is disabled
    repo.secret.enabled = False
    db.session.commit()
    assert client.patch(url, json={"secret_label": "other-creds"}, headers=admin_headers).status_code == 200


@pytest.mark.parametrize("url,body", [
    (TRIG, lambda provider: repo_body(provider, secret_label="off-creds")),
    (DS, lambda provider: ds_body(secret_label="off-creds")),
])
def test_create_referencing_disabled_secret_is_400(client, admin_headers, make_global_secret, git_provider, url, body):
    disable_secret(make_global_secret)
    assert_error(client.post(url, json=body(git_provider), headers=admin_headers), 400)


# ---------------------------------------------------------------- datasets

def test_dataset_create_lowercases_and_unquotes_name(client, admin_headers, global_secret):
    response = client.post(DS, json=ds_body(name="My%20DS"), headers=admin_headers)
    assert response.status_code == 201, response.json()
    assert response.json()["name"] == "my ds"
    assert response.json()["enabled"] is True
    assert response.json()["secret"]["label"] == "test-creds"


def test_dataset_duplicate_name_is_409_case_insensitive(client, admin_headers, global_secret):
    assert client.post(DS, json=ds_body(), headers=admin_headers).status_code == 201
    assert_error(client.post(DS, json=ds_body(name="NEWDS"), headers=admin_headers), 409)


def test_dataset_create_with_an_unknown_secret_label_is_400(client, admin_headers, global_secret):
    assert_error(client.post(DS, json=ds_body(secret_label="nope"), headers=admin_headers), 400)


@pytest.mark.parametrize("body", [
    {"name": ""}, {"name": 5}, {"name": "a" * 300},  # empty, wrong type, too long
    {"host": 5}, {"port": "5432"}, {"port": True}, {"port": 70000},
    {"type": "nosql"}, {"enabled": "true"},
    {"secret_label": ""},
    {"username": "u"}, {"project_id": 1},  # credentials and project are refused
])
def test_dataset_create_malformed_is_422(client, admin_headers, global_secret, body):
    assert_error(client.post(DS, json=ds_body(**body), headers=admin_headers), 422)


def test_dataset_create_missing_required_field_is_422(client, admin_headers, global_secret):
    for missing in ("name", "host", "port", "secret_label"):  # secret_label is required: no inline credentials
        body = ds_body()
        del body[missing]
        assert_error(client.post(DS, json=body, headers=admin_headers), 422)
    assert_error(client.post(DS, json={}, headers=admin_headers), 422)


def test_dataset_get_list_and_404(client, admin_headers, global_dataset):
    listing = client.get(DS, headers=admin_headers)
    assert listing.status_code == 200 and listing.json()["total"] == 1
    assert listing.json()["items"][0]["id"] == global_dataset.id
    assert client.get(f"{DS}/{global_dataset.id}", headers=admin_headers).json()["name"] == "globalds"
    assert_error(client.get(f"{DS}/999", headers=admin_headers), 404)


def test_assigned_dataset_can_be_edited_disabled_and_force_deleted(client, admin_headers, assigned_dataset, project):
    url = f"{DS}/{assigned_dataset['dataset']['id']}"
    # an edit of the identity fields applies at once: the tasks created before are pinned to the old ones
    patched = client.patch(url, json={"host": "new"}, headers=admin_headers)
    assert patched.status_code == 200 and patched.json()["host"] == "new"
    assert client.patch(url, json={"enabled": False}, headers=admin_headers).status_code == 200
    assert client.delete(url, headers=admin_headers).status_code == 409  # assigned: needs force
    assert client.delete(url + "?force=true", headers=admin_headers).status_code == 204
    assert_error(client.get(url, headers=admin_headers), 404)
    assert client.get(f"/projects/{project.id}/datasets", headers=admin_headers).json() == []
    assert client.get(f"/projects/{project.id}", headers=admin_headers).json()["default_dataset_id"] is None


def test_a_force_delete_with_one_project_the_caller_cannot_write_deletes_nothing(
    client, admin_headers, token_claims, assigned_dataset, project,
):
    """A manager of the dataset with no write on the project it is assigned to: the cascade is refused whole."""
    token_claims["other_token"] = claims_for("id-other", "other", "Administrator")
    dataset_id = assigned_dataset["dataset"]["id"]
    body = {"relation": "manage", "subject_type": "user", "subject_id": "id-other"}
    assert client.post(f"{DS}/{dataset_id}/grants", json=body, headers=admin_headers).status_code == 201

    refused = client.delete(f"{DS}/{dataset_id}?force=true", headers={"Authorization": "Bearer other_token"})

    assert refused.status_code == 409, refused.json()
    assert f"<Project {project.name}>" in refused.json()["error"]
    assert client.get(f"{DS}/{dataset_id}", headers=admin_headers).status_code == 200
    assert len(client.get(f"/projects/{project.id}/datasets", headers=admin_headers).json()) == 1


def test_a_deleted_dataset_name_can_be_created_again(client, admin_headers, global_secret):
    created = client.post(DS, json=ds_body(), headers=admin_headers)
    assert created.status_code == 201
    assert client.delete(f"{DS}/{created.json()['id']}", headers=admin_headers).status_code == 204
    assert client.get(DS, headers=admin_headers).json()["items"] == []
    again = client.post(DS, json=ds_body(), headers=admin_headers)
    assert again.status_code == 201 and again.json()["id"] != created.json()["id"]


@pytest.mark.parametrize("body", [{}, {"secret_label": "nope"}])  # nothing to update, not found
def test_dataset_patch_invalid(client, admin_headers, global_dataset, body):
    assert_error(client.patch(f"{DS}/{global_dataset.id}", json=body, headers=admin_headers), 400)


@pytest.mark.parametrize("body", [
    {"bogus": 1}, {"project_id": 1}, {"username": "u"}, {"port": None}, {"type": "nosql"}, {"enabled": "no"},
])
def test_dataset_patch_malformed_is_422(client, admin_headers, global_dataset, body):
    assert_error(client.patch(f"{DS}/{global_dataset.id}", json=body, headers=admin_headers), 422)


def test_dataset_patch_name_secret_and_disabled_secret(
        client, admin_headers, global_dataset, make_global_dataset, make_global_secret):
    make_global_dataset(name="Second")
    url = f"{DS}/{global_dataset.id}"
    assert_error(client.patch(url, json={"name": "SECOND"}, headers=admin_headers), 409)
    make_global_secret(label="other-creds")
    ok = client.patch(url, json={"name": "Renamed", "enabled": False, "secret_label": "other-creds"},
                      headers=admin_headers)
    assert ok.status_code == 200, ok.json()
    assert ok.json()["name"] == "renamed" and ok.json()["enabled"] is False
    assert ok.json()["secret"]["label"] == "other-creds"
    disable_secret(make_global_secret)
    assert_error(client.patch(url, json={"secret_label": "off-creds"}, headers=admin_headers), 400)
    # keeping its own secret is allowed even once that secret is disabled
    global_dataset.secret.enabled = False
    db.session.commit()
    kept = client.patch(url, json={"secret_label": global_dataset.secret.label, "host": "newhost"}, headers=admin_headers)
    assert kept.status_code == 200 and kept.json()["host"] == "newhost"


# ---------------------------------------------------------------- secrets

def test_secret_create_hides_values_and_duplicate_is_409(client, admin_headers, k8s_client):
    response = client.post(SEC, json=secret_body(description="déscription"), headers=admin_headers)
    assert response.status_code == 201, response.json()
    assert response.json()["label"] == "new-creds" and response.json()["key"] == "fn-secret-new-creds"
    assert "values" not in response.json() and "TOKEN" not in str(response.json())
    assert k8s_client["create_namespaced_secret_mock"].called
    assert_error(client.post(SEC, json=secret_body(), headers=admin_headers), 409)


@pytest.mark.parametrize("label", ["a.b-1", "0lead", "x" * 200])
def test_secret_label_valid_forms(client, admin_headers, k8s_client, label):
    response = client.post(SEC, json=secret_body(label=label), headers=admin_headers)
    assert response.status_code == 201, response.json()
    assert client.get(f"{SEC}/{label}", headers=admin_headers).status_code == 200


@pytest.mark.parametrize("body", [
    {"label": "Upper"}, {"label": "sl/ash"}, {"label": "éclair"}, {"label": "a" * 250},  # not slug safe / too long
])
def test_secret_create_invalid(client, admin_headers, k8s_client, body):
    assert_error(client.post(SEC, json=secret_body(**body), headers=admin_headers), 422)
    assert not k8s_client["create_namespaced_secret_mock"].called


@pytest.mark.parametrize("body", [
    {"label": ""}, {"label": 5},
    {"provider": "k8s"}, {"provider": "NOPE"},
    {"values": {}}, {"values": "x"}, {"values": {"TOKEN": ""}}, {"values": {"TOKEN": 5}},
    {"enabled": "yes"}, {"bogus": 1},
])
def test_secret_create_malformed_is_422(client, admin_headers, k8s_client, body):
    assert_error(client.post(SEC, json=secret_body(**body), headers=admin_headers), 422)
    assert not k8s_client["create_namespaced_secret_mock"].called


def test_secret_create_with_a_key_kubernetes_refuses_is_422(client, admin_headers, k8s_client):
    assert_error(client.post(SEC, json=secret_body(values={"bad key": "v"}), headers=admin_headers), 422)
    assert not k8s_client["create_namespaced_secret_mock"].called


def test_secret_create_missing_field_is_422(client, admin_headers, k8s_client):
    for missing in ("label", "provider", "values"):
        body = secret_body()
        del body[missing]
        assert_error(client.post(SEC, json=body, headers=admin_headers), 422)


def test_secret_list_get_and_404(client, admin_headers, k8s_client, global_secret):
    assert [s["label"] for s in client.get(SEC, headers=admin_headers).json()] == ["test-creds"]
    assert client.get(f"{SEC}/test-creds", headers=admin_headers).status_code == 200
    for method in ("get", "patch", "delete"):
        assert_error(getattr(client, method)(f"{SEC}/nope", json={"enabled": False}, headers=admin_headers), 404)


def test_secret_rotate_and_disable(client, admin_headers, k8s_client, global_secret):
    rotated = client.patch(f"{SEC}/test-creds", json={"values": {"TOKEN": "t2"}}, headers=admin_headers)
    assert rotated.status_code == 200
    assert k8s_client["create_namespaced_secret_mock"].called
    both = client.patch(f"{SEC}/test-creds", json={"enabled": False, "values": {"TOKEN": "n"}}, headers=admin_headers)
    assert both.status_code == 200 and both.json()["enabled"] is False
    assert client.patch(f"{SEC}/test-creds", json={"enabled": True}, headers=admin_headers).json()["enabled"] is True


def deleted_enabled(model, ident) -> bool:
    """`enabled` of a soft deleted row, which the API no longer shows."""
    db.session.expire_all()
    return model.query.execution_options(include_deleted=True).filter_by(id=ident).one().enabled


def test_disabling_a_secret_disables_what_uses_it_and_enabling_it_does_not_enable_it_again(
        client, admin_headers, k8s_client, global_secret, global_dataset, global_trigger_repo, global_results_repo,
        make_global_secret, make_global_dataset, make_trigger_repo, make_results_repo):
    other = make_global_secret(label="other-creds")
    elsewhere = {
        DS: make_global_dataset(name="Elsewhere", secret=other),
        TRIG: make_trigger_repo(uri="github.com/org/elsewhere", secret=other),
        RES: make_results_repo(uri="github.com/org/elsewhere-results", secret=other),
    }
    own = {DS: global_dataset, TRIG: global_trigger_repo, RES: global_results_repo}
    # one deleted resource of each kind on the secret, which the API no longer shows
    deleted = {
        DS: make_global_dataset(name="Gone", secret=global_secret),
        TRIG: make_trigger_repo(uri="github.com/org/gone", secret=global_secret),
        RES: make_results_repo(uri="github.com/org/gone-results", secret=global_secret),
    }
    deleted_ids = {base: resource.id for base, resource in deleted.items()}
    for base, ident in deleted_ids.items():
        assert client.delete(f"{base}/{ident}", headers=admin_headers).status_code == 204
    enabled = lambda base, resource: client.get(f"{base}/{resource.id}", headers=admin_headers).json()["enabled"]  # noqa: E731

    off = client.patch(f"{SEC}/test-creds", json={"enabled": False}, headers=admin_headers)
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert [enabled(base, resource) for base, resource in own.items()] == [False, False, False]
    assert [enabled(base, resource) for base, resource in elsewhere.items()] == [True, True, True]
    assert [deleted_enabled(model, deleted_ids[base]) for base, model in
            ((DS, Dataset), (TRIG, TriggerRepository), (RES, ResultsRepository))] == [True, True, True]

    # on again changes only the secret: each resource is enabled by hand
    on = client.patch(f"{SEC}/test-creds", json={"enabled": True}, headers=admin_headers)
    assert on.json()["enabled"] is True
    assert [enabled(base, resource) for base, resource in own.items()] == [False, False, False]
    assert client.patch(f"{DS}/{global_dataset.id}", json={"enabled": True}, headers=admin_headers).status_code == 200

    # off while it is off already changes nothing else. The API will not enable a resource on a disabled
    # secret, so the dataset is switched on in the database to see that a repeated off leaves it alone.
    assert client.patch(f"{SEC}/test-creds", json={"enabled": False}, headers=admin_headers).status_code == 200
    global_dataset.enabled = True
    db.session.commit()
    assert client.patch(f"{SEC}/test-creds", json={"enabled": False}, headers=admin_headers).status_code == 200
    assert enabled(DS, global_dataset) is True


WRITE_FAMILIES = {
    # base URL, the fixture that makes one, the id its routes use
    "secrets": (SEC, "global_secret", lambda secret: secret.label),
    "datasets": (DS, "global_dataset", lambda dataset: dataset.id),
    "trigger repositories": (TRIG, "global_trigger_repo", lambda repo: repo.id),
    "results repositories": (RES, "global_results_repo", lambda repo: repo.id),
    "providers": (PROV, "git_provider", lambda provider: provider.id),
}


@pytest.mark.parametrize("method", ["post", "patch", "delete"])
@pytest.mark.parametrize("family", WRITE_FAMILIES)
def test_a_user_without_grants_is_refused_on_the_write_routes_of_the_global_resources(
        client, admin_headers, post_json_user_header, request, family, method):
    base, fixture, ident = WRITE_FAMILIES[family]
    resource = request.getfixturevalue(fixture)
    url = base if method == "post" else f"{base}/{ident(resource)}"

    refused = getattr(client, method)(url, json={"enabled": False}, headers=post_json_user_header)

    # A user passes the router and Cedar refuses: no grant on the record, and only admins create global ones
    assert refused.status_code == 409, refused.json()
    # nothing changed or went
    kept = client.get(f"{base}/{ident(resource)}", headers=admin_headers)
    assert kept.status_code == 200 and kept.json()["enabled"] is True


def test_secret_patch_with_nothing_to_update_is_400(client, admin_headers, k8s_client, global_secret):
    assert_error(client.patch(f"{SEC}/test-creds", json={}, headers=admin_headers), 400)


@pytest.mark.parametrize("body", [
    {"bogus": 1}, {"label": "renamed", "values": {"TOKEN": "t"}},  # label is immutable, not ignored
    {"enabled": "no"}, {"enabled": None}, {"values": None}, {"values": {}},
])
def test_secret_patch_malformed_is_422(client, admin_headers, k8s_client, global_secret, body):
    assert_error(client.patch(f"{SEC}/test-creds", json=body, headers=admin_headers), 422)


def test_secret_patch_with_a_key_kubernetes_refuses_is_422(client, admin_headers, k8s_client, global_secret):
    assert_error(client.patch(f"{SEC}/test-creds", json={"values": {"bad key": "v"}}, headers=admin_headers), 422)


# ---------------------------------------------------------------- users

USERS = "/global/users"


@pytest.mark.parametrize("body", [
    {}, {"email": ""}, {"email": None}, {"email": "a@b.c", "role": 5}, {"email": "a@b.c", "bogus": 1},
])
def test_user_create_malformed_is_422(client, admin_headers, body):
    assert_error(client.post(USERS, json=body, headers=admin_headers), 422)


def test_user_create_defaults_the_username_to_the_email(client, admin_headers, mocker):
    kc = mocker.patch("app.routers.globals.users_api.get_keycloak").return_value
    kc.get_user_by_email.return_value = None
    kc.create_user.return_value = {"username": "a@b.c", "password": "temp"}

    response = client.post(USERS, json={"email": "a@b.c", "role": "Users"}, headers=admin_headers)

    assert response.status_code == 201, response.json()
    assert response.json()["tempPassword"] == "temp"
    kc.create_user.assert_called_once_with(set_temp_pass=True, username="a@b.c", email="a@b.c", role="Users")


@pytest.mark.parametrize("body", [
    {}, {"email": "a@b.c"}, {"email": "a@b.c", "tempPassword": "t"}, {"email": "a@b.c", "tempPassword": "t", "newPassword": 5},
    {"email": "a@b.c", "tempPassword": "", "newPassword": "n"},
])
def test_reset_password_malformed_is_422(client, body):
    assert_error(client.put(f"{USERS}/reset-password", json=body), 422)


@pytest.mark.parametrize("make", ["global_dataset", "global_trigger_repo", "global_results_repo"])
def test_secret_in_use_cannot_be_deleted(client, admin_headers, k8s_client, request, make):
    request.getfixturevalue(make)
    assert_error(client.delete(f"{SEC}/test-creds", headers=admin_headers), 409)
    assert not k8s_client["delete_namespaced_secret_mock"].called


def test_secret_delete_once_unused_and_repointing_frees_it(
        client, admin_headers, k8s_client, global_trigger_repo, make_global_secret):
    make_global_secret(label="other-creds")
    assert client.patch(f"{TRIG}/{global_trigger_repo.id}", json={"secret_label": "other-creds"},
                        headers=admin_headers).status_code == 200
    assert_error(client.delete(f"{SEC}/other-creds", headers=admin_headers), 409)
    assert client.delete(f"{SEC}/test-creds", headers=admin_headers).status_code == 204
    assert k8s_client["delete_namespaced_secret_mock"].called
    assert_error(client.get(f"{SEC}/test-creds", headers=admin_headers), 404)


def test_assigned_secret_enabled_flag_and_rotation_need_no_lock(client, admin_headers, k8s_client, assigned_secret):
    assert client.patch(f"{SEC}/test-creds", json={"values": {"TOKEN": "n"}}, headers=admin_headers).status_code == 200
    assert client.patch(f"{SEC}/test-creds", json={"enabled": False}, headers=admin_headers).status_code == 200


def test_a_deleted_secret_is_gone_its_stored_value_deleted_and_its_label_free(
        client, admin_headers, k8s_client, assigned_secret, project):
    assert client.delete(f"{SEC}/test-creds", headers=admin_headers).status_code == 204
    assert k8s_client["delete_namespaced_secret_mock"].called
    assert_error(client.get(f"{SEC}/test-creds", headers=admin_headers), 404)
    assert client.get(f"/projects/{project.id}/secrets", headers=admin_headers).json() == []
    assert client.post(SEC, json=secret_body(label="test-creds"), headers=admin_headers).status_code == 201


# ---------------------------------------------------------------- delete, ids and HTTP edges

def test_unused_resources_delete_204_then_404(client, admin_headers, global_dataset, global_trigger_repo,
                                              global_results_repo):
    for base, rid in [(DS, global_dataset.id), (TRIG, global_trigger_repo.id), (RES, global_results_repo.id)]:
        assert client.delete(f"{base}/{rid}", headers=admin_headers).status_code == 204
        assert_error(client.get(f"{base}/{rid}", headers=admin_headers), 404)


def test_assigned_repo_needs_no_lock_to_delete_or_disable_and_its_path_is_free_again(
        client, admin_headers, assigned_trigger_repo, global_trigger_repo, git_provider):
    url = f"{TRIG}/{global_trigger_repo.id}"
    assert client.patch(url, json={"enabled": False}, headers=admin_headers).status_code == 200
    assert client.delete(url + "?force=true", headers=admin_headers).status_code == 204
    assert_error(client.get(url, headers=admin_headers), 404)
    body = {"provider_id": git_provider.id, "repo_path": global_trigger_repo.repo_path, "secret_label": "test-creds"}
    assert client.post(TRIG, json=body, headers=admin_headers).status_code == 201


@pytest.mark.parametrize("bad_id", ["abc", "1.5", "0", "999999", str(2**63)])  # non-integer, unknown, out of range
def test_non_integer_or_unknown_id_is_404(client, admin_headers, bad_id):
    for base in (DS, TRIG, RES, PROV):
        for method in ("get", "patch", "delete"):
            assert_error(getattr(client, method)(f"{base}/{bad_id}", json={"enabled": True}, headers=admin_headers), 404)


def test_methods_bodies_and_empty_lists(client, admin_headers, global_dataset):
    for url in (DS, SEC, TRIG, RES, PROV):
        for method in ("put", "delete", "patch"):
            assert_error(getattr(client, method)(url, json={}, headers=admin_headers), 405)
        assert_error(client.post(url, content="[1, 2]", headers=admin_headers), 422)  # non-object JSON
        malformed = client.post(url, content="{not json", headers=admin_headers)
        assert 400 <= malformed.status_code < 500 and "error" in malformed.json()
    assert_error(client.put(f"{DS}/{global_dataset.id}", json={}, headers=admin_headers), 405)
    for url in (DS, SEC, TRIG, RES, PROV):
        body = client.get(url + "/", headers=admin_headers).json()  # trailing slash works
        items = body if isinstance(body, list) else body["items"]
        assert len(items) == (1 if url in (DS, SEC) else 0)  # the dataset fixture brings its secret
