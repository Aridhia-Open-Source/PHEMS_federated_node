import json
from types import SimpleNamespace

from kubernetes.client.exceptions import ApiException


def api_exception(status: int, reason: str = "") -> ApiException:
    """The ApiException the Kubernetes client raises: its body is the cluster's Status, which KubernetesError reads."""
    return ApiException(
        http_resp=SimpleNamespace(status=status, reason=reason, data=json.dumps({"code": status}), getheaders=lambda: {})
    )
