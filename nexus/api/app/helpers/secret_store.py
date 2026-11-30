"""
Which secret store holds a secret: the provider name selects the store (fednode/clients/kubernetes/secret_store.py).
"""
from fednode.clients.kubernetes.secret_store import K8sSecretProvider

from app.clients.kubernetes import get_kubernetes
from app.models.secret_provider_type import SecretProviderType
from app.settings import settings


class SecretProvider:
    """Writes and deletes secret values in the store the provider name selects."""

    PROVIDERS = {
        SecretProviderType.K8S: lambda: K8sSecretProvider(
            get_kubernetes(), settings.namespaces.secrets, settings.namespaces.quarantine
        )
    }

    def __init__(self, name: SecretProviderType):
        self.provider = self.PROVIDERS[name]()

    @property
    def namespace(self) -> str | None:
        return self.provider.namespace

    @property
    def quarantine_namespace(self) -> str | None:
        return self.provider.quarantine_namespace

    def set(self, key: str, namespace: str, values: dict[str, str]):
        self.provider.set(key, namespace, values)

    def quarantine(self, key: str, namespace: str):
        self.provider.quarantine(key, namespace)

    def restore(self, key: str, namespace: str):
        self.provider.restore(key, namespace)

    def keys(self, key: str, namespace: str) -> list[str] | None:
        return self.provider.keys(key, namespace)

    def delete(self, key: str, namespace: str):
        self.provider.delete(key, namespace)
