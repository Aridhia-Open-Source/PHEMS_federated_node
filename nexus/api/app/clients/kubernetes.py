"""
The API's Kubernetes client, built once for the life of the process (ADR 0039). Built on first use rather than at
import: loading the cluster config needs a cluster or a kubeconfig.
"""
from functools import lru_cache

from fednode.clients.kubernetes.client import KubernetesClient

from app.settings import settings


@lru_cache
def get_kubernetes() -> KubernetesClient:
    return KubernetesClient(in_cluster=settings.in_cluster)
