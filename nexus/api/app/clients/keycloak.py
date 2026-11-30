"""
The API's Keycloak client: the address, service account and credential readers from the environment and the mounted
kc-secrets, passed to fednode's `Keycloak` (ADR 0039) with this API's 401 and 403 errors.
"""
import os

from fednode.clients.keycloak.client import Keycloak as KeycloakClient
from fednode.clients.keycloak.client import KeycloakConfig
from fednode.clients.kubernetes.mounted import MountedSecret

from app.helpers.exceptions import AuthenticationError, UnauthorizedError

KEYCLOAK_NAMESPACE = os.getenv("KEYCLOAK_NAMESPACE")
KEYCLOAK_URL = os.getenv("KEYCLOAK_URL", f"http://keycloak.{KEYCLOAK_NAMESPACE}.svc.cluster.local")
REALM = os.getenv("KEYCLOAK_REALM", "FederatedNode")
KEYCLOAK_CLIENT = os.getenv("KEYCLOAK_CLIENT", "global")
# `admin` is the operator's Keycloak console account. It is kept here only so the user list can
# filter it out -- nothing authenticates as it. Its password is operator-owned and may change at
# any time, so relying on it would make the backend break whenever an operator rotated it.
KEYCLOAK_ADMIN = os.getenv("KEYCLOAK_ADMIN")
# The platform's service account. Holds Super Administrator in the FederatedNode realm, which is
# exactly what the `admin` realm user used to hold, so the permissions are unchanged.
KEYCLOAK_SERVICE_USER = os.getenv("KEYCLOAK_SERVICE_USER", "fn-service")

# kc-secrets is mounted as a directory (see the chart's kcSecretsMountPath helper) rather than
# injected via envFrom, so that a credential rotation reaches this process without a restart.
KC_SECRETS_PATH = os.getenv("KC_SECRETS_PATH", "/etc/secrets/kc")


def read_secret(name: str, default: str = "") -> str:
    """
    Read a credential, preferring the mounted file over the environment.

    Kubernetes refreshes a mounted secret within roughly two minutes, and only when it is mounted as
    a directory; a `subPath` mount is never updated. Reads are from tmpfs, so doing this per call is
    cheap.

    Falls back to the environment so local runs and docker-compose, which have no mount, keep
    working unchanged.
    """
    return MountedSecret(KC_SECRETS_PATH).read(name, default)


def keycloak_secret() -> str:
    """The `global` client secret."""
    return read_secret("KEYCLOAK_SECRET")


def keycloak_service_password() -> str:
    return read_secret("KEYCLOAK_SERVICE_PASSWORD")


# How long a service-account token may be reused, in seconds. 0 disables caching.
#
# Without this, every Keycloak() instantiation performs a fresh password grant, and a single request
# builds several Keycloak objects -- so a brief authentication outage during a credential rotation
# turns into a total outage rather than a few failed calls. Defaults to off so the existing test
# suite, which mocks the token endpoint per test, is unaffected; the chart enables it in production.
TOKEN_CACHE_TTL = int(os.getenv("KEYCLOAK_TOKEN_CACHE_TTL", "0"))

# How many times to retry a service-account login before giving up, and how long to wait between
# attempts. Passwords have no dual-credential grace period in Keycloak (unlike client secrets), so
# during a rotation there is a brief cutover where the credential on disk and the one Keycloak holds
# disagree. Re-reading and retrying rides over the instant of changeover.
SERVICE_LOGIN_ATTEMPTS = int(os.getenv("KEYCLOAK_SERVICE_LOGIN_ATTEMPTS", "3"))
SERVICE_LOGIN_BACKOFF = float(os.getenv("KEYCLOAK_SERVICE_LOGIN_BACKOFF", "1.5"))


KEYCLOAK_CONFIG = KeycloakConfig(
    url=KEYCLOAK_URL,
    realm=REALM,
    client=KEYCLOAK_CLIENT,
    service_user=KEYCLOAK_SERVICE_USER,
    client_secret=keycloak_secret,
    service_password=keycloak_service_password,
    authentication_error=AuthenticationError,
    unauthorized_error=UnauthorizedError,
    token_cache_ttl=TOKEN_CACHE_TTL,
    service_login_attempts=SERVICE_LOGIN_ATTEMPTS,
    service_login_backoff=SERVICE_LOGIN_BACKOFF,
)


class Keycloak(KeycloakClient):
    """fednode's Keycloak rules with this API's config. Tests patch its methods by the importing module's name."""
    def __init__(self, client='global') -> None:
        super().__init__(KEYCLOAK_CONFIG, client)
