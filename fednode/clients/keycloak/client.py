"""
The platform's Keycloak rules on one realm, moved from nexus-api (ADR 0039): user logins, roles and users, on the
service account's session.

What the service owns comes in through its `KeycloakSettings`: the address, the service account, and where its
credentials are read from (on every call, so a rotated secret is picked up without a restart). A service builds its
service account's session once (`service_session`) and keeps it: the token is shared by every request.
"""
import logging
import random
import re
import string
from pathlib import Path

from fednode.clients.keycloak import KeycloakAuthenticationError, KeycloakError
from fednode.clients.keycloak.admin import KeycloakAdmin
from fednode.clients.keycloak.login import KeycloakLogin
from fednode.clients.keycloak.session import KeycloakSession
from fednode.settings import KeycloakSettings

logger = logging.getLogger('keycloak_helper')
logger.setLevel(logging.INFO)

PASS_GENERATOR_SET = string.ascii_letters + string.digits + "!$@#.-_"

# The group each node role comes from (ADR 0036): a token carries it in its groups claim, and a grant to the group
# reaches its members. The realm creates them (realms.json); kc-init puts its own users in them the same way.
ROLE_GROUPS = {
    "SuperUser": "/roles/superuser",
    "Administrator": "/roles/admins",
    "Operator": "/roles/operator",
    "NodeAdmin": "/roles/nodeadmin",
    "Users": "/roles/users",
    "System": "/roles/system",
}


def read_secret(settings: KeycloakSettings, name: str, fallback: str | None) -> str:
    """
    Read a credential, preferring the mounted file over the settings value.

    kc-secrets is mounted as a directory (see the chart's kcSecretsMountPath helper) rather than injected via envFrom,
    so that a credential rotation reaches this process without a restart.

    Kubernetes refreshes a mounted secret within roughly two minutes, and only when it is mounted as
    a directory; a `subPath` mount is never updated. Reads are from tmpfs, so doing this per call is
    cheap.

    Local runs may supply a fallback; a missing credential or an unreadable file is an error.
    """
    path = Path(settings.secrets_path) / name
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        if fallback is None:
            raise KeycloakError(f"Credential {name} is neither mounted at {path} nor set in the environment") from None
        return fallback


def client_secret(settings: KeycloakSettings) -> str:
    """The `global` client secret."""
    return read_secret(settings, "KEYCLOAK_SECRET", settings.secret)


def service_password(settings: KeycloakSettings) -> str:
    return read_secret(settings, "KEYCLOAK_SERVICE_PASSWORD", settings.service_password)


def service_session(settings: KeycloakSettings) -> KeycloakSession:
    """
    The platform's service account (realm-admin in the node's realm, ADR 0036) on the node's realm, signing in with
    the password read at each login.
    """
    return KeycloakSession(
        settings.url,
        settings.realm,
        "admin-cli",
        settings.service_user,
        lambda: service_password(settings),
        login_attempts=settings.login_attempts,
        login_backoff=settings.login_backoff,
    )


def user_tokens(settings: KeycloakSettings, **grant) -> dict:
    """
    A password or refresh_token grant for the platform's client, without the admin calls Keycloak() makes:
    {"token": <access token>, "refresh_token": ...}. Clients send the access token (ADR 0035).
    """
    response = KeycloakLogin(settings.url, settings.realm).token(
        {"client_id": settings.client, "client_secret": client_secret(settings), **grant}
    )
    body = KeycloakSession.token_body(response)
    return {"token": body["access_token"], "refresh_token": body["refresh_token"]}


class Keycloak:
    """
    The platform's Keycloak rules: users and roles, and what a refused answer means. The calls are fednode's (the
    service account's `KeycloakSession` it is given, `KeycloakAdmin` for the admin API, ADR 0039); an answer that is
    not ok is turned into the service's errors here. A user's own login gets a session of its own for the call.
    """
    def __init__(self, session: KeycloakSession, client='global') -> None:
        self.session = session
        self.client_name = client
        self.admin = KeycloakAdmin(session, session.realm)
        self.client_id = self.get_client_id()
        self.client_secret = self._get_client_secret()

    def check_if_keycloak_resp_executable(self, response) -> bool:
        """
        If the response status code is:
            - 2xx (ok) or
            - 409 (conflict, resource already exists)
        return true, meaning we don't need to recreate them and we can continue
        """
        return response.status_code == 409 or response.ok

    def _get_client_secret(self, client_id:str=None) -> str:
        """
        Given the client id, fetches the client's secret if has one.
        """
        if not client_id:
            client_id = self.client_id

        secret_resp = self.admin.client_secret(client_id)
        if not secret_resp.ok:
            logger.info(secret_resp.content.decode())
            raise KeycloakError(f"Failed to fetch {client_id}'s secret")

        return secret_resp.json()["value"]

    def get_token(self, username=None, password=None, token_type='refresh_token', raise_on_temp_pass:bool=True) -> str:
        """
        Get a token for a given set of credentials

        :params token_type: one of "refresh_token" and "access_token"
        :params raise_on_temp_pass: if set to False, it will exit early and
            return the whole response object, otherwise it will raise exceptions
            on status code != 200
        """
        user = KeycloakSession(
            self.session.base_url, self.session.realm, self.client_name,
            username, lambda: password, lambda: self.client_secret
        )
        response_auth = user.grant()

        if not raise_on_temp_pass:
            return response_auth

        return user.token_from(response_auth, token_type)

    def get_client_id(self, client_name=None) -> str:
        """
        Get a give Keycloak client id, if not provided, the instanced
        one will be returned
        """
        if client_name is None:
            client_name = self.client_name

        client_id_resp = self.admin.find_clients(client_name)
        if not client_id_resp.ok:
            logger.info(client_id_resp.content.decode())
            raise KeycloakError("Could not find client")
        if not len(client_id_resp.json()):
            raise KeycloakError("Could not find project", 400)

        return client_id_resp.json()[0]["id"]

    def get_role(self, role_name:str) -> dict[str, str]:
        """
        Get the realm roles.

        Returns a dictionary {name: str, id: str}

        Raises a specific exception if not found
        """
        realm_resp = self.admin.get_role(role_name)
        match realm_resp.status_code:
            case 200:
                return realm_resp.json()
            case 404:
                logger.info(realm_resp.content.decode())
                raise KeycloakError(f"Role {role_name} does not exist", 400)
            case _:
                logger.info(realm_resp.content.decode())
                raise KeycloakError("Failed to fetch roles")

    ### USERS' section
    def create_user(self, set_temp_pass=False, **kwargs) -> dict:
        """
        Method that handles the user creation. Keycloak will need username as
        mandatory field, but we would set a temporary password so the user
        can reset it on the first login.
        **kwargs are optional parameters i.e. email, firstName, lastName, etc.
        """
        random_password = ''.join(random.choice(PASS_GENERATOR_SET) for _ in range(12))
        username = kwargs.get("username", kwargs.get("email"))

        # Make sure the role exists before creating the user
        role = self.get_role(kwargs.get("role", "Users"))

        user_response = self.admin.create_user({
            "firstName": kwargs.get("firstName", ""),
            "lastName": kwargs.get("lastName", ""),
            "email": kwargs.get("email"),
            "enabled": True,
            "emailVerified": True,
            "username": username,
            "credentials": [{
                "type": "password",
                "temporary": set_temp_pass,
                "value": random_password
            }]
        })

        if not user_response.ok and user_response.status_code != 409:
            logger.info(user_response.text)
            raise KeycloakError("Failed to create the user")

        user_info = self.get_user(username)

        # Assign a role
        self.assign_role_to_user(user_info["id"], role)
        self.join_group(user_info["id"], ROLE_GROUPS[role["name"]])

        user_info["password"] = random_password

        return user_info

    def assign_role_to_user(self, user_id:str, role:str|dict ="Users"):
        """
        Keycloak REST API can't handle role assignation to a user on creation
        has to be a separate call.

        :param user_id: a string representing the user_id from keycloak
        :param role: either a string with the role name, or a dictionary that contains role's name and id
        """
        if isinstance(role, str):
            role = self.get_role(role)
        user_role_response = self.admin.assign_roles(user_id, [role])
        if not user_role_response.ok and user_role_response.status_code != 409:
            logger.info(user_role_response.text)
            raise KeycloakError("Failed to create the user")

    def join_group(self, user_id: str, group_path: str):
        """Add the user to the group at group_path (e.g. /roles/admins). Already a member is a no-op."""
        group_response = self.admin.group_by_path(group_path)
        if not group_response.ok:
            logger.info(group_response.text)
            raise KeycloakError(f"Group {group_path} does not exist", 400)
        join_response = self.admin.join_group(user_id, group_response.json()["id"])
        if not join_response.ok:
            logger.info(join_response.text)
            raise KeycloakError("Failed to add the user to its group")

    def list_users(self) -> list[dict]:
        """
        Method to return a dictionary representing a Keycloak user
        """
        user_response = self.admin.users()
        if not user_response.ok:
            raise KeycloakError("Failed to fetch the users")

        return user_response.json()

    def get_user(self, username:str) -> dict:
        """
        Method to return a dictionary representing a Keycloak user,
        checks for both username and email
        """
        by_un = self.get_user_by_username(username)
        if by_un:
            return by_un

        by_em = self.get_user_by_email(username)
        if by_em:
            return by_em

        raise KeycloakError("Failed to fetch the created user")

    def get_user_by_username(self, username:str) -> dict:
        """
        Method to return a dictionary representing a Keycloak user
        """
        user_response = self.admin.users(username=username, exact=True)
        if not user_response.ok:
            raise KeycloakError("Failed to fetch the user")

        return user_response.json()[0] if user_response.json() else None

    def get_user_by_email(self, email: str) -> dict:
        """
        Method to return a dictionary representing a Keycloak user,
        using their email
        """
        user_response = self.admin.users(email=email, exact=True)
        if not user_response.ok:
            raise KeycloakError("Failed to fetch the user")

        return user_response.json()[0] if user_response.json() else None

    def get_user_role(self, user_id:str) -> list[str]:
        """
        From a user id, get all of their realm roles
        """
        role_response = self.admin.user_roles(user_id)
        if not role_response.ok:
            raise KeycloakError("Failed to get the user's role")

        return [role["name"] for role in role_response.json()]

    def reset_user_pass(self, user_id:str, username:str, old_pass:str, new_pass:str):
        """
        Simply change the temp password for the user.
        The old_pass will be used to check if a change is needed,
            if that's the case, we'll update the password
        """
        auth_user = self.get_token(username=username, password=old_pass, raise_on_temp_pass=False)

        if not re.match("Account is not fully set up", auth_user.json().get("error_description", "")):
            raise KeycloakAuthenticationError("Incorrect credentials")

        res_pass_resp = self.admin.reset_password(user_id, {
            "type": "password",
            "temporary": False,
            "value": new_pass
        })
        if not self.check_if_keycloak_resp_executable(res_pass_resp):
            logging.error(res_pass_resp.json())
            raise KeycloakError("Could not update the password.")
