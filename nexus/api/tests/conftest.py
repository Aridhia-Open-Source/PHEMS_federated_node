import base64
import json
from copy import deepcopy
from pytest import fixture
import pytest
from datetime import datetime as dt, timedelta
from sqlalchemy.orm.session import close_all_sessions
from sqlalchemy import text
from unittest.mock import Mock
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app
from app.database.base_model import Base, db, engine, request_scope
from app.models.dataset import Dataset
from app.models.project import Project
from app.models.project_dataset import ProjectDataset
from app.models.task import Task
from app.models.git_provider import ConnectionCheck, ConnectionStatus, GitProvider
from app.models.git_repository import GitRepositoryMixin
from app.models.project_trigger_repository import ProjectTriggerRepository
from app.models.trigger_repository import TriggerRepository
from app.models.secret import Secret
from app.models.secret_provider_type import SecretProviderType
from app.models.project_results_repository import ProjectResultsRepository
from app.models.results_repository import ResultsRepository
from app.models.results_backend import ResultsBackend
from app.models.api_request_trigger import ApiRequestTrigger
from app.helpers.wrappers import access_tokens
from app.helpers.exceptions import AuthenticationError
from app.rules.ownership import set_creator
from app.dtos.caller import Caller
from app.models.user import User
from app.models.setting_group import BUILTIN_GROUPS, SettingGroup
from tests.helpers.pull_requests import pr_body

# Sample responses shared with the nexus client (fednode/tests/contract). The test compose file mounts them at /contract; outside docker they are in the repo.
CONTRACT_DIR = Path("/contract") if Path("/contract").is_dir() else (
    Path(__file__).resolve().parents[2] / "client" / "tests" / "contract"
)


@fixture(scope='session', autouse=True)
def check_database_connection():
    """Check database connectivity before running any tests. Exit entire suite if DB unavailable."""
    max_retries = 5
    retry_delay = 1
    for attempt in range(max_retries):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"DB connection attempt {attempt + 1}/{max_retries} failed, retrying...")
                time.sleep(retry_delay)
            else:
                msg = f"DATABASE UNAVAILABLE: Could not connect after {max_retries} attempts: {e}"
                print(f"\n{msg}\n")
                pytest.exit(msg, 1)


sample_repo_uri = "github.com/org/test-repo"
# Dagster's token (role System): it passes the routers and Cedar's system checks, but is not an admin (no `revoked`)
SYSTEM_TOKEN = "system_token"
# The test bearer tokens and the node role each one's verified claims carry. tests/keycloak/test_token_verification.py
# checks the real verification; everywhere else access_tokens.claims (app.helpers.wrappers) is stubbed with these.
TEST_TOKEN_ROLES = {"admin_token": "Administrator", SYSTEM_TOKEN: "System", "user_token": "Users"}
# The role group each node role comes from (ADR 0036); a token carries it in its groups claim
ROLE_GROUPS = {
    "SuperUser": "/roles/superuser", "Administrator": "/roles/admins", "Operator": "/roles/operator",
    "NodeAdmin": "/roles/nodeadmin",
    "System": "/roles/system",
}
SYSTEM_UUID = "5d0e7c56-3b1f-4f0a-9d7e-2f4c1a8b9e10"


ADMIN_UUID = "9f18d2b5-edbc-4b4a-aab9-3a57bf67adbb"


def owned_by_admin(record):
    """A record made in a test without the API is created and owned by the admin user, who manages it."""
    admin = Caller(user_id=ADMIN_UUID, role="Administrator", groups=["/roles/admins"], user=User.seen(ADMIN_UUID, "admin"))
    set_creator(record, admin)
    return record


def provider_of(uri: str, type: str = "github", api_uri: str | None = None) -> GitProvider:
    """The git provider serving a schemeless repository uri (host/owner/repo), created on first use."""
    host = uri.split("/")[0]
    provider = GitProvider.query.filter_by(uri=f"https://{host}").one_or_none()
    if provider is None:
        default_api = "https://api.github.com" if host == "github.com" else f"https://{host}/api/v1"
        provider = GitProvider(
            name=f"{type}-{host}", type=type, uri=f"https://{host}", api_uri=api_uri or default_api
        )
        owned_by_admin(provider).add()
    return provider


def new_repo(model, uri: str, secret_id: int, type: str = "github", api_uri: str | None = None):
    """A global trigger or results repository (model) at a schemeless uri, its provider found or created."""
    repo = model(
        provider_id=provider_of(uri, type, api_uri).id, repo_path="/".join(uri.split("/")[-2:]), secret_id=secret_id
    )
    owned_by_admin(repo).add()
    return repo

sample_ds_body = {
    "name": "TestDs",
    "host": "db",
    "port": 5432,
    "secret_label": "test-creds",
    "repository": sample_repo_uri,
}

@fixture
def image_name():
    return "example:latest"

@fixture
def user_token():
    return "user_token"

# Users' section
@fixture
def admin_user_uuid():
    return ADMIN_UUID

@fixture
def user_uuid():
    return "af3301a1-8b02-47b3-8fae-a36b16a6ca32"

@fixture
def login_admin():
    return "admin_token"

@fixture
def admin_user(admin_user_uuid):
    return {"email": "admin@admin.com", "username": "admin", "id": admin_user_uuid}

@fixture
def basic_user(user_uuid):
    return {"email": "test@basicuser.com", "username": "test@basicuser.com", "id": user_uuid}

@fixture
def simple_admin_header(login_admin):
    return {"Authorization": f"Bearer {login_admin}"}

@fixture
def post_json_admin_header(login_admin):
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {login_admin}"
    }

@fixture
def system_headers():
    """The Dagster System user's bearer token, with a JSON content type."""
    return {"Content-Type": "application/json", "Authorization": f"Bearer {SYSTEM_TOKEN}"}

@fixture
def simple_user_header(user_token):
    return {"Authorization": f"Bearer {user_token}"}

@fixture
def post_json_user_header(user_token):
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {user_token}"
    }

@fixture
def post_form_admin_header(login_admin):
    return {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Bearer {login_admin}"
    }


class Client(TestClient):
    """httpx's get and delete take no body; these do, as the previous backend's test client did."""

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)


# Starlette client to perform requests. The test runs in one DB session scope, which its requests join
# (app/middleware.py), so fixtures and handlers share a session as they did in the previous backend's app context.
@fixture
def client():
    token = request_scope.set("test")
    Base.metadata.create_all(engine)
    # The built-in setting groups, which the migration creates
    db.session.add_all(SettingGroup(name=name, builtin=True) for name in BUILTIN_GROUPS)
    db.session.commit()
    with Client(create_app(), raise_server_exceptions=False) as tclient:
        yield tclient
    db.session.remove()
    close_all_sessions()
    Base.metadata.drop_all(engine)
    request_scope.reset(token)


# K8s
@fixture
def k8s_config(mocker):
    mocker.patch('fednode.clients.kubernetes.client.load_kubernetes_config', return_value=None)

@fixture
def v1_mock(mocker):
    return {
        "read_namespaced_secret_mock": mocker.patch(
            'fednode.clients.kubernetes.client.KubernetesClient.read_namespaced_secret'
        ),
        "patch_namespaced_secret_mock": mocker.patch(
            'fednode.clients.kubernetes.client.KubernetesClient.patch_namespaced_secret'
        ),
        "delete_namespaced_secret_mock": mocker.patch(
            'fednode.clients.kubernetes.client.KubernetesClient.delete_namespaced_secret'
        ),
        "create_namespaced_secret_mock": mocker.patch(
            'fednode.clients.kubernetes.client.KubernetesClient.create_namespaced_secret'
        ),
        "create_namespaced_config_map_mock": mocker.patch(
            'fednode.clients.kubernetes.client.KubernetesClient.create_namespaced_config_map'
        )
    }


@fixture(autouse=True)
def git_sessions(mocker):
    """
    The API keeps one git session per repository and permission (app.helpers.git) for the life of the process, with the
    token it holds. The test database starts its ids over, so a session one test made must not serve the next.
    """
    mocker.patch.dict("app.helpers.git._sessions", clear=True)


@fixture(autouse=True)
def run_resources_deletes(mocker, k8s_config):
    """
    What a task reaching SUCCESS, FAILED or CANCELED deletes in the tasks namespace (its run's Secret and
    ConfigMap, by label), for every test that PATCHes a task to one of them.
    """
    return {
        "secrets": mocker.patch('fednode.clients.kubernetes.client.KubernetesClient.delete_collection_namespaced_secret'),
        "config_maps": mocker.patch('fednode.clients.kubernetes.client.KubernetesClient.delete_collection_namespaced_config_map'),
    }


@fixture
def k8s_client(v1_mock, k8s_config):
    all_clients = {}
    all_clients.update(v1_mock)
    all_clients["read_namespaced_secret_mock"].return_value.data = {
        "USERNAME": "YWJjMTIz",
        "PASSWORD": "YWJjMTIz",
        "USER": "YWJjMTIz",
        "TOKEN": "YWJjMTIz"
    }
    return all_clients


@fixture
def reg_k8s_client(k8s_client):
    k8s_client["read_namespaced_secret_mock"].return_value.data.update({
            ".dockerconfigjson": base64.b64encode("{\"auths\": {}}".encode()).decode()
        })
    return k8s_client


@fixture
def project(client) -> Project:
    """The project datasets, tasks and whitelisted images belong to in tests."""
    project = Project(name="TestProject", enabled=True)
    owned_by_admin(project).add()
    return project


@fixture
def disabled_project(project) -> Project:
    """The project disabled, as assigning its results repository needs."""
    project.enabled = False
    db.session.commit()
    return project


@fixture
def enabled_project(project) -> Project:
    """The project enabled. A new Project is disabled, and the evaluate and launch sensors
    leave out disabled projects."""
    project.enabled = True
    db.session.commit()
    return project


@fixture
def make_task(client, project):
    """Factory for a task with its own ApiRequestTrigger trigger"""
    def _make(project=project, **fields) -> Task:
        api_request = ApiRequestTrigger(project_id=project.id, user_id="user")
        api_request.add()
        task = Task(
            name="task", requested_by="user", project_id=project.id, trigger_id=api_request.id,
            spec={"image": "img:1", "dataset_id": None, "env": {}}
        )
        task.spec.dataset_id = fields.pop("dataset_id", None)
        for field, value in fields.items():
            setattr(task, field, value)
        task.add()
        return task
    return _make


@fixture
def other_project(client) -> Project:
    """A second project, for checking one project cannot reach another's rows."""
    project = Project(name="OtherProject", enabled=True)
    owned_by_admin(project).add()
    return project


# The secret the dataset and repository fixtures reference. sample_ds_body names it too.
@fixture
def secret(client) -> Secret:
    secret = Secret(label="test-creds", provider=SecretProviderType.K8S)
    owned_by_admin(secret).add()
    return secret


# Git provider fixtures
@fixture
def git_provider(client) -> GitProvider:
    """The github.com provider the repository fixtures are on."""
    return provider_of(sample_repo_uri)


@fixture
def make_provider(client):
    """Factory for a global git provider at https://<host>, its API on the host as provider_of builds it."""
    def _make(host: str = "github.com", type: str = "github", **fields) -> GitProvider:
        provider = provider_of(f"{host}/org/repo", type)
        for name, value in fields.items():
            setattr(provider, name, value)
        db.session.commit()
        return provider
    return _make


# Trigger repository fixtures
@fixture
def trigger_repo(client, secret) -> TriggerRepository:
    """A global trigger repository, assigned to no project."""
    return new_repo(TriggerRepository, sample_repo_uri, secret.id)


@fixture
def assign_trigger(client, project, secret):
    """Factory for a global trigger repository and its assignment to a project."""
    def _assign(uri, watch_dir="", project=project, provider="github", api_uri=None):
        provider_row = provider_of(uri, provider, api_uri)
        repo = TriggerRepository.query.filter_by(
            provider_id=provider_row.id, repo_path="/".join(uri.split("/")[-2:])
        ).one_or_none()
        if repo is None:
            repo = new_repo(TriggerRepository, uri, secret.id, provider, api_uri)
        assignment = ProjectTriggerRepository(project.id, repo.id, watch_dir=watch_dir, base_branch="main")
        assignment.add()
        return assignment
    return _assign


@fixture
def default_repo(client, user_uuid, k8s_client, mock_kc_client, project, secret, trigger_repo) -> ProjectTriggerRepository:
    """The project's assignment of the trigger repository, watching the whole repository."""
    # The project's default dataset, which a pull request of the repository runs against
    dataset = Dataset(name="DefaultDatasetForRepo", host="example.com", port=5432, secret_id=secret.id)
    owned_by_admin(dataset).add(user_id=user_uuid)
    ProjectDataset(project.id, dataset.id).add()

    assignment = ProjectTriggerRepository(project.id, trigger_repo.id, watch_dir="", base_branch="main")
    assignment.initial_cursor = dt(2026, 1, 1)
    assignment.add()
    return assignment


# Results repository fixtures
@fixture
def results_repo(client, secret) -> ResultsRepository:
    """A global results repository, assigned to no project."""
    return new_repo(ResultsRepository, "github.com/org/results", secret.id)


@fixture
def results_assignment(client, project, results_repo) -> ProjectResultsRepository:
    """The project's assignment of the results repository."""
    assignment = ProjectResultsRepository(project.id, results_repo.id, target_dir="results", base_branch="main")
    assignment.add()
    return assignment


# Global resources: unassigned factories, then the same assigned to `project` through the PUT routes
@fixture
def admin_headers(post_json_admin_header):
    """Admin bearer token with a JSON content type, for client.get/put/post/patch/delete."""
    return post_json_admin_header


@fixture
def make_global_secret(client):
    def _make(label="test-creds") -> Secret:
        secret = Secret(label=label, provider=SecretProviderType.K8S)
        owned_by_admin(secret).add()
        return secret
    return _make


@fixture
def make_global_dataset(client, user_uuid, k8s_client, mock_kc_client, secret):
    def _make(name="GlobalDs", secret=secret) -> Dataset:
        dataset = Dataset(name=name, host="example.com", port=5432, secret_id=secret.id)
        owned_by_admin(dataset).add(user_id=user_uuid)
        return dataset
    return _make


@fixture
def make_trigger_repo(client, secret):
    def _make(uri="github.com/org/triggers", secret=secret) -> TriggerRepository:
        return new_repo(TriggerRepository, uri, secret.id)
    return _make


@fixture
def make_results_repo(client, secret):
    def _make(uri="github.com/org/results-global", secret=secret) -> ResultsRepository:
        return new_repo(ResultsRepository, uri, secret.id)
    return _make


@fixture
def global_secret(secret) -> Secret:
    return secret


@fixture
def global_dataset(make_global_dataset) -> Dataset:
    return make_global_dataset()


@fixture
def global_trigger_repo(make_trigger_repo) -> TriggerRepository:
    return make_trigger_repo()


@fixture
def global_results_repo(make_results_repo) -> ResultsRepository:
    return make_results_repo()


@fixture
def assigned_secret(client, admin_headers, project, global_secret) -> dict:
    """PUT /projects/<pid>/secrets/<label>; the project resource as the route returns it."""
    response = client.put(f"/projects/{project.id}/secrets/{global_secret.label}", json={}, headers=admin_headers)
    assert response.status_code == 201, response.json()
    return response.json()


@fixture
def assigned_dataset(client, admin_headers, project, global_dataset) -> dict:
    """PUT /projects/<pid>/datasets/<dataset id>; the project resource as the route returns it."""
    response = client.put(f"/projects/{project.id}/datasets/{global_dataset.id}", json={}, headers=admin_headers)
    assert response.status_code == 201, response.json()
    return response.json()


@fixture
def assigned_trigger_repo(client, admin_headers, project, global_trigger_repo) -> dict:
    """PUT /projects/<pid>/repositories/triggers/<repo id>, watching "triggers"; the project resource as returned."""
    response = client.put(
        f"/projects/{project.id}/repositories/triggers/{global_trigger_repo.id}",
        json={"watch_dir": "triggers", "base_branch": "main"}, headers=admin_headers
    )
    assert response.status_code == 201, response.json()
    return response.json()


@fixture
def assigned_results_repo(client, admin_headers, project, global_results_repo) -> dict:
    """PUT /projects/<pid>/repositories/results/<repo id>, target_dir "results"; the project resource as returned.
    The route needs the project disabled, so it is disabled for the PUT and enabled again."""
    project.enabled = False
    db.session.commit()
    response = client.put(
        f"/projects/{project.id}/repositories/results/{global_results_repo.id}",
        json={"target_dir": "results", "base_branch": "main"}, headers=admin_headers
    )
    assert response.status_code == 201, response.json()
    project.enabled = True
    db.session.commit()
    return response.json()


# A pull request posted after a project resource is created has to be merged after its cursor (the
# resource's creation time when no PR is stored yet), so the default is a fixed date in the future.
PR_MERGED_AT = "2030-01-01T10:00:00Z"
# A spec file the assigned_trigger_repo project resource (watch_dir "triggers") matches
WATCHED_SPEC_FILE = {"path": "triggers/spec.json", "status": "added"}
SPEC_RAW = json.dumps({"spec": {"image": "img:1"}})


@fixture
def make_pr_batch():
    """
    Body for POST /global/repositories/triggers/<id>/pull_requests, one valid PR per number
    (default [1]). By default each is merged at PR_MERGED_AT into "main" and adds
    triggers/spec.json, so it matches assigned_trigger_repo. **fields override every PR's
    fields, e.g. base_branch="dev" or changed_files=[...].
    """
    def _make(*numbers, **fields) -> dict:
        fields = {"merged_at": PR_MERGED_AT, "changed_files": [WATCHED_SPEC_FILE], **fields}
        return {"pull_requests": [pr_body(number, **fields) for number in (numbers or (1,))]}
    return _make


@fixture
def ingest_prs(client, system_headers, make_pr_batch):
    """
    Factory: POST the batch of make_pr_batch(*numbers, **fields) to the global trigger
    repository repo_id, assert 201 and return the response JSON {"created", "existing"}.
    """
    def _ingest(repo_id, *numbers, **fields) -> dict:
        response = client.post(
            f"/global/repositories/triggers/{repo_id}/pull_requests",
            json=make_pr_batch(*numbers, **fields), headers=system_headers
        )
        assert response.status_code == 201, response.json()
        return response.json()
    return _ingest


@fixture
def pr_trigger(project, global_trigger_repo, assigned_trigger_repo, ingest_prs) -> str:
    """
    PR #1 ingested after assigning global_trigger_repo to `project`, so the project has an
    UNKNOWN trigger for it. Returns the URL of that trigger:
    /projects/<project id>/repositories/triggers/<repo id>/pull_requests/1
    """
    ingest_prs(global_trigger_repo.id, 1)
    return f"/projects/{project.id}/repositories/triggers/{global_trigger_repo.id}/pull_requests/1"


@fixture
def spec_raw() -> str:
    """A valid PR spec file, the body field of POST .../pull_requests/<number>/task."""
    return SPEC_RAW


@fixture
def mock_connection_checks(mocker) -> dict:
    """
    Stops the healthchecks touching the network: every repository and dataset check returns
    OK. To fail one, set e.g.
    mocks["repository"].return_value = lambda: ConnectionCheck(ConnectionStatus.UNAUTHORIZED, "Unauthorized", 401)
    Secret checks read k8s_client's read_namespaced_secret mock (keys USERNAME, PASSWORD, USER, TOKEN).
    """
    ok = lambda: ConnectionCheck(ConnectionStatus.OK, "OK")
    return {
        "repository": mocker.patch.object(GitRepositoryMixin, "prepare_connection_check", return_value=ok),
        "dataset": mocker.patch.object(Dataset, "prepare_connection_check", return_value=ok),
    }


# Dataset Mocking
@fixture()
def dataset_post_body(default_repo, project):
    return deepcopy(sample_ds_body)


@fixture
def dataset(client, user_uuid, k8s_client, mock_kc_client, project, secret) -> Dataset:
    dataset = Dataset(name="TestDs", host="example.com", port=5432, secret_id=secret.id)
    owned_by_admin(dataset).add(user_id=user_uuid)
    ProjectDataset(project.id, dataset.id).add()
    return dataset


@fixture
def dataset_with_repo(client, user_uuid, k8s_client, mock_kc_client, project, secret) -> Dataset:
    # Create dataset first
    dataset = Dataset(name="TestDsRepo", host="example.com", port=5432, secret_id=secret.id)
    owned_by_admin(dataset).add(user_id=user_uuid)
    ProjectDataset(project.id, dataset.id).add()

    # Then the repository, assigned to the project
    repo = new_repo(TriggerRepository, "github.com/organisation/repository", secret.id)
    ProjectTriggerRepository(project.id, repo.id, watch_dir="", base_branch="main").add()

    return dataset


@fixture
def dataset_oracle(mocker, client, user_uuid, k8s_client, project, secret)  -> Dataset:
    dataset = Dataset(name="AnotherDS", host="example.com", port=5432, secret_id=secret.id, type="oracle")
    owned_by_admin(dataset).add(user_id=user_uuid)
    ProjectDataset(project.id, dataset.id).add()
    return dataset


@fixture
def new_user_email():
    return "test@test.com"


@fixture
def new_user(new_user_email):
    return {"email": new_user_email, "id": "8b707136-a2d8-4b69-9ab5-ec341011a62f", "username": new_user_email}


def claims_for(sub: str, username: str, role: str, groups: list[str] | None = None) -> dict:
    """
    The claims of a verified access token holding one node role (plus a Keycloak default role, ignored). groups
    defaults to the role's group.
    """
    if groups is None:
        groups = [ROLE_GROUPS[role]] if role in ROLE_GROUPS else []
    return {
        "sub": sub, "preferred_username": username, "groups": groups,
        "realm_access": {"roles": [role, "default-roles-federatednode"]},
    }


@fixture(autouse=True)
def token_claims(mocker, admin_user, basic_user) -> dict:
    """
    token -> the claims it verifies to. Add to it for other callers; any other token is a 401. The admin, the
    user and Dagster are three users, so a grant of one is not the others'.
    """
    claims = {
        "admin_token": claims_for(admin_user["id"], admin_user["username"], "Administrator"),
        "user_token": claims_for(basic_user["id"], basic_user["username"], "Users"),
        SYSTEM_TOKEN: claims_for(SYSTEM_UUID, "service-account-dagster", "System"),
    }

    def decode(token: str) -> dict:
        if token not in claims:
            raise AuthenticationError("Token is not valid")
        return claims[token]

    mocker.patch.object(access_tokens, 'claims', side_effect=decode)
    return claims


@fixture(autouse=True)
def mock_kc_client(mocker, basic_user):
    create_user_return = deepcopy(basic_user)
    create_user_return["password"] = "tempPassword!"
    kc_mock = {
        "main_tokens": mocker.patch(
            'app.routers.auth_api.user_tokens', return_value={"token": "access", "refresh_token": "refresh"}
        ),
        # TODO(DAR): the datasets_api Keycloak mock went with the DAR code in that module
        "users_api_kc": mocker.patch('app.routers.globals.users_api.get_keycloak', return_value=Mock(
            get_token=Mock(return_value={"access_token": "token"}),
            get_admin_token=Mock(return_value={"access_token": "admin_token"}),
            get_user_by_email=Mock(return_value=basic_user),
            list_users=Mock(return_value=[basic_user]),
            create_user=Mock(return_value=create_user_return),
            get_user_role=Mock(return_value="Users"),
        )),
    }
    return kc_mock
