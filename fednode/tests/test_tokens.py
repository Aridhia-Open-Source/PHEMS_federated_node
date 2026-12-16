import base64
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest
from kubernetes import client as k8s

from fednode.clients.kubernetes.client import KubernetesClient, KubernetesError
from fednode.tokens import MemoryTokenStore, SecretTokenStore, TokenStore

EXPIRES_AT = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


def encoded(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


@pytest.fixture
def kubernetes():
    with patch("fednode.clients.kubernetes.client.load_kubernetes_config"):
        yield KubernetesClient(in_cluster=False)


@pytest.fixture
def store(kubernetes):
    return SecretTokenStore(kubernetes, "fn-tokens", "fn", "GIT_TOKEN")


def secret(data):
    return k8s.V1Secret(data=data)


def test_every_store_is_a_token_store():
    assert issubclass(MemoryTokenStore, TokenStore)
    assert issubclass(SecretTokenStore, TokenStore)


class TestMemoryTokenStore:
    def test_a_new_store_holds_nothing(self):
        assert MemoryTokenStore().get() is None

    def test_it_returns_the_token_and_expiry_put(self):
        store = MemoryTokenStore()

        store.put("abc", EXPIRES_AT)

        assert store.get() == ("abc", EXPIRES_AT)

    def test_a_token_that_does_not_expire_is_held(self):
        store = MemoryTokenStore()

        store.put("abc", None)

        assert store.get() == ("abc", None)

    def test_a_put_replaces_the_token_held(self):
        store = MemoryTokenStore()
        store.put("old", EXPIRES_AT)

        store.put("new", EXPIRES_AT + timedelta(hours=1))

        assert store.get() == ("new", EXPIRES_AT + timedelta(hours=1))

    def test_two_stores_hold_their_own_token(self):
        first, second = MemoryTokenStore(), MemoryTokenStore()

        first.put("abc", None)

        assert second.get() is None


class TestSecretTokenStore:
    def test_the_token_and_its_expiry_are_read_from_the_secret_keys(self, store, kubernetes):
        data = {"GIT_TOKEN": encoded("abc"), "GIT_TOKEN_EXPIRES_AT": encoded(EXPIRES_AT.isoformat())}
        with patch.object(KubernetesClient, "read_namespaced_secret", return_value=secret(data)) as read:
            held = store.get()

        assert held == ("abc", EXPIRES_AT)
        read.assert_called_once_with("fn-tokens", "fn")

    def test_a_secret_without_the_token_key_holds_nothing(self, store):
        with patch.object(KubernetesClient, "read_namespaced_secret", return_value=secret({"OTHER": encoded("x")})):
            assert store.get() is None

    def test_a_secret_with_no_data_holds_nothing(self, store):
        with patch.object(KubernetesClient, "read_namespaced_secret", return_value=secret(None)):
            assert store.get() is None

    def test_the_keys_of_another_prefix_are_not_read(self, kubernetes):
        data = {"GIT_TOKEN": encoded("abc"), "GIT_TOKEN_EXPIRES_AT": encoded(EXPIRES_AT.isoformat())}
        other = SecretTokenStore(kubernetes, "fn-tokens", "fn", "API_TOKEN")

        with patch.object(KubernetesClient, "read_namespaced_secret", return_value=secret(data)):
            assert other.get() is None

    def test_a_secret_the_cluster_does_not_have_is_a_kubernetes_error(self, store):
        refused = k8s.ApiException(http_resp=Mock(status=404, reason="", data=json.dumps({"code": 404})))
        with patch.object(KubernetesClient, "read_namespaced_secret", side_effect=refused):
            with pytest.raises(KubernetesError) as raised:
                store.get()

        assert raised.value.code == 404

    def test_put_patches_only_the_token_and_expiry_keys(self, store):
        with patch.object(KubernetesClient, "patch_namespaced_secret") as patch_secret:
            store.put("abc", EXPIRES_AT)

        patch_secret.assert_called_once_with(
            "fn-tokens", "fn",
            body={"data": {"GIT_TOKEN": encoded("abc"), "GIT_TOKEN_EXPIRES_AT": encoded(EXPIRES_AT.isoformat())}},
        )

    def test_a_token_with_no_expiry_is_not_written(self, store):
        with patch.object(KubernetesClient, "patch_namespaced_secret") as patch_secret:
            store.put("abc", None)

        patch_secret.assert_not_called()

    def test_what_is_put_is_read_back(self, store):
        written = {}

        def patch_secret(name, namespace, body):
            written.update(body["data"])

        with patch.object(KubernetesClient, "patch_namespaced_secret", side_effect=patch_secret), patch.object(
            KubernetesClient, "read_namespaced_secret", side_effect=lambda name, namespace: secret(written)
        ):
            store.put("abc", EXPIRES_AT)

            assert store.get() == ("abc", EXPIRES_AT)
