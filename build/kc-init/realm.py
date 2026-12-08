"""
The realm setup kc-init runs on every reconcile, on fednode's Keycloak admin client.

One `RealmSetup` per run: it holds the run's admin session, as a client on the node's realm and one on master (the
operator's console account and the bootstrap users live there). Each step is a method; `setup_realm.py` decides which
run on which path.
"""
import json
import logging
import os

from fednode.clients.keycloak.admin import KeycloakAdmin
from fednode.clients.keycloak.session import KeycloakSession

from common import BOOTSTRAP_USER_PREFIX, is_response_good
from migrations import run_migrations
from settings import settings

logger = logging.getLogger('realm_setup')


class RealmSetup:
    def __init__(self, session: KeycloakSession):
        self.realm = KeycloakAdmin(session, settings.keycloak_realm)
        self.master = KeycloakAdmin(session, "master")

    # Steps

    def bootstrap_platform_accounts(self):
        """
        Runs only when authenticated as the bootstrap user: first install, or a credential rotation.

        Everything here either needs master-realm access or is the thing that repairs fn-service, so it
        cannot run under fn-service itself.
        """
        # The operator's Keycloak console account.
        #
        # temporary=True so Keycloak forces a password change at first login, and deliberately NOT
        # reset_password_if_exists: once an operator has set their own password, the platform must never
        # overwrite it.
        master_admin_id = self.create_user(
            self.master,
            settings.keycloak_admin,
            settings.keycloak_admin_password,
            email="admin@federatednode.com",
            temporary=True
        )
        # Mostly to restore Keycloak UI access to the main super admin
        self.assign_realm_roles(self.master, master_admin_id, ["admin", "create-realm"])

        # The platform's service account
        #
        # Scoped to the FederatedNode realm only: it has no master-realm access, so a compromise cannot
        # reach the Keycloak server configuration or any other realm.
        # It holds realm-management's realm-admin directly and no node role (ADR 0036): it manages the
        # realm and never calls nexus-api.
        logger.info(f"Ensuring the {settings.keycloak_service_user} service account")
        service_id = self.create_user(
            self.realm,
            settings.keycloak_service_user,
            settings.keycloak_service_password,
            email="fn-service@federatednode.com",
            first_name="Federated Node",
            last_name="Service",
            reset_password_if_exists=True
        )
        self.assign_client_roles(service_id, "realm-management", ["realm-admin"])

        # Only asserted on this path, i.e. on a first install or a deliberate generation bump.
        self.set_global_client_secret()

    def configure_realm(self):
        """Additive realms.json changes, then anything that must mutate existing configuration."""
        self.partial_import()
        run_migrations(self.realm)
        self.set_token_exchange_for_global_client()

    def ensure_realm_accounts(self):
        """
        Accounts inside the realm, each in the /roles group that carries its node role (ADR 0036). Runs
        under either credential, since fn-service holds realm-admin, and after the realm configuration,
        so the groups exist on a realm that predates them.
        """
        # Create first user, if chosen to do so. Create-only: this is a human's account, so its password
        # must never be reset from the chart.
        if settings.first_user_email:
            self.create_user(
                self.realm, settings.first_user_email, settings.first_user_pass,
                settings.first_user_email, settings.first_user_first_name,
                settings.first_user_last_name, "/roles/nodeadmin"
            )

        # The break-glass superuser (superuserSecret). Create-only, like the first user. No two-factor for
        # now (ADR 0036): nexus-api's /login has no field for the code.
        if settings.superuser_username:
            self.create_user(
                self.realm, settings.superuser_username, settings.superuser_pass,
                f"{settings.superuser_username}@phems.local", "Super", "User", "/roles/superuser"
            )

        # Dagster's account, in /roles/system for the System role (ADR 0036). Still a user with a
        # password: nexus-api only accepts Dagster's token by refreshing it until #686 checks tokens
        # locally, and then it becomes a client with client credentials.
        if settings.dagster_kc_user and settings.dagster_kc_password and settings.dagster_kc_email:
            logger.info(f"Creating system user: {settings.dagster_kc_user}")
            self.create_user(
                self.realm,
                settings.dagster_kc_user,
                settings.dagster_kc_password,
                email=settings.dagster_kc_email,
                first_name="System",
                last_name="Account",
                group="/roles/system",
                # System accounts are platform-owned, so their password must follow kc-secrets on a
                # deliberate rotation rather than being left stale in Keycloak.
                reset_password_if_exists=True
            )
            logger.info(f"System user {settings.dagster_kc_user} created in /roles/system")

        # The nexus operator's account (ADR 0032), in /roles/operator for the Operator role (ADR 0036): it creates
        # global records and projects and manages what it created through that group's grants, nothing else. Its
        # password follows operator-keycloak-creds, like Dagster's.
        if settings.operator_enabled:
            missing = [
                name for name, value in (
                    ("OPERATOR_KC_USER", settings.operator_kc_user),
                    ("OPERATOR_KC_PASSWORD", settings.operator_kc_password),
                    ("OPERATOR_KC_EMAIL", settings.operator_kc_email),
                ) if not value
            ]
            if missing:
                raise RuntimeError(f"The operator is enabled but its account settings are missing: {', '.join(missing)}")
            logger.info(f"Creating the operator user: {settings.operator_kc_user}")
            self.create_user(
                self.realm,
                settings.operator_kc_user,
                settings.operator_kc_password,
                email=settings.operator_kc_email,
                first_name="Nexus",
                last_name="Operator",
                group="/roles/operator",
                reset_password_if_exists=True
            )

        # The nexus operator's user (ADR 0032): in /roles/service, the group that manages the records it
        # creates (ADR 0037). Its password follows operator-keycloak-creds, like Dagster's.
        if settings.operator_kc_user and settings.operator_kc_password and settings.operator_kc_email:
            logger.info("Creating the nexus operator user")
            self.create_user(
                self.realm,
                settings.operator_kc_user,
                settings.operator_kc_password,
                email=settings.operator_kc_email,
                first_name="Nexus",
                last_name="Operator",
                group="/roles/service",
                reset_password_if_exists=True
            )

    def delete_bootstrap_users(self):
        """
        Sweep every bootstrap user rather than only the one this run was configured with.

        The username is generation-scoped (tmpadmin-<n>), so a run that failed part-way through can
        leave an older one behind. Those are privileged master-realm accounts, so leaving them is a
        real security problem, and a leftover matching a future generation would also block
        `kc.sh bootstrap-admin user` and wedge that rotation.

        Queried by prefix -- Keycloak's `username` search is an infix match by default, which is
        exactly what is wanted here (unlike the exact lookups elsewhere).
        """
        logger.info("Deleting temp user")
        response = self.master.users(username=BOOTSTRAP_USER_PREFIX, max=1000)
        is_response_good(response)

        candidates = [
            user for user in response.json()
            if user.get("username", "").startswith(BOOTSTRAP_USER_PREFIX)
        ]
        if not candidates:
            # Only reachable if something else removed them between the login and this call
            logger.info("No bootstrap users present, nothing to delete")
            return

        for user in candidates:
            logger.info(f"Deleting bootstrap user '{user['username']}'")
            is_response_good(self.master.delete_user(user["id"]))

    # Users

    def create_user(
            self,
            admin: KeycloakAdmin,
            username: str,
            password: str,
            email: str = "",
            first_name: str = "Admin",
            last_name: str = "Admin",
            group: str = None,
            reset_password_if_exists: bool = False,
            temporary: bool = False
        ) -> str:
        """
        Given a set of info about the user, create it in the admin client's realm and, if group is set (a
        full path such as /roles/admins), add it to that group, which carries its node role (ADR 0036).
        That takes a second call, so it also runs for a user that already exists.

        reset_password_if_exists controls what happens when the user is already present. Keycloak
        returns 409 and the supplied password is otherwise ignored, so a deliberate credential
        rotation would update Kubernetes but never reach Keycloak. Set it True for accounts whose
        password is owned by the platform and leave it False for accounts a human owns because
        resetting those would silently revert a password they chose.

        temporary marks the password as requiring a change at first login. Used for the `admin` console
        account, so Keycloak prompts the operator to set their own password and the generated one in
        kc-secrets stops being meaningful.
        """
        created = admin.create_user({
            "firstName": first_name,
            "lastName": last_name,
            "email": email,
            "enabled": "true",
            "emailVerified": "true",
            "username": username,
            "credentials": [
                {
                    "type": "password",
                    "temporary": temporary,
                    "value": password
                }
            ]
        })
        is_response_good(created)

        user_id = self.user_id(admin, username)

        if created.status_code == 409 and reset_password_if_exists:
            logger.info(f"User '{username}' already exists, resetting its password")
            self.set_password(admin, user_id, password)

        if group:
            logger.info(f"Adding {username} to {group}")
            self.join_group(user_id, group)

        return user_id

    def user_id(self, admin: KeycloakAdmin, username: str) -> str:
        # exact=true: Keycloak does infix matching by default, so without this a username that is
        # a substring of another user's could resolve to the wrong account.
        response = admin.users(username=username, exact="true")
        is_response_good(response)
        users = response.json()
        if not users:
            logger.error(f"User '{username}' not found")
            exit(1)
        return users[0]["id"]

    def set_password(self, admin: KeycloakAdmin, user_id: str, password: str):
        is_response_good(admin.reset_password(user_id, {"type": "password", "temporary": False, "value": password}))

    def reset_user_password(self, username: str, password: str):
        """
        Reset an existing user's password in the node's realm. Used by the rotation job.

        Unlike a client secret, Keycloak has no dual-password concept, so this takes effect
        immediately and consumers must retry on auth failure after re-reading their credential.
        """
        user_id = self.user_id(self.realm, username)
        logger.info(f"Resetting password for '{username}'")
        self.set_password(self.realm, user_id, password)

    def join_group(self, user_id: str, group_path: str):
        """Add the user to the group at group_path (e.g. /roles/admins). Already a member is a no-op."""
        group = self.realm.group_by_path(group_path)
        is_response_good(group)
        is_response_good(self.realm.join_group(user_id, group.json()["id"]))

    def assign_realm_roles(self, admin: KeycloakAdmin, user_id: str, role_names: list[str]):
        for name in role_names:
            logger.info(f"Getting realms role {name} id")
            # Fetched by name rather than listing every role: /roles is paginated (Keycloak defaults
            # to 100), so a realm with enough roles could return a page without the one wanted.
            role = admin.get_role(name)
            if not role.ok:
                logger.error(f"Role '{name}' not found: {role.status_code}")
                exit(1)
            logger.info("Got role")
            is_response_good(admin.assign_roles(user_id, [{"id": role.json()["id"], "name": name}]))

    def assign_client_roles(self, user_id: str, client_name: str, role_names: list[str]):
        """Give the user the named roles of a client (e.g. realm-management's realm-admin) directly."""
        client_uuid = self.client_uuid(client_name)
        roles = []
        for name in role_names:
            response = self.realm.client_role(client_uuid, name)
            is_response_good(response)
            roles.append(response.json())
        is_response_good(self.realm.assign_client_roles(user_id, client_uuid, roles))

    # Clients

    def client_uuid(self, client_name: str) -> str:
        """Resolve a clientId (e.g. "global") to Keycloak's internal client UUID."""
        response = self.realm.find_clients(client_name)
        is_response_good(response)
        clients = response.json()
        if not clients:
            logger.error(f"Client '{client_name}' not found in realm {settings.keycloak_realm}")
            exit(1)
        return clients[0]["id"]

    def set_global_client_secret(self):
        """
        Push KEYCLOAK_SECRET onto the `global` client.

        GET-modify-PUT rather than a bare PUT, so fields this code does not know about are preserved.
        Idempotent: re-applying an unchanged secret is a no-op.
        """
        if not settings.keycloak_secret:
            logger.warning("KEYCLOAK_SECRET is not set, skipping global client secret sync")
            return

        logger.info("Syncing the global client secret")
        client_uuid = self.client_uuid('global')
        response = self.realm.client(client_uuid)
        is_response_good(response)

        client_properties = response.json()
        if client_properties.get("secret") == settings.keycloak_secret:
            logger.info("Global client secret already up to date")
            return

        client_properties["secret"] = settings.keycloak_secret
        is_response_good(self.realm.update_client(client_uuid, client_properties))
        logger.info("Global client secret updated")

    def rotate_client_secret(self, client_name: str = 'global') -> str:
        """
        Ask Keycloak to generate a new secret for a client, and return it.

        Keycloak generates the value rather than the chart supplying one, because that is what engages
        the client secret rotation policy and keeps the previous secret alive for its grace period. The
        caller is responsible for writing the returned value into Kubernetes.
        """
        client_uuid = self.client_uuid(client_name)
        logger.info(f"Rotating the '{client_name}' client secret")
        response = self.realm.regenerate_client_secret(client_uuid)
        is_response_good(response)
        new_secret = response.json().get("value")
        if not new_secret:
            logger.error("Keycloak did not return a new client secret")
            exit(1)
        return new_secret

    def set_token_exchange_for_global_client(self):
        logger.info("Setting up the token exchange for global client")
        client_id = self.client_uuid('global')
        rm_client_id = self.client_uuid('realm-management')

        logger.info("Enabling the Permissions on the global client")
        client_permission_resp = self.realm.set_client_permissions(client_id, {"enabled": True})
        if not client_permission_resp.ok:
            logger.error(client_permission_resp.text)
            exit(1)

        logger.info("Fetching the token exchange scope")
        client_te_scope_resp = self.realm.scopes(rm_client_id, permission="false", name="token-exchange")
        is_response_good(client_te_scope_resp)
        token_exch_scope = client_te_scope_resp.json()[0]["id"]

        logger.info("Fetching the global resource reference")
        # The global client's resource in the realm-management client
        resource_scope_resp = self.realm.resources(rm_client_id, name=f"client.resource.{client_id}")
        is_response_good(resource_scope_resp)
        resource_id = resource_scope_resp.json()[0]["_id"]

        logger.info("Creating the client policy")
        global_client_policy_resp = self.realm.create_policy(rm_client_id, "/client", {
            "name": "token-exchange-global",
            "logic": "POSITIVE",
            "clients": [client_id]
        })
        if global_client_policy_resp.status_code == 409:
            global_client_policy_resp = self.realm.policies(rm_client_id, "/client", name="token-exchange-global")
        elif not global_client_policy_resp.ok:
            logger.error(global_client_policy_resp.text)
            exit(1)

        if isinstance(global_client_policy_resp.json(), dict):
            global_policy_id = global_client_policy_resp.json()["id"]
        else:
            global_policy_id = global_client_policy_resp.json()[0]["id"]

        logger.info("Updating permissions")
        # The auto-created permission for token-exchange
        token_exch_name = f"token-exchange.permission.client.{client_id}"
        token_exch_permission_resp = self.realm.permissions(rm_client_id, name=token_exch_name)
        if not token_exch_permission_resp.ok:
            logger.error(token_exch_permission_resp.text)
            exit(1)

        token_exch_permission_id = token_exch_permission_resp.json()[0]["id"]

        is_response_good(self.realm.update_permission(rm_client_id, token_exch_permission_id, {
            "name": token_exch_name,
            "logic": "POSITIVE",
            "decisionStrategy": "UNANIMOUS",
            "resources": [resource_id],
            "policies": [global_policy_id],
            "scopes": [token_exch_scope]
        }))

    # realms.json convergence
    #
    # realms.json is only ever applied by `kc.sh start --import-realm`, which SKIPS a realm that
    # already exists (Keycloak logs "Strategy: IGNORE_EXISTING"). Two complementary mechanisms make
    # it converge:
    #
    #   partial_import()  -- additive. New top-level roles, groups, clients and identity providers in
    #                        realms.json land automatically, with no code change.
    #   run_migrations()  -- the baseline realm settings realms.json does not carry (migrations package).
    #
    # `ifResourceExists: SKIP` is what protects operator-made configuration (an external IdP added
    # through the console, extra clients, realm settings) from being reverted on every upgrade. It is
    # never OVERWRITE.

    def partial_import(self, realm_file: str = "/realm-config/realms.json"):
        """
        Apply additive realms.json changes to an existing realm.

        ifResourceExists=SKIP: existing resources are left exactly as they are, and anything not
        mentioned in realms.json is never touched. That is what makes it safe to run on every
        invocation without reverting configuration an operator made through the console.

        Note what this does NOT reach: the `global` client already exists, so SKIP skips it wholesale,
        along with everything inside it.
        """
        if not os.path.exists(realm_file):
            logger.info(f"{realm_file} not mounted, skipping partial import")
            return

        with open(realm_file, encoding="utf-8") as handle:
            realm_definition = json.loads(_substitute_placeholders(handle.read()))

        # Only the collections partialImport accepts. Realm-level settings are deliberately excluded:
        # replaying those on every run would revert operator changes to session lifetimes, login
        # theme, brute-force detection and -- the one that breaks external IdP setups --
        # firstBrokerLoginFlow.
        payload = {"ifResourceExists": "SKIP"}
        for collection in ("roles", "groups", "clients", "identityProviders"):
            if realm_definition.get(collection):
                payload[collection] = realm_definition[collection]

        if len(payload) == 1:
            logger.info("Nothing to partial-import")
            return

        logger.info(f"Applying partial import for: {', '.join(k for k in payload if k != 'ifResourceExists')}")
        response = self.realm.partial_import(payload)
        is_response_good(response)
        if response.ok:
            result = response.json()
            logger.info(
                f"Partial import: {result.get('added', 0)} added, "
                f"{result.get('skipped', 0)} skipped, {result.get('overwritten', 0)} overwritten"
            )


def _substitute_placeholders(raw: str) -> str:
    """
    realms.json carries ${KEYCLOAK_REALM}, ${KEYCLOAK_SECRET}, ${KEYCLOAK_TOKEN_LIFE} and ${KEYCLOAK_HOSTNAME}.
    Keycloak substitutes those itself when importing the file at startup, but the admin REST API
    does not, so it has to be done here before POSTing.
    """
    replacements = {
        "${KEYCLOAK_REALM}": settings.keycloak_realm,
        "${KEYCLOAK_SECRET}": settings.keycloak_secret,
        "${KEYCLOAK_TOKEN_LIFE}": os.getenv("KEYCLOAK_TOKEN_LIFE", "2592000"),
        "${KEYCLOAK_HOSTNAME}": os.getenv("KEYCLOAK_HOSTNAME", ""),
    }
    for placeholder, value in replacements.items():
        raw = raw.replace(placeholder, value)
    return raw
