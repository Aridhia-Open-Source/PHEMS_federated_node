"""
Where a session keeps its access token between uses (ADR 0039): in memory for a service that signs in again after a
restart, or in a Kubernetes Secret for a token that is costly to mint and shared by every replica.

A store holds one token and when it expires (None for a token that does not, which is never stored).
"""
from abc import ABC, abstractmethod
from datetime import datetime
from typing import TYPE_CHECKING

# Imported for the annotation only: the Kubernetes client is built on `fednode.http`, which imports this module
if TYPE_CHECKING:
    from fednode.clients.kubernetes.client import KubernetesClient


class TokenStore(ABC):
    @abstractmethod
    def get(self) -> tuple[str, datetime | None] | None:
        """The token held and when it expires, or None when there is none."""

    @abstractmethod
    def put(self, token: str, expires_at: datetime | None) -> None:
        """Hold the token, replacing the one held."""


class MemoryTokenStore(TokenStore):
    def __init__(self):
        self._held: tuple[str, datetime | None] | None = None

    def get(self) -> tuple[str, datetime | None] | None:
        return self._held

    def put(self, token: str, expires_at: datetime | None) -> None:
        self._held = (token, expires_at)


class SecretTokenStore(TokenStore):
    """
    The token in a key of an existing Kubernetes Secret, and its expiry in the same key with `_EXPIRES_AT` after it,
    written with `KubernetesClient.patch_secret_data` so that only these keys change. A token with no expiry is not
    written: a static credential is read where it is kept.
    """

    EXPIRES_SUFFIX = "_EXPIRES_AT"

    def __init__(self, k8s: "KubernetesClient", name: str, namespace: str, prefix: str):
        self._k8s = k8s
        self._name = name
        self._namespace = namespace
        self._key = prefix
        self._expires_key = f"{prefix}{self.EXPIRES_SUFFIX}"

    def get(self) -> tuple[str, datetime | None] | None:
        data = self._k8s.read_secret(self._name, self._namespace).data or {}
        if self._key not in data:
            return None
        return (
            self._k8s.decode_secret_value(data[self._key]),
            datetime.fromisoformat(self._k8s.decode_secret_value(data[self._expires_key])),
        )

    def put(self, token: str, expires_at: datetime | None) -> None:
        if expires_at is None:
            return
        self._k8s.patch_secret_data(
            self._name, self._namespace, {self._key: token, self._expires_key: expires_at.isoformat()}
        )
