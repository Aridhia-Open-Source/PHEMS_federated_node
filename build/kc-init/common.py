import logging
import time

from requests import Response

from fednode.clients.keycloak.login import KeycloakLogin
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


def login(kc_url: str, kc_user: str, kc_pass: str, realm: str = "master",
          expected_to_fail: bool = False) -> str:
    """
    Common login function. Returns the access_token, or None on failure.

    The realm is a parameter because the platform's service account (fn-service) lives in the
    FederatedNode realm, not master. Authenticating there gives it admin-API access scoped to that
    one realm, which is the whole point: it never needs master-realm privileges, so a compromise
    cannot reach the Keycloak server configuration or any other realm.
    """
    logger.info(f"Logging in as '{kc_user}' against the {realm} realm...")
    response = KeycloakLogin(kc_url, realm).password_grant('admin-cli', kc_user, kc_pass)
    if not response.ok:
        if expected_to_fail:
            # A failure here is a normal, expected outcome (see authenticate): on a first install
            # the service account does not exist yet, and after a credential rotation its stored
            # password no longer matches. Logging it as an error would send operators chasing a
            # non-problem.
            logger.info(f"Could not log in as '{kc_user}' ({response.status_code})")
        elif kc_user == settings.kc_bootstrap_admin_username:
            logger.error("Error while logging in with bootstrap user. Most likely due to the keycloak pods not having " \
            "created one yet as part of init containers. This daemonset will retry. " \
            "If you can't login still, restart the keycloak statefulset")
        else:
            logger.error(response.json())
        return

    logger.info("Successful")
    return response.json()["access_token"]
