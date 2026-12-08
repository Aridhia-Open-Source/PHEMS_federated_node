"""
Git helpers: the short-lived access token a git repository is used with (ADR 0023), and the directory paths inside
a repository. The repository's secret holds a long-lived credential, which the provider's git client
(fednode.clients.git.factory) exchanges for a token of about an hour, restricted to that repository and the
permission it needs: read for a trigger repository, write for a results repository.

The process keeps one session per repository and permission (`repository_session`), built again when the secret
record's updated time is not the one it was built at (every secret change goes through the API, so every replica sees
rotated credentials on its next token request). Its login is that exchange, and
its token is kept in the same secret, under CACHED_TOKEN_<repository id>_<permission> and the same with _EXPIRES_AT
(SecretTokenStore), so every replica reuses it until it is within the session's reuse margin of expiring. A static
TOKEN has no expiry and is never written to the secret. There is no lock across replicas: two that both find no valid
token both mint. Only the keys that changed are written (KubernetesClient.patch_secret_data), so the credential
survives and concurrent writes do not conflict. That a token may be handed out is checked by
`GitRepositoryMixin.require_token_allowed`.
"""
from __future__ import annotations

import threading
from datetime import datetime
from http import HTTPStatus
from typing import TYPE_CHECKING

from fednode.clients.git import factory
from fednode.clients.git.provider import GitProvider, Permission
from fednode.clients.kubernetes.client import KubernetesClient
from fednode.tokens import SecretTokenStore

from app.clients.kubernetes import get_kubernetes
from app.helpers.exceptions import InvalidRequest

# The models import this module (GitRepositoryMixin.prepare_connection_check), so they are only named in annotations
if TYPE_CHECKING:
    from app.models.results_repository import ResultsRepository
    from app.models.trigger_repository import TriggerRepository

# The git sessions of the process (ADR 0039), one per provider API and one per repository and permission
_sessions: dict[tuple, GitProvider] = {}
_sessions_lock = threading.Lock()
# When the repository's secret record was last updated, as of building each repository session
_session_secret_times: dict[tuple, datetime] = {}


def provider_session(provider_type: str, api_uri: str) -> GitProvider:
    """The session that reaches a provider's API with no token."""
    key = (provider_type, api_uri)
    with _sessions_lock:
        if key not in _sessions:
            _sessions[key] = factory.build_client(provider_type, api_uri)
        return _sessions[key]


def repository_session(
    repository: TriggerRepository | ResultsRepository, permission: Permission
) -> GitProvider:
    """
    The session that reaches the repository's provider with a token of the permission, kept for the life of the
    process: it takes its token from the secret when it first needs one, mints one when there is none or it is about
    to expire, and mints again when the provider refuses it. What the session depends on is in its key, so a
    repository moved to another provider, path or secret gets a new one, and so does one whose secret was updated since
    (rotated credentials): the old session's token may be revoked. A secret with no credential for the
    repository's provider is a 409: the request is fine, the secret is not set up.
    """
    secret = repository.secret
    provider = repository.provider
    key = (
        repository.id, permission, provider.type, provider.uri, provider.api_uri, repository.repo_path,
        secret.key, secret.namespace, secret.label,
    )
    with _sessions_lock:
        if key not in _sessions or _session_secret_times[key] != secret.updated_at:
            # Plain values, not the request's database objects: they are gone when the token is minted again, later
            # and on another thread
            repository_id, repo_path = repository.id, repository.repo_path
            provider_type, uri, api_uri = provider.type, provider.uri, provider.api_uri
            secret_key, namespace, label = secret.key, secret.namespace, secret.label
            k8s = get_kubernetes()

            def mint() -> tuple[str, datetime | None]:
                data = k8s.read_secret(secret_key, namespace).data or {}
                values = {name: KubernetesClient.decode_secret_value(value) for name, value in data.items()}
                try:
                    minted = factory.mint_token(provider_type, uri, api_uri, repo_path, values, permission)
                except factory.MissingCredential as e:
                    raise InvalidRequest(f"Secret {label} holds no git credential: {e}", HTTPStatus.CONFLICT) from e
                if minted.secret_updates:
                    # The provider's own changes (Gitea's new refresh token) are saved before the token is
                    k8s.patch_secret_data(secret_key, namespace, minted.secret_updates)
                return minted.token, minted.expires_at

            _sessions[key] = factory.build_client(
                provider_type, api_uri, mint,
                store=SecretTokenStore(k8s, secret_key, namespace, f"CACHED_TOKEN_{repository_id}_{permission}"),
            )
            _session_secret_times[key] = secret.updated_at
        return _sessions[key]


def repository_token(
    repository: TriggerRepository | ResultsRepository, permission: Permission
) -> tuple[str, datetime]:
    """A token for the repository with the permission, and when it expires (UTC); a static TOKEN is read again then."""
    session = repository_session(repository, permission)
    token = session.access_token
    return token, session.expires_at


def normalise_dir(directory: str) -> str:
    """
    Drops '.' and empty segments and the leading and trailing '/'. A '..' segment is refused,
    as it would let a directory point outside the one it is written under.
    """
    if not isinstance(directory, str):
        raise InvalidRequest("Directory must be a string")
    segments = [s for s in directory.split('/') if s not in ('', '.')]
    if '..' in segments:
        raise InvalidRequest(f"Directory '{directory}' must not contain '..'")
    return '/'.join(segments)


def dirs_overlap(a: str, b: str) -> bool:
    """Whether one directory is the other or inside it. An empty directory is the whole repository."""
    segments_a = [s for s in normalise_dir(a).split('/') if s]
    segments_b = [s for s in normalise_dir(b).split('/') if s]
    shorter = min(len(segments_a), len(segments_b))
    return segments_a[:shorter] == segments_b[:shorter]
