# keycloak-realm-init: sets the realm up at startup and again whenever every Keycloak pod is ready.
# The steps are RealmSetup's (realm.py); this decides which credential runs them and which run.

import os
import logging
from fednode.http import ClientError

from kubernetes import config
from kubernetes.watch import Watch
from kubernetes.client.exceptions import ApiException

from fednode.clients.keycloak import KeycloakAuthenticationError
from fednode.clients.keycloak.session import KeycloakSession
from fednode.clients.kubernetes.client import KubernetesClient

from common import admin_session, health_check
from realm import RealmSetup
from settings import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger('realm_init')


def init_k8s():
    if os.getenv('KUBERNETES_SERVICE_HOST'):
        return KubernetesClient(in_cluster=True)
    elif os.path.exists(config.KUBE_CONFIG_DEFAULT_LOCATION):
        return KubernetesClient(in_cluster=False)
    else:
        setup_keycloak()
        exit(0)


def authenticate() -> tuple[KeycloakSession, bool]:
    """
    Get a signed-in admin session, returning (session, used_bootstrap); exits when neither account can sign in.

    Order matters. The durable service account is tried FIRST, and this is the change that makes
    realm migrations work at all.

    """
    if settings.keycloak_service_password:
        logger.info(f"Logging in as '{settings.keycloak_service_user}' against the {settings.keycloak_realm} realm...")
        session = admin_session(
            settings.keycloak_realm, settings.keycloak_service_user, lambda: settings.keycloak_service_password
        )
        try:
            session.refresh_tokens()
            return session, False
        except KeycloakAuthenticationError:
            # Expected on a first install (the account does not exist yet) and immediately after a
            # credential rotation (its stored password is now stale), so it must not log as an error.
            logger.info("Service account unavailable, falling back to the bootstrap user")

    # The bootstrap user is a master-realm admin, so it can do the things fn-service deliberately
    # cannot: create the master admin account and repair fn-service's own password.
    session = bootstrap_session()
    try:
        session.refresh_tokens()
    except KeycloakAuthenticationError:
        logger.error(
            "Could not authenticate with either the service account or the bootstrap user. "
            "The bootstrap user only exists just after a Keycloak pod start, so if the service "
            "account's password no longer matches Keycloak, recover with: "
            "kubectl rollout restart statefulset/keycloak -n %s",
            settings.keycloak_namespace or "<keycloak namespace>"
        )
        exit(1)
    return session, True


def bootstrap_session() -> KeycloakSession:
    return admin_session(
        "master", settings.kc_bootstrap_admin_username, lambda: settings.kc_bootstrap_admin_password
    )

    # The nexus operator's user (ADR 0032): Administrator, not System, so it may change node config
    # but not call the system-only routes. Its password follows operator-keycloak-creds, like Dagster's.
    if settings.operator_kc_user and settings.operator_kc_password and settings.operator_kc_email:
        logger.info("Creating the nexus operator user")
        create_user(
            settings.operator_kc_user,
            settings.operator_kc_password,
            email=settings.operator_kc_email,
            first_name="Nexus",
            last_name="Operator",
            role_name="Administrator",
            admin_token=admin_token,
            reset_password_if_exists=True
        )


def sweep_bootstrap_users():
    """
    Delete the bootstrap admin, whether this run authenticated as it or not.

    Keycloak recreates the KC_BOOTSTRAP_ADMIN_* account on every start where it is absent, so
    the one deleted at install comes back the first time the pod restarts. The reconcile that
    follows authenticates as fn-service, which is scoped to the FederatedNode realm and so
    cannot delete a master-realm user - left alone, the account survives indefinitely as a full
    master admin whose password is readable from the kc-secrets Secret.

    Hence a login of its own rather than reusing the run's session: it is the only credential that
    can do this, and on the fn-service path we do not have it. Failure means no bootstrap user
    exists, which is the steady state and the outcome being aimed at anyway.
    """
    session = bootstrap_session()
    try:
        session.refresh_tokens()
    except KeycloakAuthenticationError:
        logger.info("No bootstrap user to clean up")
        return

    logger.info("Bootstrap user recreated by a Keycloak restart, cleaning it up")
    RealmSetup(session).delete_bootstrap_users()


def setup_keycloak():
    logger.info("Setting up Keycloak")

    session, used_bootstrap = authenticate()
    realm = RealmSetup(session)
    if used_bootstrap:
        realm.bootstrap_platform_accounts()

    if settings.manage_realm:
        realm.configure_realm()
    else:
        logger.info("keycloak.manageRealm is false, skipping realm configuration")

    realm.ensure_realm_accounts()

    # Always last: on the bootstrap path this deletes the credential the run authenticated with.
    sweep_bootstrap_users()

    logger.info("Done!")


v1 = init_k8s()
logger.info("Running realm setup at startup")
health_check()
setup_keycloak()


while True:
    watcher = Watch()
    for kc_pod in watcher.stream(
        v1.list_namespaced_pod,
        settings.keycloak_namespace,
        label_selector="app=keycloak"
    ):
        try:
            # Double check the pods, as the ready replicas do include the terminating ones
            pods = v1.list_namespaced_pod(
                settings.keycloak_namespace,
                label_selector="app=keycloak"
            )
            readiness = []
            # Ready state is not reliable, we will check all of the replicas and
            # make sure they are ready
            for pod in pods.items:
                readiness += [condi for condi in pod.status.conditions if condi.type == "Ready" and condi.status == "True"]

            if len(readiness) < settings.kc_replicas:
                logger.info("One of the expected replicas is being terminated. Waiting..")
                continue

            logging.info("All pods ready! Performing health check")
            health_check()
            logging.info("Setting up credentials")
            setup_keycloak()

        except (ApiException, ClientError) as e:
            logger.error(e)
