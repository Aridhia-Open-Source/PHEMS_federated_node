"""Kubernetes API access shared by the node's services."""
import base64
import json
import os
from contextlib import contextmanager
from functools import lru_cache

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError, TimeoutError as Urllib3TimeoutError

from fednode.http import ClientError, ClientTimeout


class TimedApiClient(client.ApiClient):
    """Apply a service's default timeout unless a call overrides it."""

    def __init__(self, timeout: tuple[float, float]):
        super().__init__()
        self.timeout = timeout

    def call_api(self, *args, **kwargs):
        if kwargs.get("_request_timeout") is None:
            kwargs["_request_timeout"] = self.timeout
        try:
            return super().call_api(*args, **kwargs)
        except Urllib3TimeoutError as exc:
            raise ClientTimeout("The Kubernetes API did not answer in time") from exc
        except HTTPError as exc:
            raise ClientError("The Kubernetes API is unreachable") from exc


class KubernetesError(ClientError):
    """The Kubernetes API refused a request. `code` is the status it answered with, `extra_fields` its causes."""
    code = 500
    extra_fields = None

    def __init__(self, body: str) -> None:
        try:
            body_json: dict = json.loads(body)
            self.code = body_json.pop("code")
            self.description = "An unexpected kubernetes error occurred. Check the details field"
            self.extra_fields = body_json.get("details", {}).get("causes", [])
        except json.decoder.JSONDecodeError:
            self.description = body
        super().__init__(self.description)


@contextmanager
def kubernetes_errors():
    """An ApiException in the block is a KubernetesError."""
    try:
        yield
    except ApiException as exc:
        raise KubernetesError(exc.body) from exc


@lru_cache(maxsize=2)
def load_kubernetes_config(*, in_cluster: bool) -> None:
    """Load Kubernetes credentials once for the selected execution environment."""
    if in_cluster:
        config.load_incluster_config()
        no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy")
        if no_proxy:
            configuration = client.Configuration.get_default_copy()
            configuration.no_proxy = no_proxy
            client.Configuration.set_default(configuration)
    else:
        config.load_kube_config()


class KubernetesClient(client.CoreV1Api):
    """Core API client configured for either in-cluster or kubeconfig access."""

    def __init__(self, *, in_cluster: bool, timeout: tuple[float, float] | None = None) -> None:
        load_kubernetes_config(in_cluster=in_cluster)
        super().__init__(api_client=TimedApiClient(timeout) if timeout is not None else None)

    @classmethod
    def encode_secret_value(cls, value: str) -> str:
        """Base64 encode a plaintext Kubernetes Secret value."""
        return base64.b64encode(value.encode()).decode()

    @classmethod
    def decode_secret_value(cls, value: str) -> str:
        """Decode a base64-encoded Kubernetes Secret value."""
        return base64.b64decode(value.encode()).decode()

    def read_secret(self, name: str, namespace: str) -> client.V1Secret:
        """A secret's object. A secret that is not there is a KubernetesError with code 404."""
        with kubernetes_errors():
            return self.read_namespaced_secret(name, namespace)

    def delete_secret(self, name: str, namespace: str) -> None:
        """Delete a secret. A secret that is not there is a KubernetesError with code 404."""
        with kubernetes_errors():
            self.delete_namespaced_secret(name, namespace)

    def create_secret_object(self, namespace: str, body: client.V1Secret) -> client.V1Secret:
        """Create the secret as given, with no overwrite. One that exists is a KubernetesError with code 409."""
        with kubernetes_errors():
            return self.create_namespaced_secret(namespace, body)

    def create_config_map_object(self, namespace: str, body: client.V1ConfigMap) -> client.V1ConfigMap:
        """Create the config map as given. One that exists is a KubernetesError with code 409."""
        with kubernetes_errors():
            return self.create_namespaced_config_map(namespace, body)

    def create_secret(
        self,
        name: str,
        values: dict[str, str],
        namespaces: list[str],
        type: str = "Opaque",
        labels: dict | None = None,
        overwrite: bool = False,
    ) -> client.V1Secret:
        """Create a secret in each namespace, optionally replacing existing data."""
        encoded_values = {key: self.encode_secret_value(value) for key, value in values.items()}
        body = client.V1Secret(
            api_version="v1",
            data=encoded_values,
            kind="Secret",
            metadata={"name": name, "labels": labels or {}},
            type=type,
        )
        with kubernetes_errors():
            for namespace in namespaces:
                try:
                    self.create_namespaced_secret(namespace, body=body, pretty="true")
                except ApiException as exc:
                    if exc.status != 409:
                        raise
                    if overwrite:
                        replacement = {
                            "metadata": body.metadata,
                            "type": body.type,
                            "data": {"$patch": "replace", **body.data},
                        }
                        self.patch_namespaced_secret(name, namespace, body=replacement, pretty="true")
        return body

    def patch_secret_data(self, name: str, namespace: str, values: dict[str, str]) -> None:
        """Update only the named keys of an existing secret."""
        body = {"data": {key: self.encode_secret_value(value) for key, value in values.items()}}
        with kubernetes_errors():
            self.patch_namespaced_secret(name, namespace, body=body)


class KubernetesAppsClient(client.AppsV1Api):
    """Apps API client using the same cached Kubernetes configuration."""

    def __init__(self, *, in_cluster: bool) -> None:
        load_kubernetes_config(in_cluster=in_cluster)
        super().__init__()
