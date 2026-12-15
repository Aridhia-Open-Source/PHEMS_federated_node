"""Fail fast on a broken deploy: every wait of the run checks the node's namespaces, so a pod that cannot start, a
failed job or a failed Helm release stops the run at once with its error, not after the wait's timeout."""
import json
import subprocess

NAMESPACES = ("fn", "keycloak", "fn-operator", "flux-system")
BROKEN = {"ImagePullBackOff", "ErrImagePull", "InvalidImageName", "CreateContainerConfigError", "CreateContainerError"}
CRASH_RESTARTS = 3  # a pod may restart while what it needs comes up; this many is a crash loop
RELEASE_FAILED = {"InstallFailed", "UpgradeFailed", "RetriesExceeded", "ArtifactFailed", "ChartPullFailed"}


class DeployFailed(Exception):
    pass


def items(kind: str, namespace: str) -> list:
    out = subprocess.run(["kubectl", "get", kind, "-n", namespace, "-o", "json"], capture_output=True, text=True)
    return json.loads(out.stdout)["items"] if out.returncode == 0 else []  # a namespace or kind not there yet


def logs(namespace: str, pod: str, container: str) -> str:
    return subprocess.run(
        ["kubectl", "logs", "-n", namespace, pod, "-c", container, "--tail=15"], capture_output=True, text=True
    ).stdout


def check():
    """Raise DeployFailed naming the first broken pod, job or Helm release."""
    for namespace in NAMESPACES:
        for pod in items("pods", namespace):
            name = pod["metadata"]["name"]
            statuses = pod["status"].get("initContainerStatuses", []) + pod["status"].get("containerStatuses", [])
            for status in statuses:
                reason = status["state"].get("waiting", {}).get("reason", "")
                if reason in BROKEN or (reason == "CrashLoopBackOff" and status["restartCount"] >= CRASH_RESTARTS):
                    raise DeployFailed(
                        f"pod {namespace}/{name} container {status['name']}: {reason}"
                        f" {status['state']['waiting'].get('message', '')}\n{logs(namespace, name, status['name'])}"
                    )
        for job in items("jobs", namespace):
            for condition in job["status"].get("conditions", []):
                if condition["type"] == "Failed" and condition["status"] == "True":
                    raise DeployFailed(f"job {namespace}/{job['metadata']['name']} failed: {condition.get('message', '')}")
        for release in items("helmreleases", namespace):
            for condition in release.get("status", {}).get("conditions", []):
                if condition["type"] == "Ready" and condition["status"] == "False" and condition["reason"] in RELEASE_FAILED:
                    raise DeployFailed(f"helmrelease {namespace}/{release['metadata']['name']}: {condition['message']}")
