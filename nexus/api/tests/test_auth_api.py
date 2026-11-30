"""
POST /login, POST /refresh_token and PUT /global/users/reset-password: what the routes hand to Keycloak (the node's
Keycloak settings, `user_tokens`, `get_keycloak`), and that a login Keycloak refuses is a 401 with the error as the
body. Keycloak is the autouse mock_kc_client's.
"""
import pytest
from fednode.clients.keycloak import KeycloakAuthenticationError, KeycloakError

from app.settings import settings

KEYCLOAK = settings.services.keycloak
RESET = "/global/users/reset-password"
RESET_BODY = {"email": "a@b.c", "tempPassword": "temp", "newPassword": "new"}


def test_login_asks_for_a_password_grant_on_the_nodes_keycloak(client, mock_kc_client):
    response = client.post("/login", data={"username": "user", "password": "pass"})

    assert (response.status_code, response.json()) == (200, {"token": "access", "refresh_token": "refresh"})
    mock_kc_client["main_tokens"].assert_called_once_with(KEYCLOAK, grant_type="password", username="user", password="pass")


@pytest.mark.parametrize("data", [{}, {"username": "user"}, {"password": "pass"}, {"username": "", "password": "pass"}])
def test_login_needs_a_username_and_a_password(client, mock_kc_client, data):
    assert client.post("/login", data=data).status_code == 400
    mock_kc_client["main_tokens"].assert_not_called()


def test_a_login_keycloak_refuses_is_a_401_with_the_error_as_the_body(client, mock_kc_client):
    mock_kc_client["main_tokens"].side_effect = KeycloakAuthenticationError("Failed to login")

    response = client.post("/login", data={"username": "user", "password": "wrong"})

    assert (response.status_code, response.json()) == (401, {"error": "Failed to login"})


def test_refresh_token_sends_the_bearer_token_as_a_refresh_grant(client, mock_kc_client):
    response = client.post("/refresh_token", headers={"Authorization": "Bearer the-refresh-token"})

    assert response.status_code == 200
    mock_kc_client["main_tokens"].assert_called_once_with(KEYCLOAK, grant_type="refresh_token", refresh_token="the-refresh-token")


def test_refresh_token_needs_a_token(client, mock_kc_client):
    assert client.post("/refresh_token").status_code == 401
    mock_kc_client["main_tokens"].assert_not_called()


def test_a_refresh_token_keycloak_refuses_is_a_401(client, mock_kc_client):
    mock_kc_client["main_tokens"].side_effect = KeycloakAuthenticationError("Failed to login")

    response = client.post("/refresh_token", headers={"Authorization": "Bearer expired"})

    assert (response.status_code, response.json()) == (401, {"error": "Failed to login"})


def test_reset_password_swaps_the_temporary_password_through_the_service_session(client, mocker):
    kc = mocker.patch("app.routers.auth_api.get_keycloak").return_value
    kc.get_user_by_email.return_value = {"id": "uuid", "username": "a@b.c"}

    response = client.put(RESET, json=RESET_BODY)

    assert response.status_code == 204
    kc.get_user_by_email.assert_called_once_with(email="a@b.c")
    kc.reset_user_pass.assert_called_once_with(user_id="uuid", username="a@b.c", old_pass="temp", new_pass="new")


@pytest.mark.parametrize("error, status", [
    (KeycloakAuthenticationError("Incorrect credentials"), 401), (KeycloakError("Could not update the password."), 500),
])
def test_a_reset_keycloak_refuses_keeps_its_status_and_message(client, mocker, error, status):
    kc = mocker.patch("app.routers.auth_api.get_keycloak").return_value
    kc.get_user_by_email.return_value = {"id": "uuid", "username": "a@b.c"}
    kc.reset_user_pass.side_effect = error

    response = client.put(RESET, json=RESET_BODY)

    assert (response.status_code, response.json()) == (status, {"error": error.description})
