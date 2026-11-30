from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from fednode.clients.keycloak import KeycloakAuthenticationError, KeycloakError
from fednode.clients.keycloak.admin import KeycloakAdmin
from fednode.clients.keycloak.client import Keycloak, service_session, user_tokens
from fednode.clients.keycloak.keys import KeycloakKeys
from fednode.clients.keycloak.login import KeycloakLogin
from fednode.clients.keycloak.session import KeycloakSession
from fednode.http import BaseSession, ClientError, ClientTimeout
from fednode.settings import KeycloakSettings

KC = "http://keycloak:8080"
REALM_URL = f"{KC}/realms/FederatedNode/protocol/openid-connect"
# What KeycloakAdmin asks its session for: the path under the session's own base URL
ADMIN_PATH = "/admin/realms/FederatedNode"
ADMIN_URL = f"{KC}{ADMIN_PATH}"
RESOURCE_SERVER = f"{ADMIN_PATH}/clients/c1/authz/resource-server"


def reply(status_code=200, body=None):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.ok = status_code < 400
    resp.json.return_value = body
    return resp


def token_reply(access_token="access", refresh_token="refresh", expires_in=300):
    return reply(200, {"access_token": access_token, "refresh_token": refresh_token, "expires_in": expires_in})


@pytest.fixture
def session():
    mock = MagicMock()
    mock.request.return_value = reply()
    return mock


@pytest.fixture
def login(session):
    return KeycloakLogin(KC + "/", "FederatedNode", session=session)


@pytest.fixture
def admin(session):
    return KeycloakAdmin(session, "FederatedNode")


def sent(session):
    """The method, url and keyword arguments of the one request made."""
    (method, url), kwargs = session.request.call_args.args, session.request.call_args.kwargs
    return method, url, kwargs


# KeycloakLogin


def test_the_login_session_carries_no_authorization():
    client = KeycloakLogin(KC, "FederatedNode")

    assert "Authorization" not in client._session.headers


def test_a_refresh_grant_is_a_form_posted_to_the_realm_token_endpoint(login, session):
    login.refresh_grant("global", "secret", "refresh")

    method, url, kwargs = sent(session)
    assert (method, url) == ("POST", f"{REALM_URL}/token")
    assert kwargs["data"] == {
        "client_id": "global", "client_secret": "secret", "grant_type": "refresh_token", "refresh_token": "refresh",
    }
    assert kwargs["timeout"] == (3, 10)


def test_the_password_grant_is_the_keycloak_sessions_not_the_login_clients(login):
    assert not hasattr(login, "password_grant")


def test_a_token_exchange_for_the_audience_client(login, session):
    login.exchange_grant("global", "secret", "access", "project-1", "access_token")

    assert sent(session)[2]["data"] == {
        "client_id": "global",
        "client_secret": "secret",
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "subject_token": "access",
        "audience": "project-1",
    }


def test_an_impersonation_names_the_user(login, session):
    login.exchange_grant("global", "secret", "access", "global", "refresh_token", requested_subject="user-1")

    data = sent(session)[2]["data"]
    assert data["requested_subject"] == "user-1"
    assert data["requested_token_type"] == "urn:ietf:params:oauth:token-type:refresh_token"


def test_a_permission_decision_is_asked_with_the_users_own_token(login, session):
    login.permission_decision("access", "global", "res-1#can_read")

    method, url, kwargs = sent(session)
    assert (method, url) == ("POST", f"{REALM_URL}/token")
    assert kwargs["headers"] == {"Authorization": "Bearer access"}
    assert kwargs["data"] == {
        "grant_type": "urn:ietf:params:oauth:grant-type:uma-ticket",
        "audience": "global",
        "response_mode": "decision",
        "permission": "res-1#can_read",
    }


def test_introspection_posts_the_token_with_the_client_credentials(login, session):
    login.introspect("global", "secret", "access")

    method, url, kwargs = sent(session)
    assert (method, url) == ("POST", f"{REALM_URL}/token/introspect")
    assert kwargs["data"] == {"client_id": "global", "client_secret": "secret", "token": "access"}


def test_the_realm_page_is_a_get_of_that_realm(session):
    KeycloakLogin(KC, "master", session=session).realm_info()

    assert sent(session)[:2] == ("GET", f"{KC}/realms/master")


def test_a_refused_login_is_returned_not_raised(login, session):
    session.request.return_value = reply(401, {"error": "invalid_grant"})

    response = login.refresh_grant("global", "secret", "expired")

    assert response.status_code == 401
    response.raise_for_status.assert_not_called()


def test_the_timeout_can_be_overridden(session):
    KeycloakLogin(KC, "FederatedNode", session=session, timeout=(3, 30)).realm_info()

    assert sent(session)[2]["timeout"] == (3, 30)


def test_a_timeout_is_a_client_timeout(login, session):
    session.request.side_effect = requests.ReadTimeout("slow")

    with pytest.raises(ClientTimeout):
        login.refresh_grant("global", "secret", "refresh")


def test_an_unreachable_keycloak_is_a_client_error(login, session):
    session.request.side_effect = requests.ConnectionError("refused")

    with pytest.raises(ClientError) as raised:
        login.realm_info()

    assert not isinstance(raised.value, ClientTimeout)


# KeycloakAdmin


# method, arguments, verb, path under the realm, request keyword arguments
ADMIN_CALLS = [
    ("find_clients", ("global",), "GET", "/clients", {"params": {"clientId": "global"}}),
    ("create_client", ({"clientId": "p"},), "POST", "/clients", {"json": {"clientId": "p"}}),
    ("client_secret", ("c1",), "GET", "/clients/c1/client-secret", {}),
    ("set_client_permissions", ("c1", {"enabled": True}), "PUT", "/clients/c1/management/permissions",
     {"json": {"enabled": True}}),
    ("update_resource_server", ("c1", {"a": 1}), "PUT", "/clients/c1/authz/resource-server", {"json": {"a": 1}}),
    ("get_role", ("Users",), "GET", "/roles/Users", {}),
    ("policies", ("c1",), "GET", "/clients/c1/authz/resource-server/policy", {"params": {}}),
    ("create_policy", ("c1", "/user", {"a": 1}), "POST", "/clients/c1/authz/resource-server/policy/user",
     {"json": {"a": 1}}),
    ("update_policy", ("c1", "p1", {"a": 1}), "PUT", "/clients/c1/authz/resource-server/policy/p1", {"json": {"a": 1}}),
    ("scopes", ("c1",), "GET", "/clients/c1/authz/resource-server/scope", {"params": {}}),
    ("create_scope", ("c1", {"a": 1}), "POST", "/clients/c1/authz/resource-server/scope", {"json": {"a": 1}}),
    ("resources", ("c1",), "GET", "/clients/c1/authz/resource-server/resource", {"params": {}}),
    ("create_resource", ("c1", {"a": 1}), "POST", "/clients/c1/authz/resource-server/resource", {"json": {"a": 1}}),
    ("update_resource", ("c1", "r1", {"a": 1}), "PUT", "/clients/c1/authz/resource-server/resource/r1",
     {"json": {"a": 1}}),
    ("permissions", ("c1",), "GET", "/clients/c1/authz/resource-server/permission/scope", {"params": {}}),
    ("create_permission", ("c1", {"a": 1}), "POST", "/clients/c1/authz/resource-server/permission/scope",
     {"json": {"a": 1}}),
    ("update_permission", ("c1", "m1", {"a": 1}), "PUT", "/clients/c1/authz/resource-server/permission/scope/m1",
     {"json": {"a": 1}}),
    ("users", (), "GET", "/users", {"params": {}}),
    ("create_user", ({"username": "u"},), "POST", "/users", {"json": {"username": "u"}}),
    ("user_roles", ("u1",), "GET", "/users/u1/role-mappings/realm", {}),
    ("assign_roles", ("u1", [{"name": "Users"}]), "POST", "/users/u1/role-mappings/realm",
     {"json": [{"name": "Users"}]}),
    ("reset_password", ("u1", {"value": "pw"}), "PUT", "/users/u1/reset-password", {"json": {"value": "pw"}}),
    ("update_realm", ({"a": 1},), "PUT", "", {"json": {"a": 1}}),
    ("partial_import", ({"a": 1},), "POST", "/partialImport", {"json": {"a": 1}}),
    ("user_profile", (), "GET", "/users/profile", {}),
    ("update_user_profile", ({"a": 1},), "PUT", "/users/profile", {"json": {"a": 1}}),
    ("client_profiles", (), "GET", "/client-policies/profiles", {}),
    ("update_client_profiles", ({"a": 1},), "PUT", "/client-policies/profiles", {"json": {"a": 1}}),
    ("client_policies", (), "GET", "/client-policies/policies", {}),
    ("update_client_policies", ({"a": 1},), "PUT", "/client-policies/policies", {"json": {"a": 1}}),
    ("client", ("c1",), "GET", "/clients/c1", {}),
    ("update_client", ("c1", {"a": 1}), "PUT", "/clients/c1", {"json": {"a": 1}}),
    ("regenerate_client_secret", ("c1",), "POST", "/clients/c1/client-secret", {}),
    ("client_role", ("c1", "realm-admin"), "GET", "/clients/c1/roles/realm-admin", {}),
    ("group_by_path", ("/roles/admins",), "GET", "/group-by-path/roles/admins", {}),
    ("delete_user", ("u1",), "DELETE", "/users/u1", {}),
    ("join_group", ("u1", "g1"), "PUT", "/users/u1/groups/g1", {}),
    ("assign_client_roles", ("u1", "c1", [{"name": "realm-admin"}]), "POST", "/users/u1/role-mappings/clients/c1",
     {"json": [{"name": "realm-admin"}]}),
]


def test_the_realm_itself_has_no_trailing_slash(admin, session):
    admin.realm()

    assert sent(session)[:2] == ("GET", ADMIN_PATH)


@pytest.mark.parametrize(("name", "args", "verb", "path", "extra"), ADMIN_CALLS, ids=[c[0] for c in ADMIN_CALLS])
def test_each_admin_call_goes_to_its_realm_path(admin, session, name, args, verb, path, extra):
    getattr(admin, name)(*args)

    method, url, kwargs = sent(session)
    assert (method, url) == (verb, f"{ADMIN_PATH}{path}")
    assert kwargs == extra


def test_query_parameters_keep_their_order_and_their_values(admin, session):
    admin.scopes("c1", permission=False, name="token-exchange")
    assert sent(session)[2]["params"] == {"permission": False, "name": "token-exchange"}

    admin.users(username="a@b.c", exact=True)
    assert sent(session)[2]["params"] == {"username": "a@b.c", "exact": True}


def test_a_policy_type_is_a_suffix_of_the_policy_path(admin, session):
    admin.policies("c1", "/client", name="token-exchange-global")

    assert sent(session)[:2] == ("GET", f"{RESOURCE_SERVER}/policy/client")
    assert sent(session)[2]["params"] == {"name": "token-exchange-global"}


# KeycloakAdmin on a KeycloakSession: the token, the base URL and what a refusal is come from the session


@pytest.fixture
def admin_session():
    session = KeycloakSession(KC + "/", "FederatedNode", "admin-cli", "fn-service", lambda: "pw")
    session.hold_token("admin-token", datetime.now(tz=timezone.utc) + timedelta(hours=1))
    return session


@pytest.fixture
def keycloak_admin(admin_session):
    return KeycloakAdmin(admin_session, "FederatedNode")


def test_an_admin_call_is_sent_to_the_realm_under_the_sessions_base_url_with_its_token(keycloak_admin):
    with patch("requests.Session.request", return_value=reply()) as request:
        keycloak_admin.users(username="u")

    assert request.call_args.args == ("GET", f"{ADMIN_URL}/users")
    assert request.call_args.kwargs["params"] == {"username": "u"}
    assert request.call_args.kwargs["headers"] == {"Authorization": "Bearer admin-token"}


def test_the_realm_itself_is_the_base_url_with_no_trailing_slash(keycloak_admin):
    with patch("requests.Session.request", return_value=reply()) as request:
        keycloak_admin.realm()

    assert request.call_args.args == ("GET", ADMIN_URL)


@pytest.mark.parametrize("status", [404, 409, 500])
def test_an_admin_error_status_is_returned_not_raised(keycloak_admin, status):
    resp = reply(status)

    with patch("requests.Session.request", return_value=resp):
        response = keycloak_admin.create_user({"username": "u"})

    assert response.status_code == status
    response.raise_for_status.assert_not_called()


def test_an_admin_timeout_is_a_client_timeout(keycloak_admin):
    with patch("requests.Session.request", side_effect=requests.ConnectTimeout("slow")):
        with pytest.raises(ClientTimeout):
            keycloak_admin.users()


def test_an_admin_call_the_token_was_refused_for_signs_in_again_and_is_sent_once_more(keycloak_admin, admin_session):
    answers = [reply(401), token_reply("fresh-token"), reply(200, [])]

    with patch("requests.Session.request", side_effect=answers) as request:
        response = keycloak_admin.users()

    assert response.status_code == 200
    login, retry = request.call_args_list[1], request.call_args_list[2]
    assert login.args == ("POST", f"{REALM_URL}/token")
    assert retry.kwargs["headers"] == {"Authorization": "Bearer fresh-token"}
    assert admin_session.access_token == "fresh-token"


def test_a_401_that_stays_a_401_is_returned_for_the_caller_to_read(keycloak_admin):
    answers = [reply(401), token_reply("fresh-token"), reply(401)]

    with patch("requests.Session.request", side_effect=answers) as request:
        response = keycloak_admin.users()

    assert response.status_code == 401
    assert request.call_count == 3


def test_a_403_does_not_sign_in_again(keycloak_admin):
    with patch("requests.Session.request", return_value=reply(403)) as request:
        response = keycloak_admin.users()

    assert response.status_code == 403
    request.assert_called_once()


# KeycloakKeys


def test_the_signing_keys_are_read_from_the_realm_certs_endpoint(session):
    keys = KeycloakKeys(KC + "/", "FederatedNode", session=session)
    session.request.return_value = reply(200, {"keys": [{"kid": "k1"}]})

    assert keys.jwks() == {"keys": [{"kid": "k1"}]}
    assert sent(session)[:2] == ("GET", f"{REALM_URL}/certs")
    assert keys.jwks_uri == f"{REALM_URL}/certs"


def test_an_error_status_for_the_keys_is_a_client_error(session):
    session.request.return_value = reply(503)

    with pytest.raises(ClientError, match="503"):
        KeycloakKeys(KC, "FederatedNode", session=session).jwks()


def test_a_timeout_reading_the_keys_is_a_client_timeout(session):
    session.request.side_effect = requests.ReadTimeout("slow")

    with pytest.raises(ClientTimeout):
        KeycloakKeys(KC, "FederatedNode", session=session).jwks()


# KeycloakSession


def user_session(**kwargs):
    return KeycloakSession(KC + "/", "FederatedNode", "global", "fn-service", lambda: "pw", lambda: "secret", **kwargs)


def client_session(**kwargs):
    return KeycloakSession(KC, "FederatedNode", "fn-client", client_secret=lambda: "secret", **kwargs)


def refused(description="Invalid user credentials"):
    return reply(401, {"error": "invalid_grant", "error_description": description})


def test_a_keycloak_session_is_a_session_on_the_keycloak_address_that_answers_every_status():
    session = KeycloakSession(KC + "/", "FederatedNode", "global", "fn-service", lambda: "pw", timeout=(2, 15))

    assert isinstance(session, BaseSession)
    assert session.base_url == KC
    assert session.token_path == "/realms/FederatedNode/protocol/openid-connect/token"
    assert session.timeout == session.adapter.timeout == (2, 15)
    assert session.auth_status_codes == frozenset({401})
    assert session.default_raise_for_status is False
    assert session.cookies._policy.allowed_domains() == ()


def test_the_password_grant_is_a_form_posted_to_the_token_endpoint_without_a_token():
    session = user_session()

    with patch("requests.Session.request", return_value=token_reply()) as request:
        session.grant()

    assert request.call_args.args == ("POST", f"{REALM_URL}/token")
    assert request.call_args.kwargs["data"] == {
        "client_id": "global", "client_secret": "secret", "grant_type": "password",
        "username": "fn-service", "password": "pw",
    }
    assert "headers" not in request.call_args.kwargs
    request.assert_called_once()


def test_a_public_client_sends_no_secret():
    session = KeycloakSession(KC, "FederatedNode", "admin-cli", "fn-service", lambda: "pw")

    with patch("requests.Session.request", return_value=token_reply()) as request:
        session.grant()

    assert request.call_args.kwargs["data"] == {
        "client_id": "admin-cli", "grant_type": "password", "username": "fn-service", "password": "pw",
    }


def test_without_a_user_the_session_signs_in_as_the_client():
    with patch("requests.Session.request", return_value=token_reply()) as request:
        client_session().grant()

    assert request.call_args.kwargs["data"] == {
        "client_id": "fn-client", "grant_type": "client_credentials", "client_secret": "secret",
    }


def test_the_credentials_are_read_again_at_every_grant():
    passwords, secrets = iter(["old", "rotated"]), iter(["old-secret", "new-secret"])
    session = KeycloakSession(
        KC, "FederatedNode", "global", "fn-service", lambda: next(passwords), lambda: next(secrets)
    )

    with patch("requests.Session.request", return_value=token_reply()) as request:
        session.grant()
        session.grant()

    data = [call.kwargs["data"] for call in request.call_args_list]
    assert [(d["password"], d["client_secret"]) for d in data] == [("old", "old-secret"), ("rotated", "new-secret")]


def test_a_refused_grant_is_the_answer_not_an_error():
    answer = refused()

    with patch("requests.Session.request", return_value=answer):
        assert user_session().grant() is answer

    answer.raise_for_status.assert_not_called()


def test_login_is_the_access_token_and_when_it_expires():
    before = datetime.now(tz=timezone.utc)

    with patch("requests.Session.request", return_value=token_reply("access", expires_in=300)):
        token, expires_at = user_session().login()

    after = datetime.now(tz=timezone.utc)
    assert token == "access"
    assert before + timedelta(seconds=300) <= expires_at <= after + timedelta(seconds=300)


def test_the_first_request_signs_in_and_sends_the_access_token():
    session = user_session()
    answers = [token_reply("access"), reply(200, [])]

    with patch("requests.Session.request", side_effect=answers) as request:
        session.get("/admin/realms/FederatedNode/users")

    assert [call.args for call in request.call_args_list] == [
        ("POST", f"{REALM_URL}/token"), ("GET", f"{ADMIN_URL}/users"),
    ]
    assert request.call_args.kwargs["headers"] == {"Authorization": "Bearer access"}
    assert session.access_token == "access"
    assert session.expires_at is not None


def test_a_refused_login_in_a_request_is_a_keycloak_authentication_error():
    session = user_session()

    with patch("requests.Session.request", return_value=refused()) as request:
        with pytest.raises(KeycloakAuthenticationError, match="Failed to login") as raised:
            session.get("/admin/realms/FederatedNode/users")

    assert raised.value.code == 401
    request.assert_called_once()


def test_a_refused_login_is_a_failed_login():
    with patch("requests.Session.request", return_value=refused()):
        with pytest.raises(KeycloakAuthenticationError) as raised:
            user_session().login()

    assert (raised.value.code, raised.value.description) == (401, "Failed to login")


def test_a_temporary_password_is_named():
    answer = reply(400, {"error": "resolve_required", "error_description": "Account is not fully set up"})

    with patch("requests.Session.request", return_value=answer):
        with pytest.raises(KeycloakAuthenticationError, match="Temporary password must be changed before logging in"):
            user_session().login()


def test_an_answer_with_no_description_is_a_failed_login():
    with patch("requests.Session.request", return_value=reply(401, {})):
        with pytest.raises(KeycloakAuthenticationError, match="Failed to login"):
            user_session().login()


def test_a_login_is_tried_once_by_default():
    with patch("requests.Session.request", return_value=refused()) as request, patch(
        "fednode.clients.keycloak.session.time.sleep"
    ) as sleep:
        with pytest.raises(KeycloakAuthenticationError):
            user_session().login()

    request.assert_called_once()
    sleep.assert_not_called()


def test_a_refused_login_is_tried_again_after_the_backoff_and_the_credentials_are_read_again():
    passwords = iter(["old", "rotated"])
    session = KeycloakSession(
        KC, "FederatedNode", "admin-cli", "fn-service", lambda: next(passwords), login_attempts=3, login_backoff=1.5
    )
    answers = [refused(), token_reply("access")]

    with patch("requests.Session.request", side_effect=answers) as request, patch(
        "fednode.clients.keycloak.session.time.sleep"
    ) as sleep:
        token, _ = session.login()

    assert token == "access"
    assert [call.kwargs["data"]["password"] for call in request.call_args_list] == ["old", "rotated"]
    sleep.assert_called_once_with(1.5)


def test_the_last_refusal_is_raised_when_the_attempts_run_out():
    session = user_session(login_attempts=3, login_backoff=0.5)
    answers = [refused(), refused(), reply(400, {"error_description": "Account is not fully set up"})]

    with patch("requests.Session.request", side_effect=answers) as request, patch(
        "fednode.clients.keycloak.session.time.sleep"
    ) as sleep:
        with pytest.raises(KeycloakAuthenticationError, match="Temporary password"):
            session.login()

    assert request.call_count == 3
    assert [call.args for call in sleep.call_args_list] == [(0.5,), (0.5,)]


def test_a_login_that_could_not_reach_keycloak_is_not_tried_again():
    session = user_session(login_attempts=3, login_backoff=0.5)

    with patch("requests.Session.request", side_effect=requests.ConnectionError("refused")) as request, patch(
        "fednode.clients.keycloak.session.time.sleep"
    ) as sleep:
        with pytest.raises(ClientError):
            session.login()

    request.assert_called_once()
    sleep.assert_not_called()


def test_a_token_answer_gives_its_body_and_its_token_of_a_type():
    answer = token_reply("access", "refresh")

    assert KeycloakSession.token_body(answer)["expires_in"] == 300
    assert KeycloakSession.token_from(answer, "access_token") == "access"
    assert KeycloakSession.token_from(answer, "refresh_token") == "refresh"


def test_a_refused_token_answer_is_a_keycloak_authentication_error():
    with pytest.raises(KeycloakAuthenticationError, match="Failed to login"):
        KeycloakSession.token_from(refused(), "access_token")


def test_a_keycloak_authentication_error_is_a_keycloak_error_answered_with_401():
    error = KeycloakAuthenticationError("Failed to login")

    assert isinstance(error, KeycloakError)
    assert isinstance(error, ClientError)
    assert error.code == 401


# The platform's Keycloak: the service account's session and a user's tokens


def keycloak_settings(tmp_path, **changes):
    values = {
        "url": KC, "realm": "FederatedNode", "client": "global", "service_user": "fn-service",
        "secrets_path": str(tmp_path), "secret": "fallback-secret", "service_password": "fallback-password",
        "login_attempts": 2, "login_backoff": 0.5,
    }
    return KeycloakSettings(**{**values, **changes})


def test_the_service_account_signs_in_on_the_realm_with_admin_cli(tmp_path):
    session = service_session(keycloak_settings(tmp_path))

    with patch("requests.Session.request", return_value=token_reply()) as request:
        session.grant()

    assert isinstance(session, KeycloakSession)
    assert (session.base_url, session.realm) == (KC, "FederatedNode")
    assert request.call_args.kwargs["data"] == {
        "client_id": "admin-cli", "grant_type": "password", "username": "fn-service", "password": "fallback-password",
    }


def test_the_service_account_signs_in_with_the_password_mounted_at_the_time(tmp_path):
    session = service_session(keycloak_settings(tmp_path))
    (tmp_path / "KEYCLOAK_SERVICE_PASSWORD").write_text("mounted\n", encoding="utf-8")

    with patch("requests.Session.request", return_value=token_reply()) as request:
        session.grant()
        (tmp_path / "KEYCLOAK_SERVICE_PASSWORD").write_text("rotated", encoding="utf-8")
        session.grant()

    assert [call.kwargs["data"]["password"] for call in request.call_args_list] == ["mounted", "rotated"]


def test_the_service_account_retries_a_refused_login_as_the_settings_say(tmp_path):
    session = service_session(keycloak_settings(tmp_path, login_attempts=2, login_backoff=0.5))

    with patch("requests.Session.request", side_effect=[refused(), token_reply("access")]) as request, patch(
        "fednode.clients.keycloak.session.time.sleep"
    ) as sleep:
        token, _ = session.login()

    assert token == "access"
    assert request.call_count == 2
    sleep.assert_called_once_with(0.5)


def test_a_users_tokens_are_a_grant_for_the_platform_client(tmp_path):
    with patch("requests.Session.request", return_value=token_reply("access", "refresh")) as request:
        tokens = user_tokens(keycloak_settings(tmp_path), grant_type="password", username="u", password="p")

    assert tokens == {"token": "access", "refresh_token": "refresh"}
    assert request.call_args.args == ("POST", f"{REALM_URL}/token")
    assert request.call_args.kwargs["data"] == {
        "client_id": "global", "client_secret": "fallback-secret",
        "grant_type": "password", "username": "u", "password": "p",
    }


def test_a_users_tokens_use_the_client_secret_mounted(tmp_path):
    (tmp_path / "KEYCLOAK_SECRET").write_text("mounted-secret\n", encoding="utf-8")

    with patch("requests.Session.request", return_value=token_reply()) as request:
        user_tokens(keycloak_settings(tmp_path), grant_type="refresh_token", refresh_token="r")

    assert request.call_args.kwargs["data"]["client_secret"] == "mounted-secret"


def test_a_refused_grant_for_a_user_is_a_keycloak_authentication_error(tmp_path):
    with patch("requests.Session.request", return_value=refused()):
        with pytest.raises(KeycloakAuthenticationError, match="Failed to login"):
            user_tokens(keycloak_settings(tmp_path), grant_type="password", username="u", password="wrong")


@pytest.fixture
def keycloak():
    """The platform's Keycloak on a service session whose admin calls answer the client lookup."""
    session = MagicMock(spec=KeycloakSession)
    session.realm = "FederatedNode"
    session.base_url = KC

    def request(method, path, **kwargs):
        return reply(200, {"value": "client-secret"} if path.endswith("/client-secret") else [{"id": "cid"}])

    session.request.side_effect = request
    return Keycloak(session)


def test_the_platform_keycloak_finds_its_client_and_its_secret_on_the_service_session(keycloak):
    assert keycloak.client_id == "cid"
    assert keycloak.client_secret == "client-secret"
    assert [call.args for call in keycloak.session.request.call_args_list] == [
        ("GET", f"{ADMIN_PATH}/clients"), ("GET", f"{ADMIN_PATH}/clients/cid/client-secret"),
    ]


def test_a_users_token_is_a_grant_on_a_session_of_their_own(keycloak):
    with patch("requests.Session.request", return_value=token_reply("access", "refresh")) as request:
        assert keycloak.get_token("u", "p") == "refresh"
        assert keycloak.get_token("u", "p", token_type="access_token") == "access"

    assert request.call_args.args == ("POST", f"{REALM_URL}/token")
    assert request.call_args.kwargs["data"] == {
        "client_id": "global", "client_secret": "client-secret",
        "grant_type": "password", "username": "u", "password": "p",
    }
    # The service account's own session made no grant for them
    assert keycloak.session.grant.call_count == 0


def test_a_refused_user_login_is_a_keycloak_authentication_error(keycloak):
    with patch("requests.Session.request", return_value=refused()):
        with pytest.raises(KeycloakAuthenticationError, match="Failed to login"):
            keycloak.get_token("u", "wrong")


def test_the_whole_answer_is_returned_when_the_caller_reads_a_temporary_password(keycloak):
    answer = reply(400, {"error_description": "Account is not fully set up"})

    with patch("requests.Session.request", return_value=answer):
        assert keycloak.get_token("u", "temp", raise_on_temp_pass=False) is answer
