"""
The API's Keycloak service account, on one session for the life of the process: its token is shared by every request,
and replaced once when Keycloak refuses it. A user's own login (`user_tokens`, a password reset) gets a session of its
own for the call. Everything else is fednode's (ADR 0039).
"""
from fednode.clients.keycloak.client import Keycloak, service_session

from app.settings import settings

SERVICE_SESSION = service_session(settings.services.keycloak)


def get_keycloak() -> Keycloak:
    """The platform's Keycloak rules, on the service account's session."""
    return Keycloak(SERVICE_SESSION)
