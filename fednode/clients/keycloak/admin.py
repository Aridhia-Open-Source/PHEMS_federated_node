"""
The admin REST API of one Keycloak realm, on the session of an admin account.

Every call returns the response whatever its status: which statuses are fine (a 409 on create is "exists already") and
what a refusal means are the caller's rules (ADR 0021). The session sends the token and signs in again on a 401. A
timeout or a connection failure is a ClientTimeout or a ClientError. A client is `client_uuid` (Keycloak's id), never
its `clientId` name, except in `find_clients`.
"""

from requests import Response

from fednode.clients.keycloak.session import KeycloakSession

RESOURCE_SERVER = "authz/resource-server"


class KeycloakAdmin:
    def __init__(self, session: KeycloakSession, realm: str):
        self._session = session
        self._realm = realm

    def request(self, method: str, path: str, **kwargs) -> Response:
        # The realm itself is path "", so it has no trailing slash
        return self._session.request(method, f"/admin/realms/{self._realm}{path}", **kwargs)

    def get(self, path: str, **kwargs) -> Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> Response:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs) -> Response:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs) -> Response:
        return self.request("DELETE", path, **kwargs)

    # The realm
    def realm(self) -> Response:
        return self.get("")

    def update_realm(self, body: dict) -> Response:
        """A PUT of the whole representation: pass one read with `realm` and changed, or unknown fields are dropped."""
        return self.put("", json=body)

    def partial_import(self, body: dict) -> Response:
        return self.post("/partialImport", json=body)

    def user_profile(self) -> Response:
        return self.get("/users/profile")

    def update_user_profile(self, body: dict) -> Response:
        return self.put("/users/profile", json=body)

    # Client policies. Each PUT replaces the whole list.
    def client_profiles(self) -> Response:
        return self.get("/client-policies/profiles")

    def update_client_profiles(self, body: dict) -> Response:
        return self.put("/client-policies/profiles", json=body)

    def client_policies(self) -> Response:
        return self.get("/client-policies/policies")

    def update_client_policies(self, body: dict) -> Response:
        return self.put("/client-policies/policies", json=body)

    # Clients
    def find_clients(self, client_id: str) -> Response:
        return self.get("/clients", params={"clientId": client_id})

    def create_client(self, body: dict) -> Response:
        return self.post("/clients", json=body)

    def client(self, client_uuid: str) -> Response:
        return self.get(f"/clients/{client_uuid}")

    def update_client(self, client_uuid: str, body: dict) -> Response:
        return self.put(f"/clients/{client_uuid}", json=body)

    def client_secret(self, client_uuid: str) -> Response:
        return self.get(f"/clients/{client_uuid}/client-secret")

    def regenerate_client_secret(self, client_uuid: str) -> Response:
        """Keycloak generates the new secret, so the client secret rotation policy keeps the old one for its grace."""
        return self.post(f"/clients/{client_uuid}/client-secret")

    def client_role(self, client_uuid: str, name: str) -> Response:
        return self.get(f"/clients/{client_uuid}/roles/{name}")

    def set_client_permissions(self, client_uuid: str, body: dict) -> Response:
        """Turns the client's management permissions (token exchange) on or off."""
        return self.put(f"/clients/{client_uuid}/management/permissions", json=body)

    def update_resource_server(self, client_uuid: str, body: dict) -> Response:
        return self.put(f"/clients/{client_uuid}/{RESOURCE_SERVER}", json=body)

    # Realm roles
    def get_role(self, name: str) -> Response:
        return self.get(f"/roles/{name}")

    # Groups
    def group_by_path(self, path: str) -> Response:
        """`path` as Keycloak shows it, e.g. /roles/admins."""
        return self.get(f"/group-by-path/{path.lstrip('/')}")

    # Authorization services of a client. `policy_type` is a suffix, "/user" or "/time".
    def policies(self, client_uuid: str, policy_type: str = "", **params) -> Response:
        return self.get(f"/clients/{client_uuid}/{RESOURCE_SERVER}/policy{policy_type}", params=params)

    def create_policy(self, client_uuid: str, policy_type: str, body: dict) -> Response:
        return self.post(f"/clients/{client_uuid}/{RESOURCE_SERVER}/policy{policy_type}", json=body)

    def update_policy(self, client_uuid: str, policy_id: str, body: dict) -> Response:
        return self.put(f"/clients/{client_uuid}/{RESOURCE_SERVER}/policy/{policy_id}", json=body)

    def scopes(self, client_uuid: str, **params) -> Response:
        return self.get(f"/clients/{client_uuid}/{RESOURCE_SERVER}/scope", params=params)

    def create_scope(self, client_uuid: str, body: dict) -> Response:
        return self.post(f"/clients/{client_uuid}/{RESOURCE_SERVER}/scope", json=body)

    def resources(self, client_uuid: str, **params) -> Response:
        return self.get(f"/clients/{client_uuid}/{RESOURCE_SERVER}/resource", params=params)

    def create_resource(self, client_uuid: str, body: dict) -> Response:
        return self.post(f"/clients/{client_uuid}/{RESOURCE_SERVER}/resource", json=body)

    def update_resource(self, client_uuid: str, resource_id: str, body: dict) -> Response:
        return self.put(f"/clients/{client_uuid}/{RESOURCE_SERVER}/resource/{resource_id}", json=body)

    def permissions(self, client_uuid: str, **params) -> Response:
        return self.get(f"/clients/{client_uuid}/{RESOURCE_SERVER}/permission/scope", params=params)

    def create_permission(self, client_uuid: str, body: dict) -> Response:
        return self.post(f"/clients/{client_uuid}/{RESOURCE_SERVER}/permission/scope", json=body)

    def update_permission(self, client_uuid: str, permission_id: str, body: dict) -> Response:
        return self.put(f"/clients/{client_uuid}/{RESOURCE_SERVER}/permission/scope/{permission_id}", json=body)

    # Users
    def users(self, **params) -> Response:
        return self.get("/users", params=params)

    def create_user(self, body: dict) -> Response:
        return self.post("/users", json=body)

    def user_roles(self, user_id: str) -> Response:
        return self.get(f"/users/{user_id}/role-mappings/realm")

    def assign_roles(self, user_id: str, roles: list[dict]) -> Response:
        return self.post(f"/users/{user_id}/role-mappings/realm", json=roles)

    def reset_password(self, user_id: str, body: dict) -> Response:
        return self.put(f"/users/{user_id}/reset-password", json=body)

    def delete_user(self, user_id: str) -> Response:
        return self.delete(f"/users/{user_id}")

    def join_group(self, user_id: str, group_id: str) -> Response:
        return self.put(f"/users/{user_id}/groups/{group_id}")

    def assign_client_roles(self, user_id: str, client_uuid: str, roles: list[dict]) -> Response:
        return self.post(f"/users/{user_id}/role-mappings/clients/{client_uuid}", json=roles)
