"""
The account a service holds on one Keycloak realm, as a session (ADR 0039).

`login` is the Keycloak grant for the account: the password grant of a user, or the client credentials of a client when
no user is given. The token, its refresh and the retry of a request the token was refused for (a 401, and only a 401)
are `BaseSession`'s. Every answer comes back whatever its status, so what a refusal means is the caller's rule
(ADR 0021); only a refused login is an error, a `KeycloakAuthenticationError`.
"""
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from requests import Response

from fednode.clients.keycloak import KeycloakAuthenticationError
from fednode.http import DEFAULT_TIMEOUT, BaseSession, RetryAdapter

logger = logging.getLogger("keycloak_session")
logger.setLevel(logging.INFO)

class KeycloakSession(BaseSession):
    """
    One account's session on one realm. `username` and `password` are a user's; without a username the session signs in
    as the client (`client_secret` is then required). Credentials are readers, called on every login, so a rotated
    secret is picked up without a restart. A public client (admin-cli) has no secret.

    A service keeps one session per account for its lifetime: the token is shared by every request and every thread,
    and replaced once when Keycloak refuses it. `login_attempts` retries a refused login `login_backoff` seconds
    apart: Keycloak has no dual-password concept, so unlike the client secret there is no grace period to fall back
    on, and retrying across the cutover instant is the only mitigation available.
    """

    auth_status_codes = frozenset({401})
    default_raise_for_status = False
    keep_cookies = False

    def __init__(
        self,
        base_url: str,
        realm: str,
        client_id: str,
        username: str | None = None,
        password: Callable[[], str] | None = None,
        client_secret: Callable[[], str] | None = None,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        login_attempts: int = 1,
        login_backoff: float = 0.0,
    ):
        super().__init__(RetryAdapter(base_url=base_url.rstrip("/"), timeout=timeout))
        self.realm = realm
        self.client_id = client_id
        self.username = username
        self._password = password
        self._client_secret = client_secret
        self._login_attempts = login_attempts
        self._login_backoff = login_backoff

    @property
    def token_path(self) -> str:
        return f"/realms/{self.realm}/protocol/openid-connect/token"

    def _credentials(self) -> tuple[str | None, str | None]:
        return (
            self._password() if self._password else None,
            self._client_secret() if self._client_secret else None,
        )

    def grant(self) -> Response:
        """The account's grant, as the token endpoint answered it: a refused login is an answer, not an error."""
        password, secret = self._credentials()
        data = {"client_id": self.client_id}
        if self.username is None:
            data["grant_type"] = "client_credentials"
        else:
            data.update({"grant_type": "password", "username": self.username, "password": password})
        if secret is not None:
            data["client_secret"] = secret
        logger.info("%s) get_token", self.client_id)
        return self.request("POST", self.token_path, data=data, authenticated=False)

    def login(self) -> tuple[str, datetime]:
        """The account's access token and when it expires, or the KeycloakAuthenticationError a refused login means."""
        last_error = None
        for attempt in range(1, self._login_attempts + 1):
            try:
                # The credentials are read again per attempt, so a retry picks up a value just synced into the pod
                now = datetime.now(tz=timezone.utc)
                body = self.token_body(self.grant())
                return body["access_token"], now + timedelta(seconds=body["expires_in"])
            except KeycloakAuthenticationError as exc:
                last_error = exc
                if attempt < self._login_attempts:
                    logger.warning(
                        "Login failed (attempt %s/%s). Retrying in %ss -- a credential rotation may be in progress.",
                        attempt, self._login_attempts, self._login_backoff
                    )
                    time.sleep(self._login_backoff)
        raise last_error

    @staticmethod
    def token_body(response: Response) -> dict:
        """The body of a token endpoint answer, or the KeycloakAuthenticationError a refusal means."""
        if not response.ok:
            logger.info(response.text)
            if re.match("Account is not fully set up", response.json().get("error_description", "")):
                raise KeycloakAuthenticationError("Temporary password must be changed before logging in")
            raise KeycloakAuthenticationError("Failed to login")
        return response.json()

    @classmethod
    def token_from(cls, response: Response, token_type: str) -> str:
        """`token_type` of a token endpoint answer: `access_token` or `refresh_token`."""
        return cls.token_body(response)[token_type]
