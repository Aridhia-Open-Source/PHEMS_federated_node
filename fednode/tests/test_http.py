import threading
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests
from urllib3.util import Retry

from fednode.http import (
    DEFAULT_TIMEOUT,
    BackendSession,
    BaseSession,
    ClientError,
    ClientTimeout,
    HttpClient,
    RetryAdapter,
)
from fednode.tokens import MemoryTokenStore, TokenStore


def response(status_code=200, body=None):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = body or {}
    return resp


def in_an_hour():
    return datetime.now(tz=timezone.utc) + timedelta(hours=1)


class TestHttpClient:
    def test_trailing_slash_is_stripped_from_the_base_uri(self):
        client = HttpClient("https://api.github.com/", session=MagicMock())

        assert client._base_uri == "https://api.github.com"

    def test_no_auth_header_without_a_token(self):
        session = MagicMock()

        HttpClient("https://api.github.com", session=session)

        session.headers.update.assert_not_called()

    def test_bearer_token_is_set(self):
        session = MagicMock()

        HttpClient("https://api.github.com", token="abc", session=session)

        session.headers.update.assert_called_once_with({"Authorization": "Bearer abc"})

    def test_setting_the_token_re_authenticates(self):
        session = MagicMock()
        client = HttpClient("https://api.github.com", session=session)

        client.token = "new"

        assert client.token == "new"
        session.headers.update.assert_called_once_with({"Authorization": "Bearer new"})

    def test_unsupported_auth_type_is_rejected(self):
        client = HttpClient("https://api.github.com", session=MagicMock())
        client.auth_type = "basic"

        with pytest.raises(ValueError, match="Unsupported auth type"):
            client.token = "abc"

    def test_missing_auth_type_is_rejected(self):
        client = HttpClient("https://api.github.com", session=MagicMock())
        client.auth_type = ""

        with pytest.raises(ValueError, match="Auth type must be specified"):
            client.token = "abc"

    def test_paths_are_joined_onto_the_base_uri(self):
        session = MagicMock()
        session.request.return_value = response()
        client = HttpClient("https://api.github.com", session=session)

        client.get("/repos/org/repo")

        assert session.request.call_args.args == ("GET", "https://api.github.com/repos/org/repo")

    def test_requests_are_raised_for_status_by_default(self):
        session = MagicMock()
        session.request.return_value = response()
        client = HttpClient("https://api.github.com", session=session)

        client.post("path", json={})

        session.request.return_value.raise_for_status.assert_called_once()

    def test_raise_for_status_can_be_disabled(self):
        session = MagicMock()
        session.request.return_value = response(404)
        client = HttpClient("https://api.github.com", session=session)

        client.request("GET", "path", raise_for_status=False)

        session.request.return_value.raise_for_status.assert_not_called()

    def test_verbs_map_onto_methods(self):
        session = MagicMock()
        session.request.return_value = response()
        client = HttpClient("https://api.github.com", session=session)

        for verb in ("get", "post", "patch", "put", "delete"):
            getattr(client, verb)("path")

        methods = [call.args[0] for call in session.request.call_args_list]
        assert methods == ["GET", "POST", "PATCH", "PUT", "DELETE"]


class TestHttpClientTransport:
    def test_the_default_timeout_is_connect_3_read_10(self):
        session = MagicMock()
        session.request.return_value = response()

        HttpClient("https://api.github.com", session=session).get("path")

        assert session.request.call_args.kwargs["timeout"] == (3, 10) == DEFAULT_TIMEOUT

    def test_a_client_can_override_the_timeout(self):
        session = MagicMock()
        session.request.return_value = response()

        HttpClient("https://api.github.com", session=session, timeout=(3, 30)).get("path")

        assert session.request.call_args.kwargs["timeout"] == (3, 30)

    def test_a_call_can_override_the_timeout(self):
        session = MagicMock()
        session.request.return_value = response()

        HttpClient("https://api.github.com", session=session).get("path", timeout=(1, 2))

        assert session.request.call_args.kwargs["timeout"] == (1, 2)

    @pytest.mark.parametrize("error", [requests.ReadTimeout("slow"), requests.ConnectTimeout("slow")])
    def test_a_timeout_is_a_client_timeout(self, error):
        session = MagicMock()
        session.request.side_effect = error

        with pytest.raises(ClientTimeout):
            HttpClient("https://api.github.com", session=session).get("path")

    @pytest.mark.parametrize("error", [requests.ConnectionError("refused"), requests.exceptions.SSLError("bad")])
    def test_a_connection_failure_is_a_client_error(self, error):
        session = MagicMock()
        session.request.side_effect = error

        with pytest.raises(ClientError) as raised:
            HttpClient("https://api.github.com", session=session).get("path")

        assert not isinstance(raised.value, ClientTimeout)

    def test_a_client_timeout_is_a_client_error(self):
        assert issubclass(ClientTimeout, ClientError)

    def test_a_status_error_is_still_an_http_error(self):
        session = MagicMock()
        resp = response(500)
        resp.raise_for_status.side_effect = requests.HTTPError("500", response=resp)
        session.request.return_value = resp

        with pytest.raises(requests.HTTPError):
            HttpClient("https://api.github.com", session=session).get("path")

    def test_the_default_session_retries_a_429_and_keeps_no_cookies(self):
        session = HttpClient("https://api.github.com").new_session()

        adapter = session.get_adapter("https://api.github.com")
        assert isinstance(adapter, RetryAdapter)
        assert session.get_adapter("http://gitea") is adapter
        assert session.cookies._policy.allowed_domains() == ()

    def test_a_session_can_keep_cookies(self):
        session = HttpClient.new_session(keep_cookies=True)

        assert session.cookies._policy.allowed_domains() is None


class TestRetryAdapter:
    def test_default_retry_settings(self):
        retry = RetryAdapter(base_url="https://backend").default_retry

        assert retry.total == 3
        assert retry.backoff_factor == 0.5
        assert retry.status_forcelist == {429}
        assert retry.retry_after_max == 5

    @pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "PUT", "DELETE"])
    def test_a_429_is_retried_for_every_method(self, method):
        retry = RetryAdapter(base_url="https://backend").default_retry

        assert retry.is_retry(method, 429)

    @pytest.mark.parametrize("status", [500, 502, 503, 504])
    def test_no_other_status_is_retried(self, status):
        retry = RetryAdapter(base_url="https://backend").default_retry

        assert not retry.is_retry("GET", status)

    def test_a_timed_out_read_and_a_failed_connection_are_not_retried(self):
        retry = RetryAdapter(base_url="https://backend").default_retry

        assert retry.read == 0
        assert retry.connect == 0

    def test_the_default_timeout_is_connect_3_read_10(self):
        assert RetryAdapter(base_url="https://backend").timeout == (3, 10)

    def test_the_default_retry_is_mounted(self):
        adapter = RetryAdapter(base_url="https://backend")

        assert adapter.max_retries.total == 3
        assert adapter.max_retries.status_forcelist == {429}
        assert adapter.max_retries.raise_on_status is False

    def test_a_given_retry_replaces_the_default(self):
        adapter = RetryAdapter(base_url="https://backend", max_retries=Retry(total=7))

        assert adapter.max_retries.total == 7

    def test_timeout_is_applied_to_sends(self):
        adapter = RetryAdapter(base_url="https://backend", timeout=5)

        with patch("requests.adapters.HTTPAdapter.send") as send:
            adapter.send(MagicMock())

        assert send.call_args.kwargs["timeout"] == 5

    def test_caller_timeout_wins(self):
        adapter = RetryAdapter(base_url="https://backend", timeout=5)

        with patch("requests.adapters.HTTPAdapter.send") as send:
            adapter.send(MagicMock(), timeout=1)

        assert send.call_args.kwargs["timeout"] == 1


class SignInSession(BaseSession):
    """A session that signs in from a script of (token, expires_at) answers."""

    auth_status_codes = frozenset({401})

    def __init__(self, *logins, store=None):
        super().__init__(RetryAdapter(base_url="https://backend"), store=store)
        self.logins = list(logins)
        self.login_calls = 0

    def login(self):
        self.login_calls += 1
        return self.logins.pop(0)


def authorization(request):
    """The Authorization header of the request a patched `requests.Session.request` last got."""
    return request.call_args.kwargs.get("headers", {}).get("Authorization")


class TestBaseSession:
    @pytest.mark.parametrize(
        "error,expected",
        [(requests.ReadTimeout("slow"), ClientTimeout), (requests.ConnectionError("refused"), ClientError)],
    )
    def test_transport_failures_are_client_errors(self, error, expected):
        session = BaseSession(RetryAdapter(base_url="https://backend"))

        with patch("requests.Session.request", side_effect=error):
            with pytest.raises(expected):
                session.get("/datasets")

    def test_a_status_error_is_still_an_http_error(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))

        with patch("requests.Session.request", side_effect=requests.HTTPError("401")):
            with pytest.raises(requests.HTTPError):
                session.get("/datasets")

    def test_relative_urls_are_resolved_against_the_adapter_base_url(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets")

        assert request.call_args.args[1] == "https://backend/datasets"

    def test_base_url_comes_from_the_adapter(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))

        assert session.base_url == "https://backend"

    def test_errors_raise_by_default(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))
        resp = response(500)

        with patch("requests.Session.request", return_value=resp):
            session.get("/datasets")

        resp.raise_for_status.assert_called_once()

    def test_raise_for_status_can_be_disabled_per_request(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))
        resp = response(404)

        with patch("requests.Session.request", return_value=resp):
            session.get("/datasets", raise_for_status=False)

        resp.raise_for_status.assert_not_called()

    def test_a_subclass_can_turn_raising_off_by_default(self):
        class Lenient(BaseSession):
            default_raise_for_status = False

        resp = response(500)

        with patch("requests.Session.request", return_value=resp):
            Lenient(RetryAdapter(base_url="https://backend")).get("/datasets")

        resp.raise_for_status.assert_not_called()

    def test_the_adapter_is_mounted_for_both_schemes(self):
        adapter = RetryAdapter(base_url="https://backend")
        session = BaseSession(adapter)

        assert session.adapters["http://"] is adapter
        assert session.adapters["https://"] is adapter

    def test_the_timeout_is_the_adapters(self):
        session = BaseSession(RetryAdapter(base_url="https://backend", timeout=(1, 2)))

        assert session.timeout == (1, 2)

    def test_the_session_timeout_is_sent_unless_the_caller_gives_one(self):
        session = BaseSession(RetryAdapter(base_url="https://backend", timeout=(1, 2)))

        with patch("requests.Session.send") as send:
            session.send(MagicMock())
            assert send.call_args.kwargs["timeout"] == (1, 2)

            session.send(MagicMock(), timeout=(5, 6))
            assert send.call_args.kwargs["timeout"] == (5, 6)

    def test_cookies_are_kept_unless_the_session_says_otherwise(self):
        class Stateless(BaseSession):
            keep_cookies = False

        adapter = RetryAdapter(base_url="https://backend")

        assert BaseSession(adapter).cookies._policy.allowed_domains() is None
        assert Stateless(adapter).cookies._policy.allowed_domains() == ()

    def test_a_session_that_signs_in_for_no_status_sends_no_token(self):
        session = BaseSession(RetryAdapter(base_url="https://backend"))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets")

        assert "headers" not in request.call_args.kwargs
        assert "Authorization" not in session.headers

    def test_login_is_up_to_the_subclass(self):
        with pytest.raises(NotImplementedError):
            BaseSession(RetryAdapter(base_url="https://backend")).login()


class TestSessionToken:
    def test_the_first_request_signs_in_and_sends_the_token(self):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets")

        assert session.login_calls == 1
        assert authorization(request) == "Bearer t1"

    def test_the_token_is_held_for_the_next_requests(self):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets")
            session.get("/projects")

        assert session.login_calls == 1
        assert authorization(request) == "Bearer t1"

    def test_the_token_goes_on_each_request_never_on_the_session(self):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response()):
            session.get("/datasets")

        assert "Authorization" not in session.headers

    def test_a_header_the_caller_passes_wins_over_the_token(self):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets", headers={"Authorization": "Basic abc", "Accept": "text/plain"})

        assert request.call_args.kwargs["headers"] == {"Authorization": "Basic abc", "Accept": "text/plain"}

    def test_a_request_can_go_without_the_token_and_without_signing_in(self):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/login", authenticated=False)

        assert session.login_calls == 0
        assert authorization(request) is None

    def test_a_refused_sign_in_is_raised_and_the_next_request_tries_again(self):
        session = SignInSession(("t1", in_an_hour()))
        session.login = MagicMock(side_effect=[ClientError("refused"), ("t1", in_an_hour())])

        with patch("requests.Session.request", return_value=response()) as request:
            with pytest.raises(ClientError, match="refused"):
                session.get("/datasets")
            request.assert_not_called()

            session.get("/datasets")

        assert authorization(request) == "Bearer t1"

    def test_the_expiry_of_the_token_held_is_exposed(self):
        expires_at = in_an_hour()
        session = SignInSession(("t1", expires_at))

        assert session.expires_at is None
        assert session.access_token == "t1"
        assert session.expires_at == expires_at

    def test_a_token_that_never_expires_is_never_signed_in_for_again(self):
        session = SignInSession(("t1", None))

        assert session.access_token == "t1"
        assert session.access_token == "t1"
        assert session.login_calls == 1

    def test_a_token_far_from_expiry_is_reused(self):
        session = SignInSession(("t1", datetime.now(tz=timezone.utc) + session_margin() * 2))

        assert session.access_token == "t1"
        assert session.access_token == "t1"
        assert session.login_calls == 1

    def test_a_token_within_the_margin_of_expiry_is_signed_in_for_again(self):
        soon = datetime.now(tz=timezone.utc) + session_margin() / 3
        session = SignInSession(("old", soon), ("new", in_an_hour()))

        assert session.access_token == "old"
        assert session.access_token == "new"
        assert session.login_calls == 2

    def test_an_expired_token_is_signed_in_for_again(self):
        session = SignInSession(("old", datetime.now(tz=timezone.utc) - timedelta(minutes=1)), ("new", in_an_hour()))

        assert session.access_token == "old"
        assert session.access_token == "new"

    def test_the_margin_is_a_class_attribute_a_subclass_can_change(self):
        class Careful(SignInSession):
            reuse_margin = timedelta(hours=2)

        session = Careful(("old", in_an_hour()), ("new", in_an_hour()))

        assert session.access_token == "old"
        assert session.access_token == "new"

    def test_a_token_signed_in_for_is_put_in_the_store(self):
        store = MemoryTokenStore()
        expires_at = in_an_hour()
        session = SignInSession(("t1", expires_at), store=store)

        session.access_token

        assert store.get() == ("t1", expires_at)

    def test_a_session_with_no_store_keeps_its_token_in_memory(self):
        session = SignInSession(("t1", in_an_hour()))

        assert isinstance(session._store, MemoryTokenStore)

    def test_a_usable_token_in_the_store_is_used_without_signing_in(self):
        expires_at = in_an_hour()
        store = MemoryTokenStore()
        store.put("shared", expires_at)
        session = SignInSession(store=store)

        assert session.access_token == "shared"
        assert session.expires_at == expires_at
        assert session.login_calls == 0

    def test_the_store_is_asked_once(self):
        store = MagicMock(spec=TokenStore)
        store.get.return_value = ("shared", in_an_hour())
        session = SignInSession(store=store)

        for _ in range(3):
            session.access_token

        store.get.assert_called_once_with()
        store.put.assert_not_called()

    def test_an_expired_token_in_the_store_is_signed_in_for_again(self):
        store = MemoryTokenStore()
        store.put("shared", datetime.now(tz=timezone.utc) - timedelta(minutes=1))
        session = SignInSession(("t1", in_an_hour()), store=store)

        assert session.access_token == "t1"
        assert store.get()[0] == "t1"

    def test_hold_token_uses_a_token_signed_in_for_elsewhere(self):
        expires_at = in_an_hour()
        store = MagicMock(spec=TokenStore)
        session = SignInSession(store=store)

        session.hold_token("given", expires_at)

        assert session.access_token == "given"
        assert session.expires_at == expires_at
        assert session.login_calls == 0
        store.put.assert_called_once_with("given", expires_at)

    def test_hold_token_without_an_expiry_holds_one_that_does_not_expire(self):
        store = MagicMock(spec=TokenStore)
        session = SignInSession(store=store)

        session.hold_token("given")

        assert session.access_token == "given"
        assert session.expires_at is None
        store.put.assert_called_once_with("given", None)

    def test_a_held_token_is_sent(self):
        session = SignInSession()
        session.hold_token("given")

        with patch("requests.Session.request", return_value=response()) as request:
            session.get("/datasets")

        assert authorization(request) == "Bearer given"
        assert session.login_calls == 0

    def test_threads_that_need_the_first_token_sign_in_once(self):
        class Slow(SignInSession):
            def login(self):
                time.sleep(0.05)
                return super().login()

        session = Slow(("t1", in_an_hour()))
        tokens = []
        threads = [threading.Thread(target=lambda: tokens.append(session.access_token)) for _ in range(5)]

        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert tokens == ["t1"] * 5
        assert session.login_calls == 1


def session_margin():
    return BaseSession.reuse_margin


class TestTokenRefresh:
    def test_a_401_signs_in_again_and_sends_the_request_once_more(self):
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()))
        answers = [response(401), response(200)]

        with patch("requests.Session.request", side_effect=answers) as request:
            result = session.get("/datasets")

        assert result.status_code == 200
        assert session.login_calls == 2
        assert [call.kwargs["headers"]["Authorization"] for call in request.call_args_list] == [
            "Bearer old", "Bearer new",
        ]

    def test_a_401_that_stays_a_401_is_returned_not_looped(self):
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()), ("never", in_an_hour()))
        refused = response(401)

        with patch("requests.Session.request", return_value=refused) as request:
            result = session.get("/datasets")

        assert result is refused
        assert request.call_count == 2
        assert session.login_calls == 2

    def test_the_refused_response_is_raised_when_the_session_raises_for_status(self):
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()))
        refused = response(401)
        refused.raise_for_status.side_effect = requests.HTTPError("401")

        with patch("requests.Session.request", return_value=refused):
            with pytest.raises(requests.HTTPError):
                session.get("/datasets")

    @pytest.mark.parametrize("status", [200, 201, 403, 404, 429, 500])
    def test_no_other_status_signs_in_again(self, status):
        session = SignInSession(("t1", in_an_hour()))

        with patch("requests.Session.request", return_value=response(status)) as request:
            session.get("/datasets")

        assert request.call_count == 1
        assert session.login_calls == 1

    def test_the_statuses_that_mean_a_stale_token_are_the_sessions_to_name(self):
        class Forbidden(SignInSession):
            auth_status_codes = frozenset({401, 403})

        session = Forbidden(("old", in_an_hour()), ("new", in_an_hour()))

        with patch("requests.Session.request", side_effect=[response(403), response(200)]) as request:
            session.get("/datasets")

        assert request.call_count == 2
        assert session.login_calls == 2

    def test_the_new_token_goes_to_the_store_and_the_requests_after(self):
        store = MemoryTokenStore()
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()), store=store)

        with patch("requests.Session.request", side_effect=[response(401), response(200), response(200)]) as request:
            session.get("/datasets")
            session.get("/projects")

        assert store.get()[0] == "new"
        assert authorization(request) == "Bearer new"
        assert session.login_calls == 2

    def test_a_token_the_caller_was_not_refused_with_is_not_replaced(self):
        session = SignInSession(("old", in_an_hour()))
        session.access_token
        session.hold_token("newer")

        session.refresh_tokens("old")

        assert session.access_token == "newer"
        assert session.login_calls == 1

    def test_asking_for_a_first_token_when_one_is_held_does_nothing(self):
        session = SignInSession(("t1", in_an_hour()))
        session.access_token

        session.refresh_tokens(None)

        assert session.login_calls == 1

    def test_a_refusal_of_the_token_held_signs_in_again(self):
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()))
        session.access_token

        session.refresh_tokens("old")

        assert session.access_token == "new"
        assert session.login_calls == 2

    def test_another_replicas_token_in_the_store_is_taken_instead_of_signing_in(self):
        store = MemoryTokenStore()
        session = SignInSession(("old", in_an_hour()), store=store)
        session.access_token
        store.put("replica", in_an_hour())

        session.refresh_tokens("old")

        assert session.access_token == "replica"
        assert session.login_calls == 1

    def test_the_stale_token_in_the_store_is_not_taken_back(self):
        store = MemoryTokenStore()
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()), store=store)
        session.access_token

        session.refresh_tokens("old")

        assert session.access_token == "new"

    def test_an_expiring_token_in_the_store_is_not_taken(self):
        store = MemoryTokenStore()
        session = SignInSession(("old", in_an_hour()), ("new", in_an_hour()), store=store)
        session.access_token
        store.put("replica", datetime.now(tz=timezone.utc) + session_margin() / 3)

        session.refresh_tokens("old")

        assert session.access_token == "new"

    def test_threads_refused_with_the_same_token_sign_in_once(self):
        class Slow(SignInSession):
            def login(self):
                time.sleep(0.05)
                return super().login()

        session = Slow(("old", in_an_hour()), ("new", in_an_hour()), ("never", in_an_hour()))
        session.access_token
        threads = [threading.Thread(target=session.refresh_tokens, args=("old",)) for _ in range(5)]

        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert session.access_token == "new"
        assert session.login_calls == 2


def serve(tokens, refuse=()):
    """A nexus-api: /login answers the next token; any other path answers 401 for a token in `refuse`, else 200."""
    tokens = iter(tokens)
    sent = []

    def request(method, url, **kwargs):
        sent.append((method, url, kwargs))
        if url.endswith("/login"):
            return response(body={"token": next(tokens)})
        return response(401 if kwargs["headers"]["Authorization"].removeprefix("Bearer ") in refuse else 200)

    return request, sent


class TestBackendSession:
    def test_the_base_url_loses_its_trailing_slash(self):
        session = BackendSession("https://backend/", "u", lambda: "p")

        assert session.base_url == "https://backend"

    def test_the_timeout_is_on_the_session_and_its_adapter(self):
        session = BackendSession("https://backend", "u", lambda: "p", timeout=(2, 15))

        assert session.timeout == (2, 15)
        assert session.adapter.timeout == (2, 15)

    def test_a_401_is_what_means_a_stale_token(self):
        assert BackendSession.auth_status_codes == frozenset({401})

    def test_it_keeps_no_cookies(self):
        session = BackendSession("https://backend", "u", lambda: "p")

        assert session.cookies._policy.allowed_domains() == ()

    def test_login_posts_the_credentials_without_a_token(self):
        session = BackendSession("https://backend", "u", lambda: "p")
        request, sent = serve(["t1"])

        with patch("requests.Session.request", side_effect=request):
            token, expires_at = session.login()

        (method, url, kwargs), = sent
        assert (method, url) == ("POST", "https://backend/login")
        assert kwargs["data"] == {"username": "u", "password": "p"}
        assert kwargs["headers"] == {"Accept": "application/json"}
        assert (token, expires_at) == ("t1", None)

    def test_the_token_is_held_until_nexus_api_refuses_it(self):
        session = BackendSession("https://backend", "u", lambda: "p")
        request, sent = serve(["t1"])

        with patch("requests.Session.request", side_effect=request):
            session.get("/datasets")
            session.get("/projects")

        assert [(method, url) for method, url, _ in sent] == [
            ("POST", "https://backend/login"),
            ("GET", "https://backend/datasets"),
            ("GET", "https://backend/projects"),
        ]
        assert sent[1][2]["headers"]["Authorization"] == "Bearer t1"
        assert session.expires_at is None

    def test_a_401_signs_in_again_with_the_password_read_again(self):
        passwords = iter(["old", "rotated"])
        session = BackendSession("https://backend", "u", lambda: next(passwords))
        request, sent = serve(["t1", "t2"], refuse={"t1"})

        with patch("requests.Session.request", side_effect=request):
            result = session.get("/datasets")

        assert result.status_code == 200
        logins = [kwargs["data"]["password"] for _, url, kwargs in sent if url.endswith("/login")]
        assert logins == ["old", "rotated"]
        assert sent[-1][2]["headers"]["Authorization"] == "Bearer t2"

    def test_a_refused_login_is_an_http_error(self):
        session = BackendSession("https://backend", "u", lambda: "wrong")
        refused = response(401)
        refused.raise_for_status.side_effect = requests.HTTPError("401")

        with patch("requests.Session.request", return_value=refused):
            with pytest.raises(requests.HTTPError):
                session.get("/datasets")

    def test_the_token_is_kept_in_the_store_given(self):
        store = MemoryTokenStore()
        session = BackendSession("https://backend", "u", lambda: "p", store=store)
        request, _ = serve(["t1"])

        with patch("requests.Session.request", side_effect=request):
            session.get("/datasets")

        assert store.get() == ("t1", None)

    def test_a_token_in_the_store_is_used_without_a_login(self):
        store = MemoryTokenStore()
        store.put("shared", None)
        session = BackendSession("https://backend", "u", lambda: "p", store=store)
        request, sent = serve([])

        with patch("requests.Session.request", side_effect=request):
            session.get("/datasets")

        assert [url for _, url, _ in sent] == ["https://backend/datasets"]
        assert sent[0][2]["headers"]["Authorization"] == "Bearer shared"
