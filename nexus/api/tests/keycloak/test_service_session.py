"""
The API's Keycloak (app.clients.keycloak, ADR 0039): the service account's one session for the process, which every
`get_keycloak()` shares, and a user's own login, which gets a session of its own for the call. The rules on top of
them are in test_keycloak_users.py and test_keycloak_helper.py; the session itself is fednode's.
"""
import pytest
import responses
from responses import matchers

from fednode.clients.keycloak import KeycloakAuthenticationError
from fednode.clients.keycloak.client import Keycloak, client_secret, service_password, service_session, user_tokens

from app.clients import keycloak as api_keycloak
from app.clients.keycloak import SERVICE_SESSION, get_keycloak
from app.settings import settings
from tests.helpers.keycloak import URLS

KEYCLOAK = settings.services.keycloak
FORM = matchers.header_matcher({"Content-Type": "application/x-www-form-urlencoded"})


def service_login(token: str = "service-token"):
    """The service account's password grant, as the token endpoint answers it."""
    return {
        "method": responses.POST,
        "url": URLS["get_token"],
        "json": {"access_token": token, "expires_in": 300},
        "match": [
            matchers.urlencoded_params_matcher({
                "client_id": "admin-cli", "grant_type": "password",
                "username": KEYCLOAK.service_user, "password": service_password(KEYCLOAK),
            }),
            FORM,
        ],
    }


@pytest.fixture
def signed_out(monkeypatch):
    """The module's session replaced by one with no token yet: the real one keeps its token for the process."""
    session = service_session(KEYCLOAK)
    monkeypatch.setattr(api_keycloak, "SERVICE_SESSION", session)
    return session


def test_get_keycloak_is_the_platform_rules_on_the_service_session(mocker):
    keycloak = mocker.patch.object(api_keycloak, "Keycloak")

    assert get_keycloak() is keycloak.return_value
    keycloak.assert_called_once_with(SERVICE_SESSION)


def test_the_service_session_is_the_service_account_on_the_nodes_realm():
    assert SERVICE_SESSION.base_url == KEYCLOAK.url.rstrip("/")
    assert SERVICE_SESSION.realm == KEYCLOAK.realm
    assert SERVICE_SESSION.username == KEYCLOAK.service_user
    assert SERVICE_SESSION.client_id == "admin-cli"


def test_every_get_keycloak_shares_one_login(signed_out):
    with responses.RequestsMock() as rsps:
        rsps.add(**service_login())
        rsps.add(responses.GET, URLS["client"], json=[{"id": "clientid"}])
        rsps.add(responses.GET, URLS["client_secret"] % "clientid", json={"value": "clientsecret"})

        first, second = get_keycloak(), get_keycloak()

        logins = [call for call in rsps.calls if call.request.method == "POST"]
        sent = {call.request.headers["Authorization"] for call in rsps.calls if call.request.method == "GET"}

    assert isinstance(first, Keycloak)
    assert first.session is second.session is signed_out
    assert first.client_secret == "clientsecret"
    assert len(logins) == 1
    assert sent == {"Bearer service-token"}


def test_a_token_keycloak_refuses_is_replaced_once_and_the_call_sent_again(signed_out):
    with responses.RequestsMock() as rsps:
        rsps.add(**service_login("old-token"))
        rsps.add(**service_login("new-token"))
        rsps.add(responses.GET, URLS["client"], status=401)
        rsps.add(responses.GET, URLS["client"], json=[{"id": "clientid"}])
        rsps.add(responses.GET, URLS["client_secret"] % "clientid", json={"value": "clientsecret"})

        get_keycloak()
        sent = [call.request.headers["Authorization"] for call in rsps.calls if call.request.method == "GET"]

    assert sent == ["Bearer old-token", "Bearer new-token", "Bearer new-token"]


def test_a_refused_service_login_is_a_401_error(signed_out):
    with responses.RequestsMock() as rsps:
        rsps.add(**{**service_login(), "json": {"error": "invalid_grant"}, "status": 401})
        with pytest.raises(KeycloakAuthenticationError) as refused:
            get_keycloak()

    assert (refused.value.code, refused.value.description) == (401, "Failed to login")


def test_a_users_login_is_the_platforms_client_grant_with_the_users_credentials():
    with responses.RequestsMock() as rsps:
        rsps.add(
            responses.POST, URLS["get_token"],
            json={"access_token": "user-access", "refresh_token": "user-refresh", "expires_in": 300},
            match=[
                matchers.urlencoded_params_matcher({
                    "client_id": KEYCLOAK.client, "client_secret": client_secret(KEYCLOAK),
                    "grant_type": "password", "username": "user@email.com", "password": "pass",
                }),
                FORM,
            ],
        )
        tokens = user_tokens(KEYCLOAK, grant_type="password", username="user@email.com", password="pass")

    assert tokens == {"token": "user-access", "refresh_token": "user-refresh"}


def test_a_users_login_the_realm_refuses_is_a_401_error():
    with responses.RequestsMock() as rsps:
        rsps.add(responses.POST, URLS["get_token"], json={"error": "invalid_grant"}, status=401)
        with pytest.raises(KeycloakAuthenticationError) as refused:
            user_tokens(KEYCLOAK, grant_type="password", username="user@email.com", password="wrong")

    assert (refused.value.code, refused.value.description) == (401, "Failed to login")
