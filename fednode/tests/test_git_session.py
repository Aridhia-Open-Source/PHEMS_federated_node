from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import requests

from fednode.clients.git.factory import build_client, mint_token
from fednode.clients.git.gitea import GiteaClient
from fednode.clients.git.github import GH_API_BASE_URL, GitHubClient
from fednode.clients.git.provider import PROBE_TIMEOUT, STATIC_LIFETIME, MintedToken, parse_time
from fednode.http import BaseSession, ClientError, RetryAdapter
from fednode.tokens import MemoryTokenStore

CLIENTS = [
    pytest.param(GitHubClient, "https://api.github.com", id="github"),
    pytest.param(GiteaClient, "http://gitea:3000/api/v1", id="gitea"),
]


def response(status_code=200):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = {}
    return resp


def in_(**delta):
    return datetime.now(tz=timezone.utc) + timedelta(**delta)


def minting(*tokens):
    """A mint that gives each (token, expires_at) in turn."""
    return MagicMock(side_effect=list(tokens))


def authorization(request, call=-1):
    return request.call_args_list[call].kwargs.get("headers", {}).get("Authorization")


@pytest.mark.parametrize(("client_class", "base_url"), CLIENTS)
class TestProviderSession:
    def test_a_provider_is_a_session_on_its_api(self, client_class, base_url):
        client = client_class(base_url + "/", timeout=(2, 15))

        assert isinstance(client, BaseSession)
        assert isinstance(client.adapter, RetryAdapter)
        assert client.base_url == base_url
        assert client.timeout == client.adapter.timeout == (2, 15)
        assert client.cookies._policy.allowed_domains() == ()

    def test_without_a_mint_no_token_is_sent_and_a_401_is_not_a_reason_to_sign_in(self, client_class, base_url):
        client = client_class(base_url)
        refused = response(401)
        refused.raise_for_status.side_effect = requests.HTTPError("401")

        with patch("requests.Session.request", return_value=refused) as request:
            with pytest.raises(requests.HTTPError):
                client.get("repos/org/repo")

        assert client.auth_status_codes == frozenset()
        assert "headers" not in request.call_args.kwargs
        request.assert_called_once()

    def test_with_a_mint_a_401_is_what_means_a_stale_token(self, client_class, base_url):
        assert client_class(base_url, minting()).auth_status_codes == frozenset({401})

    def test_the_first_request_mints_a_token_and_the_next_reuse_it(self, client_class, base_url):
        mint = minting(("t1", in_(hours=1)))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response()) as request:
            client.get("repos/org/repo")
            client.get("repos/org/other")

        mint.assert_called_once_with()
        assert authorization(request, 0) == authorization(request, 1) == "Bearer t1"

    def test_a_token_is_minted_only_when_a_request_needs_it(self, client_class, base_url):
        mint = minting(("t1", in_(hours=1)))

        client_class(base_url, mint)

        mint.assert_not_called()

    def test_a_401_mints_a_new_token_and_sends_the_request_once_more(self, client_class, base_url):
        mint = minting(("old", in_(hours=1)), ("new", in_(hours=1)))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", side_effect=[response(401), response(200)]) as request:
            result = client.get("repos/org/repo")

        assert result.status_code == 200
        assert [authorization(request, call) for call in range(2)] == ["Bearer old", "Bearer new"]
        assert mint.call_count == 2

    def test_a_401_that_stays_a_401_is_not_looped(self, client_class, base_url):
        mint = minting(("old", in_(hours=1)), ("new", in_(hours=1)), ("never", in_(hours=1)))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response(401)) as request:
            client.get("repos/org/repo")

        assert request.call_count == 2
        assert mint.call_count == 2

    def test_a_token_expiring_within_five_minutes_is_minted_again(self, client_class, base_url):
        mint = minting(("t1", in_(minutes=4)), ("t2", in_(hours=1)))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response()) as request:
            client.get("repos/org/repo")
            client.get("repos/org/repo")

        assert [authorization(request, call) for call in range(2)] == ["Bearer t1", "Bearer t2"]

    def test_a_token_with_more_than_five_minutes_left_is_kept(self, client_class, base_url):
        mint = minting(("t1", in_(minutes=6)))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response()):
            client.get("repos/org/repo")
            client.get("repos/org/repo")

        mint.assert_called_once()

    def test_a_static_token_with_no_expiry_is_held_in_memory_for_a_while(self, client_class, base_url):
        mint = minting(("static", None))
        store = MagicMock()
        store.get.return_value = None
        client = client_class(base_url, mint, store=store)

        with patch("requests.Session.request", return_value=response()):
            client.get("repos/org/repo")
            client.get("repos/org/repo")

        mint.assert_called_once()
        assert STATIC_LIFETIME - timedelta(minutes=1) < client.expires_at - in_() <= STATIC_LIFETIME
        store.put.assert_called_once_with("static", None)  # as it was: a store does not keep it

    def test_a_static_token_is_minted_again_after_its_lifetime_so_a_rotation_is_seen(self, client_class, base_url):
        mint = minting(("old", None), ("rotated", None))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response()) as request:
            client.get("repos/org/repo")
            client._expires_at = in_(seconds=-1)
            client.get("repos/org/repo")

        assert [authorization(request, call) for call in range(2)] == ["Bearer old", "Bearer rotated"]
        assert mint.call_count == 2

    def test_the_token_minted_is_put_in_the_store_given(self, client_class, base_url):
        store = MemoryTokenStore()
        expires_at = in_(hours=1)
        client = client_class(base_url, minting(("t1", expires_at)), store=store)

        client.access_token

        assert store.get() == ("t1", expires_at)

    def test_a_usable_token_in_the_store_is_used_without_minting(self, client_class, base_url):
        store = MemoryTokenStore()
        store.put("shared", in_(hours=1))
        mint = minting()
        client = client_class(base_url, mint, store=store)

        with patch("requests.Session.request", return_value=response()) as request:
            client.get("repos/org/repo")

        mint.assert_not_called()
        assert authorization(request) == "Bearer shared"

    def test_a_refused_mint_is_raised_and_nothing_is_sent(self, client_class, base_url):
        mint = MagicMock(side_effect=ClientError("revoked"))
        client = client_class(base_url, mint)

        with patch("requests.Session.request", return_value=response()) as request:
            with pytest.raises(ClientError, match="revoked"):
                client.get("repos/org/repo")

        request.assert_not_called()

    def test_a_probe_sends_the_token_with_a_short_timeout_and_answers_whatever_the_status(self, client_class, base_url):
        client = client_class(base_url, minting(("t1", in_(hours=1))))
        unauthorized = response(403)

        with patch("requests.Session.request", return_value=unauthorized) as request:
            assert client.probe("repos/org/repo") is unauthorized

        assert request.call_args.kwargs["timeout"] == PROBE_TIMEOUT
        assert authorization(request) == "Bearer t1"
        unauthorized.raise_for_status.assert_not_called()

    def test_a_probe_without_a_mint_sends_no_token(self, client_class, base_url):
        with patch("requests.Session.request", return_value=response()) as request:
            client_class(base_url).probe("repos/org/repo")

        assert "headers" not in request.call_args.kwargs


class TestFactory:
    @pytest.mark.parametrize(
        ("provider_type", "client_class"), [("github", GitHubClient), ("gitea", GiteaClient)]
    )
    def test_the_client_is_the_providers_with_its_mint_timeout_and_store(self, provider_type, client_class):
        mint = minting(("t1", in_(hours=1)))
        store = MemoryTokenStore()

        client = build_client(provider_type, "https://api.example.com/", mint, timeout=(2, 15), store=store)

        assert type(client) is client_class
        assert client.base_url == "https://api.example.com"
        assert client.timeout == (2, 15)
        assert client.access_token == "t1"
        assert store.get()[0] == "t1"

    def test_without_a_mint_the_client_sends_no_token(self):
        client = build_client("github", GH_API_BASE_URL)

        assert client.auth_status_codes == frozenset()

    def test_an_unknown_provider_is_refused(self):
        with pytest.raises(ValueError, match="Unsupported git provider 'gitlab'"):
            build_client("gitlab", "https://gitlab.com/api/v4")

    @pytest.mark.parametrize("provider_type", ["github", "gitea"])
    def test_a_static_token_is_returned_as_it_is_with_no_expiry(self, provider_type):
        minted = mint_token(provider_type, "https://git.example.com", "https://api.example.com", "org/repo", {"TOKEN": "tok"}, "read")

        assert minted == MintedToken("tok", None)
        assert minted.expires_at is None


@pytest.mark.parametrize("value", ["2026-12-08 15:00:00", "2026-12-08T15:00:00Z", "2026-12-08T15:00:00+00:00"])
def test_parse_time_is_aware_utc(value):
    """nexus-api's wire time has no offset and is UTC; a session compares it with an aware now"""
    assert parse_time(value) == datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
