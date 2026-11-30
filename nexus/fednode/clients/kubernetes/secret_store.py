"""
The secret stores: where a secret's values live. The database only keeps a reference.
"""
import logging
from http import HTTPStatus

from fednode.clients.kubernetes.client import KubernetesClient, KubernetesError
from fednode.http import ClientError

logger = logging.getLogger('secret_store')

SECRET_LABELS = {"type": "k8s_secret"}


class SecretStoreError(ClientError):
    """A secret could not be cleared or moved in its store."""


class K8sSecretProvider:
    """Writes and deletes secrets in Kubernetes."""

    def __init__(self, namespace: str, quarantine_namespace: str, *, in_cluster: bool):
        self.namespace = namespace
        self.quarantine_namespace = quarantine_namespace
        self.in_cluster = in_cluster

    def set(self, key: str, namespace: str, values: dict[str, str]):
        """The caller is the authority on the content, so it overwrites what is there."""
        KubernetesClient(in_cluster=self.in_cluster).create_secret(
            name=key,
            values=values,
            namespaces=[namespace],
            labels=SECRET_LABELS,
            overwrite=True,
        )

    def keys(self, key: str, namespace: str) -> list[str] | None:
        """The names of the keys the secret holds, or None if it is not in the store."""
        try:
            secret = KubernetesClient(in_cluster=self.in_cluster).read_secret(key, namespace)
        except KubernetesError as err:
            if err.code != HTTPStatus.NOT_FOUND:
                raise
            return None
        return list(secret.data or {})

    def delete(self, key: str, namespace: str):
        try:
            KubernetesClient(in_cluster=self.in_cluster).delete_secret(key, namespace)
        except KubernetesError as err:
            if err.code != HTTPStatus.NOT_FOUND:
                logger.error(err)
                raise SecretStoreError("Could not clear the secret properly") from err

    def quarantine(self, key: str, namespace: str):
        """Moves a secret from its namespace into the quarantine namespace."""
        self._move(key, namespace, self.quarantine_namespace)

    def restore(self, key: str, namespace: str):
        """Moves a secret from the quarantine namespace back into its namespace."""
        self._move(key, self.quarantine_namespace, namespace)

    def _move(self, key: str, source: str, target: str):
        """
        Kubernetes cannot move a secret: copy it, then delete the original, so that a failure
        in between leaves the value in both places and not in neither. A secret that is not in
        the source is already where it should be (or is not in the store at all): nothing to do,
        which also makes a repeated move safe. The copy overwrites, so it replaces what an
        earlier move that failed after the copy left in the target.
        """
        try:
            data = KubernetesClient(in_cluster=self.in_cluster).read_secret(key, source).data or {}
        except KubernetesError as err:
            if err.code == HTTPStatus.NOT_FOUND:
                return
            logger.error(err)
            raise SecretStoreError("Could not move the secret") from err
        values = {name: KubernetesClient.decode_secret_value(value) for name, value in data.items()}
        KubernetesClient(in_cluster=self.in_cluster).create_secret(
            name=key, values=values, namespaces=[target], labels=SECRET_LABELS, overwrite=True
        )
        self.delete(key, source)
