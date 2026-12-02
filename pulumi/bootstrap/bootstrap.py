"""Pulumi resources for an environment's GitHub deployment repository.

The repository is deliberately the boundary between infrastructure and Flux:
Pulumi creates the repository and its initial declarative files, while Flux
reads and applies the committed files in each environment's cluster.
"""

from pathlib import Path
import re

import pulumi
import pulumi_github as github


ROOT = Path(__file__).parent
DEFAULT_CHART_VERSION = "2.0.0"
PLACEHOLDER = re.compile(r"{{[^{}]+}}")
ENVIRONMENT = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
TEMPLATE_FILES = (
    "README.md",
    "kustomization.yaml",
    "namespaces.yaml",
    "helmrepository.yaml",
    "helmrelease.yaml",
    "values.yaml",
    "kustomizeconfig.yaml",
    "notifications/kustomization.yaml",
    "notifications/provider.yaml",
    "notifications/alert.yaml",
)
# The sandbox environment (the laptop cluster, first in the promotion path) adds the per-project chart and
# node config overlays, and overrides the shared templates it changes with its own in files/sandbox/: the
# HelmRelease is named fn and does not wait, so the in-cluster Postgres role hooks can run. Secrets are
# never generated; they are supplied separately, SOPS-encrypted.
SANDBOX_TEMPLATE_FILES = (
    "node-config/gitea.yaml",
    "node-config/demo-project.yaml",
    "node-config/kustomization.yaml",
    "projects/gitrepository.yaml",
    "projects/helmrelease.yaml",
    "projects/kustomization.yaml",
)
# Repository-level files, written once whatever the environments: the pull request check and the scripts it
# runs. The scripts are the site-example ones, so there is one copy to maintain.
REPOSITORY_ROOT = ROOT.parents[1]
REPOSITORY_FILES = (
    (".github/workflows/validate.yml", ROOT / "files" / "repo" / "validate.yml"),
    ("ci/validate.sh", REPOSITORY_ROOT / "site-example" / "ci" / "validate.sh"),
    ("ci/install-tools.sh", REPOSITORY_ROOT / "site-example" / "ci" / "install-tools.sh"),
)


def parse_environments(value: str) -> tuple[str, ...]:
    """Parse and validate the comma-separated deployment environments."""

    environments = tuple(item.strip() for item in value.split(","))
    if not environments or any(not item for item in environments):
        raise ValueError("environments must contain one or more comma-separated values")

    invalid = [item for item in environments if not ENVIRONMENT.fullmatch(item)]
    if invalid:
        raise ValueError(f"invalid environment name(s): {invalid}")

    duplicates = sorted({item for item in environments if environments.count(item) > 1})
    if duplicates:
        raise ValueError(f"duplicate environment name(s): {duplicates}")
    return environments


def template_files(environment: str) -> tuple[str, ...]:
    """Return the templates an environment renders; sandbox adds the node config and project overlays."""

    if environment == "sandbox":
        return TEMPLATE_FILES + SANDBOX_TEMPLATE_FILES
    return TEMPLATE_FILES


def deployment_files(environments: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Return repository paths and their source templates."""

    return tuple(
        (f"clusters/{environment}/{template}", template)
        for environment in environments
        for template in template_files(environment)
    )


def _template_path(path: str, environment: str) -> Path:
    """Sandbox replaces the shared templates it changes with same-named ones in files/sandbox/."""

    if environment == "sandbox":
        override = ROOT / "files" / "sandbox" / path
        if override.is_file():
            return override
    return ROOT / "files" / path


def _render(
    path: str,
    *,
    environment: str,
    namespace: str,
    chart_version: str,
    release_name: str,
    repository_url: str = "https://github.com/OWNER/REPOSITORY",
) -> str:
    content = _template_path(path, environment).read_text(encoding="utf-8")
    rendered = (
        content.replace("{{ENVIRONMENT}}", environment)
        .replace("{{NAMESPACE}}", namespace)
        .replace("{{CHART_VERSION}}", chart_version)
        .replace("{{RELEASE_NAME}}", release_name)
        .replace("{{REPOSITORY_URL}}", repository_url)
    )
    unresolved = PLACEHOLDER.findall(rendered)
    if unresolved:
        raise ValueError(f"unresolved template placeholders in {path}: {unresolved}")
    return rendered


def create_deployment_repository() -> github.Repository:
    """Create the deployment repository and converge its initial files."""

    config = pulumi.Config()
    owner = pulumi.Config("github").require("owner")
    repository_name = config.get("repository") or "phems-deployment"
    environments = parse_environments(config.get("environments") or "develop")
    namespace = config.get("namespace") or "fn"
    chart_version = config.get("chart-version") or DEFAULT_CHART_VERSION
    release_name = config.get("release-name") or "federated-node"
    commit_author = config.get("commit-author") or "Pulumi"
    commit_email = config.get("commit-email") or "pulumi@aridhia.com"
    default_branch = "main"
    # An existing repository is adopted instead of created: the workflow starts every run with empty state.
    import_existing = config.get_bool("import-existing") or False

    provider = github.Provider("github", owner=owner)
    repository = github.Repository(
        "deployment-repository",
        name=repository_name,
        description=f"PHEMS deployment configuration for {repository_name}",
        visibility="private",
        auto_init=True,
        has_issues=False,
        has_projects=False,
        has_wiki=False,
        delete_branch_on_merge=True,
        opts=pulumi.ResourceOptions(provider=provider, import_=repository_name if import_existing else None),
    )

    # auto_init gives both a new repository and an imported empty repository a
    # commit on main. RepositoryFile is then safe to retry and overwrites only
    # the files owned by this stack.
    previous_file = None
    for path, template in deployment_files(environments):
        environment = path.split("/")[1]
        repository_file = github.RepositoryFile(
            f"deployment-file-{path.replace('/', '-')}",
            repository=repository.name,
            branch=default_branch,
            file=path,
            content=_render(
                template,
                environment=environment,
                namespace=namespace,
                chart_version=chart_version,
                release_name=release_name,
                repository_url=f"https://github.com/{owner}/{repository_name}",
            ),
            commit_message=f"Bootstrap {path}",
            commit_author=commit_author,
            commit_email=commit_email,
            overwrite_on_create=True,
            opts=pulumi.ResourceOptions(
                provider=provider,
                depends_on=[resource for resource in (repository, previous_file) if resource],
            ),
        )
        previous_file = repository_file

    for path, source in REPOSITORY_FILES:
        repository_file = github.RepositoryFile(
            f"deployment-file-{path.replace('/', '-')}",
            repository=repository.name,
            branch=default_branch,
            file=path,
            content=source.read_text(encoding="utf-8"),
            commit_message=f"Bootstrap {path}",
            commit_author=commit_author,
            commit_email=commit_email,
            overwrite_on_create=True,
            opts=pulumi.ResourceOptions(
                provider=provider,
                depends_on=[resource for resource in (repository, previous_file) if resource],
            ),
        )
        previous_file = repository_file

    pulumi.export("repository", repository.html_url)
    pulumi.export("environments", environments)
    pulumi.export("namespace", namespace)
    return repository
