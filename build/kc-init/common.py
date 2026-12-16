import logging
import time
from collections.abc import Callable

from requests import Response

from fednode.clients.keycloak.login import KeycloakLogin
from fednode.clients.keycloak.session import KeycloakSession
from fednode.http import ClientError
from settings import settings

logger = logging.getLogger('realm_common')
logger.setLevel(logging.INFO)

# Bootstrap admin usernames are generation-scoped (tmpadmin-1, tmpadmin-2, ...) so that a rotation
# always asks Keycloak for a username that cannot already exist. See keycloak-configmap.yaml.
BOOTSTRAP_USER_PREFIX = "tmpadmin"


def health_check():
    """
    Checks Keycloak's pod ready state, as the normal health_check
    is not enough, and 1+ replicas can reset progress.
    """
    logger.info("Checking on keycloak's pod's ready state")

    for i in range(1, settings.max_retries + 1):
        logger.info(f"Health check {i}/{settings.max_retries}")
        try:
            if KeycloakLogin(settings.keycloak_url, "master").realm_info().ok:
                logger.info("Keycloak is alive")
                return
        except ClientError:
            pass

        logger.info("Retrying status in 10 seconds")
        time.sleep(10)

    logger.error("Max retries reached. Keycloak pods not ready")
    exit(1)


def is_response_good(response:Response) -> None:
    if not response.ok and response.status_code != 409:
        logger.error(f"{response.status_code} - {response.text}")
        exit(1)


def admin_session(realm: str, user: str, password: Callable[[], str]) -> KeycloakSession:
    """
    The admin-cli session of `user` on `realm`, one login attempt, no retry. `password` is a reader, so a rotated
    credential is read at the next login.

    The realm is a parameter because the platform's service account (fn-service) lives in the FederatedNode realm,
    not master. Authenticating there gives it admin-API access scoped to that one realm, which is the whole point: it
    never needs master-realm privileges, so a compromise cannot reach the Keycloak server configuration or any other
    realm.
    """
    return KeycloakSession(settings.keycloak_url, realm, "admin-cli", user, password)
