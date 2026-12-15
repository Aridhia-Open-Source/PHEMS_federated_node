"""
Config and helpers shared by the commands: what the env holds, and the Gitea and backend
APIs built from it.
"""

import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlparse

import click
import requests
from pydantic import Field

from fednode.cli.backend import FncliBackendAPI
from fednode.cli.config import EnvConfig
from fednode.clients.git.gitea import GiteaClient
from fednode.clients.git.github import GH_API_BASE_URL, GitHubClient
from fednode.clients.git.provider import GitProvider, parse_time
from fednode.clients.git.uri import normalise_repo_uri
from fednode.clients.nexus.models import ResultsRepository, TriggerRepository
from fednode.cli.gitea import GiteaAdminAPI, GiteaAdminClient, GiteaWebClient
from fednode.cli.k8s import get_k8s_secret, in_cluster
from fednode.cli.context import NodeSpec
from fednode.http import DEFAULT_TIMEOUT, BackendSession, ClientError, HttpClient, transport_errors

IN_CLUSTER_SUFFIX = "fn.svc"
# Where the host reaches the Docker Gitea that joins the kind network as gitea-bootstrap (scripts/flux.sh has the same default)
DOCKER_GITEA_LOCAL_URL = "http://localhost:4000"


def to_host_url(url: str) -> str:
    """
    The URL as this host-side script reaches it. An in-cluster host (gitea.fn.svc) is only
    reachable from the host through the Tilt port-forward on localhost, on the same port, so
    only the hostname changes. External Docker Gitea uses gitea-bootstrap inside the kind
    network; its host-published URL is GITEA_LOCAL_URL, else localhost:4000. When Docker Gitea holds localhost:4000, the in-cluster
    one is forwarded elsewhere: NODE_GITEA_LOCAL_URL gives that URL. Any other URL is returned as it is, and so is
    every URL in a pod, which reaches the services directly.
    """
    host = urlparse(url).hostname
    if not host or in_cluster():
        return url
    if host.endswith(IN_CLUSTER_SUFFIX):
        node_local_url = os.environ.get("NODE_GITEA_LOCAL_URL")
        if node_local_url:
            local = urlparse(node_local_url)
            return urlparse(url)._replace(scheme=local.scheme, netloc=local.netloc).geturl()
        return url.replace(host, "localhost", 1)
    if host == "gitea-bootstrap":
        local = urlparse(os.environ.get("GITEA_LOCAL_URL", DOCKER_GITEA_LOCAL_URL))
        return urlparse(url)._replace(scheme=local.scheme, netloc=local.netloc).geturl()
    return url


def find_under(directory: str, value: Path, hint: str = "") -> Path:
    """The path as given, else the same path under the nearest `directory`/ from here up (bootstrap/)"""
    if value.is_file():
        return value
    for parent in (Path.cwd(), *Path.cwd().parents):
        candidate = parent / directory / value
        if candidate.is_file():
            return candidate
    raise click.BadParameter(f"{value} not found, as given or under {directory}/ from here up{hint}")


def fetch_spec(value: str) -> Path:
    """A spec file: a local path as given, or an http(s) URL of a raw file, downloaded to a temporary file"""
    if urlparse(value).scheme not in ("http", "https"):
        path = Path(value)
        if not path.is_file():
            raise click.BadParameter(f"{value} not found")
        return path
    try:
        with transport_errors():
            response = HttpClient.new_session().get(value, timeout=DEFAULT_TIMEOUT)
            response.raise_for_status()
    except (ClientError, requests.HTTPError) as error:
        raise click.BadParameter(f"{value} could not be downloaded: {error}") from error
    path = Path(tempfile.mkdtemp(prefix="fncli-spec-")) / (Path(urlparse(value).path).name or "spec.json")
    path.write_text(response.text)
    return path


class BackendConfig(EnvConfig):
    """What reaches the node: the context's node (bootstrap/context.yaml), never the env"""

    node: NodeSpec


class NamespaceConfig(EnvConfig):
    """The release namespace, a deploy setting that stays in .dev.env"""

    namespace: str = Field(default="", alias="NAMESPACE")


class OperatorNamespaceConfig(EnvConfig):
    """The nexus operator's namespace (chart global.namespaces.operator), where the node config resources are"""

    namespace: str = Field(default="fn-operator", alias="OPERATOR_NAMESPACE")


class GiteaConfig(BackendConfig, NamespaceConfig):
    # Host-side script: the address comes from the Gitea provider's uri on the node, and an in-cluster host
    # (gitea.fn.svc) is reached through the Tilt port-forward on localhost.
    gitea_url: str

    @property
    def gitea_admin_user(self) -> str:
        return self.node.gitea_admin_user

    @property
    def gitea_host_uri(self) -> str:
        return to_host_url(self.gitea_url)

    @property
    def gitea_host_api_uri(self) -> str:
        return f"{self.gitea_host_uri}/api/v1"


class DagsterConfig(EnvConfig):
    dagster_url: str = Field(default="http://localhost:3000", alias="DAGSTER_URL")


class ProjectConfig(BackendConfig):
    project_name: str


class RepoConfig(GiteaConfig, ProjectConfig):
    """
    What both Gitea repos share. Each entity declares repo, repo_uri and token_name from its
    own env vars, and the token scope it needs.
    """

    # The address the sensor uses from inside the cluster: the provider's api_uri.
    gitea_api_uri: str
    # Set when the repo comes from a backend record: the label that record's secret has.
    backend_secret_label: str = Field(default="", validate_default=False)
    # Set when the repo comes from a backend record: the type of that record's provider.
    backend_provider_type: str = Field(default="", validate_default=False)
    # GitHub only: what init_git_secret stores in the repo's secret, for the backend to mint installation tokens from.
    github_app_id: str = Field(default="", alias="GH_APP_ID", validate_default=False)
    github_installation_id: str = Field(default="", alias="GH_INSTALLATION_ID", validate_default=False)
    github_private_key: str = Field(default="", alias="GH_PRIVATE_KEY", validate_default=False)
    # GitHub only: the researcher's own token for writing to the trigger repo. Without it, the one `gh auth login` stored.
    researcher_git_token: str = Field(default="", alias="RESEARCHER_GIT_TOKEN", validate_default=False)
    entity: ClassVar[str]
    token_scope: ClassVar[str]

    @property
    def git_provider(self) -> str:
        """The backend record's provider type, else, before there is a record, from the repo uri's host: github.com is GitHub, any other is Gitea."""
        if self.backend_provider_type:
            return self.backend_provider_type
        return "github" if normalise_repo_uri(self.repo_uri).split("/")[0] == "github.com" else "gitea"

    @property
    def is_github(self) -> bool:
        return self.git_provider == "github"

    @property
    def repo_path(self) -> str:
        """owner/repo: a Gitea repo is under the admin user, a GitHub one wherever its uri says."""
        if self.is_github:
            return "/".join(normalise_repo_uri(self.repo_uri).split("/")[-2:])
        return f"{self.gitea_admin_user}/{self.repo}"

    @property
    def web_url(self) -> str:
        """Where the repos' pages open from the host."""
        return "https://github.com" if self.is_github else self.gitea_url

    @property
    def pulls_page(self) -> str:
        return "pull" if self.is_github else "pulls"

    @property
    def provider_api_uri(self) -> str:
        """The provider's API as the sensor reaches it."""
        return GH_API_BASE_URL if self.is_github else self.gitea_api_uri

    @property
    def secret_label(self) -> str:
        return self.backend_secret_label or f"{self.repo}-creds"

    @property
    def provider_uri(self) -> str:
        """The backend's git provider for the repo's host: the scheme the sensor reaches it by, and the host."""
        return f"{urlparse(self.provider_api_uri).scheme}://{normalise_repo_uri(self.repo_uri).split('/')[0]}"


class TriggerRepoConfig(RepoConfig):
    repo: str
    repo_uri: str
    watch_dir: str
    # The branch the project watches, from the project's record. Stated, never guessed from the repo's default branch.
    base_branch: str = Field(default="", validate_default=False)
    # Gitea tells tokens apart by name: reusing one name for both entities would invalidate
    # the other entity's token.
    token_name: str = Field(default="fn-sensor", alias="GITEA_TOKEN_NAME")
    entity: ClassVar[str] = "trigger"
    token_scope: ClassVar[str] = "read:repository"


class ResultsRepoConfig(RepoConfig):
    repo: str
    repo_uri: str
    target_dir: str
    # The branch results pull requests start from and go into, from the project's record. Stated, never guessed.
    base_branch: str = Field(default="", validate_default=False)
    token_name: str = Field(default="fn-results", alias="GITEA_RESULTS_TOKEN_NAME")
    entity: ClassVar[str] = "results"
    token_scope: ClassVar[str] = "write:repository"


ENTITY_CONFIGS = {"trigger": TriggerRepoConfig, "results": ResultsRepoConfig}

entity_option = click.option(
    "--entity",
    type=click.Choice(list(ENTITY_CONFIGS)),
    default="trigger",
    show_default=True,
    help="Which Gitea repo to act on.",
)


def build_gitea_api(config: GiteaConfig) -> GiteaAdminAPI:
    password = get_k8s_secret(secret_name="gitea-admin", namespace=config.namespace, key="password")
    client = GiteaAdminClient(
        username=config.gitea_admin_user, password=password, base_uri=config.gitea_host_api_uri
    )
    web = GiteaWebClient(config.gitea_admin_user, password, base_uri=config.gitea_host_uri)
    return GiteaAdminAPI(client, config.gitea_admin_user, web)


def get_repository(config: RepoConfig, backend_api: FncliBackendAPI) -> TriggerRepository | ResultsRepository:
    """The repo's global record in the backend, which names its provider."""
    find = backend_api.find_trigger_repository if config.entity == "trigger" else backend_api.find_results_repository
    repository = find(config.repo_uri)
    if repository is None:
        raise click.ClickException(
            f"Backend {config.entity} repository {config.repo_uri} does not exist "
            f"(kubectl apply -f config/ first)"
        )
    return repository


def build_researcher_git_api(config: RepoConfig) -> GitProvider:
    """
    What makes the trigger repo's branches, files and pull requests. That is the researcher's work, not the node's,
    so it uses no token the backend mints: Gitea as its admin user, GitHub with RESEARCHER_GIT_TOKEN or else the
    token of `gh auth login`.
    """
    if not config.is_github:
        return build_gitea_api(config).client
    token = config.researcher_git_token
    if not token:
        try:
            token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            raise click.ClickException(
                "Writing to a GitHub repo needs RESEARCHER_GIT_TOKEN, or `gh auth login` for the gh CLI to give one"
            ) from error
    return GitHubClient(GH_API_BASE_URL, lambda: (token, None))


def build_git_api(config: RepoConfig) -> GitProvider:
    """
    What makes the repo's branches, files and pull requests, as Dagster builds it: the client for the provider the
    repo's backend record names, with a token the backend mints for the repository as a whole. The provider's api_uri is
    the in-cluster address, so it goes through the port-forward.
    """
    backend_api = build_backend_api(config)
    repository = get_repository(config, backend_api)
    provider = repository.provider
    kind = "trigger" if isinstance(repository, TriggerRepository) else "results"

    def mint() -> tuple[str, datetime]:
        minted = backend_api.get_repository_token(kind, repository.id, None)
        return minted.token, parse_time(minted.expires_at)

    uri = to_host_url(provider.api_uri)
    if provider.type == "github":
        return GitHubClient(uri, mint)
    if provider.type == "gitea":
        return GiteaClient(uri, mint)
    raise ValueError(f"Unsupported git provider {provider.type!r} for repository {repository.uri}")


# The login given as --username / --password of fncli. Kept here, not in os.environ, so the password never reaches the
# kubectl, helm and docker processes fncli starts.
given_login: dict[str, str] = {}


def login(node: NodeSpec) -> tuple[str, str]:
    """
    Who fncli logs in to nexus-api as, read on every call: the --username / --password options, else FN_USERNAME and
    FN_PASSWORD, else the credentials `fncli login` saved in the context file, else an error. Nothing is asked for and
    nothing is picked for you: a step on a System-only route (minting a repository's git token) needs the System user's
    login given like any other.
    """
    saved = node.credentials
    username = given_login.get("username") or os.getenv("FN_USERNAME") or (saved.username if saved else None)
    password = given_login.get("password") or os.getenv("FN_PASSWORD") or (saved.password if saved else None)
    if not username or not password:
        raise click.ClickException(
            "No nexus-api login. Give --username and --password (fncli --username U --password P COMMAND), set "
            "FN_USERNAME and FN_PASSWORD, or save them in the context with `fncli login --username U --password P`"
        )
    return username, password


def build_backend_api(config: BackendConfig) -> FncliBackendAPI:
    """Logs in to the node's nexus-api as the user login() gives."""
    username, _ = login(config.node)
    return FncliBackendAPI(BackendSession(config.node.url, username, lambda: login(config.node)[1]))
