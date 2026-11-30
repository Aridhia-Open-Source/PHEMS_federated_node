"""
The outbound HTTP layer every federated node service uses (ADR 0039).

A default (connect, read) timeout a service or a call can override; only a 429 is retried, for every method, and a
read timeout never is; a timeout or a connection failure is a `ClientTimeout` or a `ClientError`, never a raw
`requests` exception. A status error still raises `requests.HTTPError`, for callers that read the status.
"""

import logging
import threading
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.cookiejar import DefaultCookiePolicy

from urllib3.util import Retry
import requests
from requests import Session
from requests.adapters import HTTPAdapter

from fednode.tokens import MemoryTokenStore, TokenStore

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = (3, 10)


class ClientError(Exception):
    """A service this one calls could not be reached, or answered with an error of its own."""


class ClientTimeout(ClientError):
    """A service this one calls did not answer in time."""


@contextmanager
def transport_errors():
    """A timeout or a connection failure in the block is a ClientTimeout or a ClientError. A status error is not."""
    try:
        yield
    except requests.HTTPError:
        raise
    except requests.Timeout as err:
        raise ClientTimeout(f"The service did not answer in time: {err}") from err
    except requests.RequestException as err:
        raise ClientError(f"The service is unreachable: {type(err).__name__}") from err


class HttpClient:
    """Basic HTTP client with bearer token auth."""
    auth_type: str = "bearer"

    SUPPORTED_AUTH_TYPES = ["bearer"]

    def __init__(self, base_uri: str, token: str = "", session=None, timeout: tuple[float, float] = DEFAULT_TIMEOUT):
        self._base_uri = base_uri.rstrip("/")
        self._session = session or self.new_session()
        self._timeout = timeout
        self._token = token
        self.setup_auth()

    @staticmethod
    def new_session(keep_cookies: bool = False) -> Session:
        """
        A session with the 429 retry mounted. It keeps no cookies unless asked to, as one client serves every request
        of a service; only a client that signs in the way a browser does needs them.
        """
        session = Session()
        if not keep_cookies:
            session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        adapter = RetryAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    @property
    def token(self) -> str:
        return self._token

    @token.setter
    def token(self, value: str):
        self._token = value
        self.setup_auth()

    def setup_auth(self):
        if not self._token:
            return

        if not self.auth_type:
            raise ValueError("Auth type must be specified for setup")

        if self.auth_type.lower() not in self.SUPPORTED_AUTH_TYPES:
            raise ValueError(f"Unsupported auth type: {self.auth_type}")

        if self.auth_type.lower() == "bearer":
            self._set_bearer_token()

    def _set_bearer_token(self):
        self._session.headers.update(
            {"Authorization": f"Bearer {self._token}"}
        )

    def request(
        self,
        method: str,
        path: str,
        raise_for_status: bool = True,
        **kwargs,
    ) -> requests.Response:
        url = f"{self._base_uri}/{path.lstrip('/')}"
        kwargs.setdefault("timeout", self._timeout)
        with transport_errors():
            response = self._session.request(method, url, **kwargs)
        if raise_for_status:
            response.raise_for_status()
        return response

    def get(self, path: str, **kwargs) -> requests.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs) -> requests.Response:
        return self.request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs) -> requests.Response:
        return self.request("PATCH", path, **kwargs)

    def put(self, path: str, **kwargs) -> requests.Response:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs) -> requests.Response:
        return self.request("DELETE", path, **kwargs)


class RetryAdapter(HTTPAdapter):
    """Base HTTP adapter: the default timeout, and a 429 retried with backoff."""

    retry_limit = 3
    backoff_factor = 0.5
    default_timeout = DEFAULT_TIMEOUT
    retry_status_forcelist = {429}
    # urllib3 honours Retry-After up to 6 hours by default; a long 429 would stall a sensor tick or an operator handler
    retry_after_max = 5

    def __init__(
        self,
        base_url: str = '',
        timeout: int | None = None,
        max_retries: Retry | None = None,
        **kwargs
    ):
        self.base_url = base_url
        self.timeout = timeout or self.default_timeout
        # Mounted, so a 429 is retried with backoff before the response comes back
        super().__init__(**{**kwargs, 'max_retries': max_retries or self.default_retry})

    @property
    def default_retry(self):
        return Retry(
            total=self.retry_limit,
            # Only a 429 is retried: a read that timed out may have done its work (a created user), so it is not
            read=0,
            connect=0,
            backoff_factor=self.backoff_factor,
            status_forcelist=self.retry_status_forcelist,
            # A 429 means the request was not processed, so retrying a POST is safe
            allowed_methods=None,
            retry_after_max=self.retry_after_max,
            # When the retries run out the last response comes back, so raise_for_status and the
            # session's token refresh still see the status rather than a urllib3 MaxRetryError
            raise_on_status=False,
        )

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        if timeout is None:
            timeout = self.timeout
        return super().send(
            request, stream=stream, timeout=timeout, verify=verify, cert=cert, proxies=proxies
        )


class BaseSession(Session):
    """
    Base session with base URL support, and the token a service signs in for.

    The sign-in is the session's, not the adapter's (which is transport only): a subclass that defines `login` and
    `auth_status_codes` sends every request with the access token, and a response with one of those statuses means the
    token is stale, so the session signs in again and sends the request once more. A session that declares no
    `auth_status_codes` (a client that authenticates some other way) sends no token.

    The token is held in the session's `store` (in memory unless given another). The session asks the store for it
    once, signs in when the store has none or it expires within `reuse_margin`, and puts every token it signs in for
    back in the store, so replicas that share a store share the token.
    """

    timeout = DEFAULT_TIMEOUT
    default_raise_for_status = True
    auth_status_codes: frozenset[int] = frozenset()
    auth_retry_limit = 1
    # A token that expires within this much is signed in for again
    reuse_margin = timedelta(seconds=30)
    # A token that does not expire is held in memory this long, then signed in for again (None: until it is refused).
    # The store is given the token as it was, with no expiry, so a static credential is never copied into a Secret.
    unexpiring_lifetime: timedelta | None = None
    # One session serves every request of a service, so a client keeps no cookies unless it signs in like a browser
    keep_cookies = True

    @property
    def base_url(self) -> str:
        return self.adapter.base_url

    def __init__(
        self,
        adapter: RetryAdapter,
        *args,
        store: TokenStore | None = None,
        **kwargs
    ):
        super().__init__(*args, **kwargs)
        self.mount_adapters(adapter)
        self.timeout = adapter.timeout
        if not self.keep_cookies:
            self.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        self._store = store or MemoryTokenStore()
        self._token: str | None = None
        self._expires_at: datetime | None = None
        self._token_lock = threading.Lock()

    @property
    def access_token(self) -> str:
        """The token to send: the one held, unless there is none or it is about to expire, then a new one."""
        if self._token is None or not self._usable(self._expires_at):
            self.refresh_tokens(self._token)
        return self._token

    @property
    def expires_at(self) -> datetime | None:
        """When the token held expires, None if it does not or there is none."""
        return self._expires_at

    def _held_until(self, expires_at: datetime | None) -> datetime | None:
        if expires_at is None and self.unexpiring_lifetime is not None:
            return datetime.now(tz=timezone.utc) + self.unexpiring_lifetime
        return expires_at

    def _usable(self, expires_at: datetime | None) -> bool:
        return expires_at is None or expires_at > datetime.now(tz=timezone.utc) + self.reuse_margin

    def hold_token(self, token: str, expires_at: datetime | None = None):
        """Use a token signed in for elsewhere rather than sign in; it is put in the store like one signed in for."""
        with self._token_lock:
            self._store.put(token, expires_at)
            self._token, self._expires_at = token, expires_at

    def login(self) -> tuple[str, datetime | None]:
        """
        Sign in: the access token and when it expires (None if it does not), or the error a refused login means. A
        session that signs in defines it.
        """
        raise NotImplementedError

    def refresh_tokens(self, stale_token: str | None = None):
        """
        Sign in again, once: `stale_token` is the token the caller was refused with (None for none yet, which
        signs in only when the session holds none). The session is shared by threads, so when another thread has
        already replaced the token there is nothing to do; neither when the store holds another, usable one (another
        replica signed in).
        """
        with self._token_lock:
            if self._token != stale_token:
                return
            held = self._store.get()
            if held and held[0] != stale_token and self._usable(held[1]):
                self._token, self._expires_at = held[0], self._held_until(held[1])
                return
            token, expires_at = self.login()
            self._store.put(token, expires_at)
            self._token, self._expires_at = token, self._held_until(expires_at)

    def send(self, request, **kwargs):
        kwargs["timeout"] = kwargs.pop("timeout", self.timeout)
        return super().send(request, **kwargs)

    def request(
        self, method, url, *args, raise_for_status: bool | None = None, authenticated: bool = True, **kwargs
    ):
        full_url = f"{self.base_url}/{url.lstrip('/')}"
        with transport_errors():
            if authenticated and self.auth_status_codes:
                response = self._request_with_token(method, full_url, *args, **kwargs)
            else:
                response = super().request(method, full_url, *args, **kwargs)
        return self.handle_response(response, raise_for_status)

    def _request_with_token(self, method, url, *args, **kwargs):
        token = self.access_token
        response = self._send_with_token(token, method, url, *args, **kwargs)
        for attempt in range(1, self.auth_retry_limit + 1):
            if response.status_code not in self.auth_status_codes:
                break
            logger.error(
                "Auth failure (%d), signing in again %d/%d", response.status_code, attempt, self.auth_retry_limit
            )
            self.refresh_tokens(token)
            token = self.access_token
            response = self._send_with_token(token, method, url, *args, **kwargs)
        return response

    def _send_with_token(self, token, method, url, *args, **kwargs):
        # Per request, never on the shared session's headers, and never over a header the caller passed
        headers = {"Authorization": f"Bearer {token}", **(kwargs.pop("headers", None) or {})}
        return super().request(method, url, *args, headers=headers, **kwargs)

    def handle_response(self, response, raise_for_status: bool | None = None):
        if raise_for_status is None:
            raise_for_status = self.default_raise_for_status
        if raise_for_status:
            response.raise_for_status()
        return response

    def mount_adapters(self, adapter):
        self.adapter = adapter
        self.mount("http://", self.adapter)
        self.mount("https://", self.adapter)


class BackendSession(BaseSession):
    """
    The session of an account on nexus-api (POST /login). `password` is a reader, called at every login: a credential
    rotation patches the Secret the password is mounted from, and the next 401 signs in with the new one, without a
    restart. The login answer has no expiry, so the token is held until nexus-api refuses it.
    """

    auth_status_codes = frozenset({401})
    keep_cookies = False

    def __init__(
        self,
        base_url: str,
        username: str,
        password: Callable[[], str],
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        store: TokenStore | None = None,
    ):
        super().__init__(RetryAdapter(base_url=base_url.rstrip("/"), timeout=timeout), store=store)
        self.username = username
        self._password = password

    def login(self) -> tuple[str, datetime | None]:
        response = self.request(
            "POST",
            "/login",
            data={"username": self.username, "password": self._password()},
            headers={"Accept": "application/json"},
            authenticated=False,
        )
        return response.json()["token"], None
