## This file should just include a keycloak method that cleans up
# users, clients and other permissions. We could simply mock all calls
# but this way we can also test keycloak's configuration
from fednode.clients.keycloak.client import Keycloak, service_session

from app.clients.keycloak import get_keycloak
from app.settings import settings

KEYCLOAK_URL = settings.services.keycloak.url
REALM = settings.services.keycloak.realm
KEYCLOAK_SERVICE_USER = settings.services.keycloak.service_user

# The Keycloak URLs the tests mock, written out so they check the paths the shared client builds (fednode)
ADMIN = f"{KEYCLOAK_URL}/admin/realms/{REALM}"
URLS = {
    "get_token": f"{KEYCLOAK_URL}/realms/{REALM}/protocol/openid-connect/token",
    "validate": f"{KEYCLOAK_URL}/realms/{REALM}/protocol/openid-connect/token/introspect",
    "client": f"{ADMIN}/clients",
    "client_secret": f"{ADMIN}/clients/%s/client-secret",
    "client_exchange": f"{ADMIN}/clients/%s/management/permissions",
    "client_auth": f"{ADMIN}/clients/%s/authz/resource-server",
    "roles": f"{ADMIN}/roles",
    "policies": f"{ADMIN}/clients/%s/authz/resource-server/policy",
    "scopes": f"{ADMIN}/clients/%s/authz/resource-server/scope",
    "resource": f"{ADMIN}/clients/%s/authz/resource-server/resource",
    "permission": f"{ADMIN}/clients/%s/authz/resource-server/permission/scope",
    "user": f"{ADMIN}/users",
    "user_role": f"{ADMIN}/users/%s/role-mappings/realm",
    "group_by_path": f"{ADMIN}/group-by-path/%s",
    "user_group": f"{ADMIN}/users/%s/groups/%s",
    "user_reset": f"{ADMIN}/users/%s/reset-password",
}


def new_keycloak() -> Keycloak:
    """
    The platform's Keycloak on a service session of its own, built as the API builds its own: signed out, so the test
    mocks the login. The API's session (app.clients.keycloak.SERVICE_SESSION) keeps its token for the process.
    """
    return Keycloak(service_session(settings.services.keycloak))


PROTECTED_USERNAMES = {"admin", KEYCLOAK_SERVICE_USER}

def clean_kc():
    """
    Removes all users except the platform's own accounts
    """
    admin = get_keycloak().admin
    for user in admin.users().json():
        if user["username"] not in PROTECTED_USERNAMES:
            admin.delete_user(user["id"])
