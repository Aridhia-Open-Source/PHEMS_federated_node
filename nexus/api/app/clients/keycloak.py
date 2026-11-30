"""
The API's Keycloak client: the address, service account and credential readers from the settings and the mounted
kc-secrets, passed to fednode's `Keycloak` (ADR 0039) with this API's 401 error.
"""
from pathlib import Path

from fednode.clients.keycloak import KeycloakError
from fednode.clients.keycloak import client as keycloak_client
from fednode.clients.keycloak.client import Keycloak as KeycloakClient
from fednode.clients.keycloak.client import KeycloakConfig

from app.helpers.exceptions import AuthenticationError
from app.settings import settings

KEYCLOAK_URL = settings.services.keycloak.url
REALM = settings.services.keycloak.realm
KEYCLOAK_CLIENT = settings.services.keycloak.client
# `admin` is the operator's Keycloak console account. It is kept here only so the user list can
# filter it out -- nothing authenticates as it. Its password is operator-owned and may change at
# any time, so relying on it would make the backend break whenever an operator rotated it.
KEYCLOAK_ADMIN = settings.services.keycloak.admin
# The platform's service account. Holds realm-management's realm-admin in the node's realm and no
# node role (ADR 0036): it manages Keycloak users and groups and never calls nexus-api.
KEYCLOAK_SERVICE_USER = settings.services.keycloak.service_user


def read_secret(name: str, fallback: str | None) -> str:
    """
    Read a credential, preferring the mounted file over the environment.

    kc-secrets is mounted as a directory (see the chart's kcSecretsMountPath helper) rather than injected via envFrom,
    so that a credential rotation reaches this process without a restart.

    Kubernetes refreshes a mounted secret within roughly two minutes, and only when it is mounted as
    a directory; a `subPath` mount is never updated. Reads are from tmpfs, so doing this per call is
    cheap.

    Local runs may supply a fallback; a missing credential or an unreadable file is an error.
    """
    path = Path(settings.services.keycloak.secrets_path) / name
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        if fallback is None:
            raise KeycloakError(f"Credential {name} is neither mounted at {path} nor set in the environment") from None
        return fallback


def keycloak_secret() -> str:
    """The `global` client secret."""
    return read_secret("KEYCLOAK_SECRET", settings.services.keycloak.secret)


def keycloak_service_password() -> str:
    return read_secret("KEYCLOAK_SERVICE_PASSWORD", settings.services.keycloak.service_password)


# How long a service-account token may be reused, in seconds. 0 disables caching.
#
# Without this, every Keycloak() instantiation performs a fresh password grant, and a single request
# builds several Keycloak objects -- so a brief authentication outage during a credential rotation
# turns into a total outage rather than a few failed calls. Defaults to off so the existing test
# suite, which mocks the token endpoint per test, is unaffected; the chart enables it in production.
TOKEN_CACHE_TTL = settings.services.keycloak.token_cache_ttl

# How many times to retry a service-account login before giving up, and how long to wait between
# attempts. Passwords have no dual-credential grace period in Keycloak (unlike client secrets), so
# during a rotation there is a brief cutover where the credential on disk and the one Keycloak holds
# disagree. Re-reading and retrying rides over the instant of changeover.
SERVICE_LOGIN_ATTEMPTS = settings.services.keycloak.login_attempts
SERVICE_LOGIN_BACKOFF = settings.services.keycloak.login_backoff


KEYCLOAK_CONFIG = KeycloakConfig(
    url=KEYCLOAK_URL,
    realm=REALM,
    client=KEYCLOAK_CLIENT,
    service_user=KEYCLOAK_SERVICE_USER,
    client_secret=keycloak_secret,
    service_password=keycloak_service_password,
    authentication_error=AuthenticationError,
    token_cache_ttl=TOKEN_CACHE_TTL,
    service_login_attempts=SERVICE_LOGIN_ATTEMPTS,
    service_login_backoff=SERVICE_LOGIN_BACKOFF,
)


class Keycloak(KeycloakClient):
    """fednode's Keycloak rules with this API's config. Tests patch its methods by the importing module's name."""
    def __init__(self, client='global') -> None:
        super().__init__(KEYCLOAK_CONFIG, client)


def user_tokens(**grant) -> dict:
    """A password or refresh_token grant for the global client, without the admin calls Keycloak() makes."""
    return keycloak_client.user_tokens(KEYCLOAK_CONFIG, **grant)
