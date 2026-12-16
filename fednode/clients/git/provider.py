"""
The REST API of a git provider as the node uses it: the pull requests of a repository, the files in them, and the
branches and commits that make them. One class per provider (`GitHubClient`, `GiteaClient`) over this base, so the
sensors, the results delivery and fncli handle either the same way (ADR 0010).
"""

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime as dt, timedelta, timezone
from typing import Literal

import requests

from fednode.http import DEFAULT_TIMEOUT, BaseSession, ClientError, RetryAdapter
from fednode.tokens import TokenStore

logger = logging.getLogger(__name__)

MERGE_ATTEMPTS = 10
MERGE_RETRY_SECONDS = 3
TOKEN_REQUEST_TIMEOUT = 10
PROBE_TIMEOUT = 5
MAX_MESSAGE_LENGTH = 200

# What a token may do on the repository: read for a trigger repository, write for a results repository
Permission = Literal["read", "write"]


@dataclass
class MintedToken:
    """A short-lived token for one repository (ADR 0023), and when it expires (UTC)."""
    token: str
    # None for a token that does not expire (a static one)
    expires_at: dt | None
    # Keys to write back to the credential's secret with the token (Gitea's new refresh token)
    secret_updates: dict[str, str] = field(default_factory=dict)


def post_for_token(url: str, **kwargs) -> dict:
    """
    POST to a provider's token endpoint and the JSON answer. A refusal is a ClientError with the provider's own
    message; the request holds credentials, so it is not in it.
    """
    response = requests.post(url, timeout=TOKEN_REQUEST_TIMEOUT, **kwargs)
    if not response.ok:
        try:
            body = response.json()
        except ValueError:
            body = None
        message = body.get("message") if isinstance(body, dict) else None
        raise ClientError(f"{url} answered {response.status_code}: {str(message or response.reason)[:MAX_MESSAGE_LENGTH]}")
    return response.json()


# A static TOKEN does not expire, so a provider session holds it this long in memory and then reads the secret again:
# a rotated or revoked TOKEN is picked up. Longer than reuse_margin, or every request would read the secret.
STATIC_LIFETIME = timedelta(minutes=10)


def parse_time(value: str) -> dt:
    """An aware time: a provider's ISO time, or nexus-api's wire time, which is UTC without an offset"""
    parsed = dt.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class GitProvider(BaseSession, ABC):
    """
    A git provider's API, on one session. A repository is named by its path on the provider (owner/name). A provider
    is what its subclass says about paging and about branches, files and merges; the rest is shared.

    `mint` is the session's login: a repository's short-lived token and when it expires (None for a static one),
    asked for again when the provider refuses the one held (a 401, see `BaseSession`) or it is about to expire. A
    service keeps one session per repository and permission, with the `store` its token is kept in. Without a `mint`
    the session sends no token (a probe, or a client that authenticates some other way).
    """

    keep_cookies = False
    reuse_margin = timedelta(minutes=5)
    unexpiring_lifetime = STATIC_LIFETIME

    # What the provider is called in the log
    name: str
    # The query parameters that list the pull requests most recently updated first
    pulls_order: dict[str, str]
    # The keys of the long-lived credential in a repository's secret that mint_token exchanges for a token
    CREDENTIAL_KEYS: frozenset[str]

    def __init__(
        self,
        base_url: str,
        mint: Callable[[], tuple[str, dt | None]] | None = None,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        store: TokenStore | None = None,
    ):
        super().__init__(RetryAdapter(base_url=base_url.rstrip("/"), timeout=timeout), store=store)
        self._mint = mint
        if mint:
            self.auth_status_codes = frozenset({401})

    def login(self) -> tuple[str, dt | None]:
        return self._mint()

    @classmethod
    @abstractmethod
    def mint_token(
        cls, uri: str, api_uri: str, repo_path: str, credentials: dict[str, str], permission: Permission
    ) -> MintedToken:
        """
        A short-lived token for the repository at repo_path from the credential (the secret's values, holding
        CREDENTIAL_KEYS). uri is the provider's web address, api_uri its API.
        """

    @abstractmethod
    def page_params(self, page: int) -> dict:
        """The query parameters that ask for one page of a list."""

    @abstractmethod
    def is_last_page(self, items: list[dict]) -> bool:
        """Whether this page of pull requests is the last one."""

    @abstractmethod
    def create_branch(self, repo_path: str, new_branch: str, old_branch: str) -> None:
        """Create new_branch from the head of old_branch."""

    @abstractmethod
    def create_file(self, repo_path: str, file_path: str, content: str, message: str, branch: str):
        """Commit a NEW file to branch. Fails if the file exists: modifying is not supported."""

    @abstractmethod
    def get_file_contents(self, repo_path: str, file_path: str, ref: str) -> str:
        """The contents of a file at a given ref."""

    @abstractmethod
    def _merge(self, repo_path: str, pr_number: int) -> None:
        """Ask for the pull request to be merged with a merge commit."""

    def probe(self, path: str) -> requests.Response:
        """
        GET a path under the provider's API with the token, if the session has one, and the response whatever its status, to
        see whether the API answers and accepts the token. An unreachable API is a ClientError.
        """
        return self.get(path, raise_for_status=False, timeout=PROBE_TIMEOUT)

    def get_pull_request(self, repo_path: str, pr_number: int) -> dict:
        """Fetch full PR details for a given PR number."""
        logger.info(f"Fetching PR details for {repo_path} PR #{pr_number}")
        return self.request("GET", f"repos/{repo_path}/pulls/{pr_number}").json()

    def get_pulls(self, repo_path: str, since: str, state: str = "all", merged_only: bool = False) -> list[dict]:
        """
        Fetch the PRs in state (open, closed or all) updated after since, into any base branch (the backend matches
        each assignment's), or with merged_only just those merged after since. Lists PRs most recently updated
        first and filters, rather than searching: GitHub's search API allows 30 requests a minute and its index
        lags, which could let the cursor pass a PR before it is found, and Gitea has no search API.
        """
        logger.info(f"Fetching {state} PRs for {repo_path}, updated after {since}")

        since_dt = parse_time(since)
        page = 1
        results = []
        while True:
            items = self.request(
                "GET", f"repos/{repo_path}/pulls",
                params={"state": state, **self.pulls_order, **self.page_params(page)},
            ).json()
            logger.info(f"Fetched {len(items)} {state} PRs from {self.name} for repository {repo_path} (page {page})")

            for item in items:
                # updated_at is never before merged_at, so nothing older can be newly merged
                if parse_time(item["updated_at"]) <= since_dt:
                    return results
                if not merged_only or (item["merged_at"] and parse_time(item["merged_at"]) > since_dt):
                    results.append(item)

            if self.is_last_page(items):
                return results
            page += 1

    def get_pull_request_files(self, repo_path: str, pr_number: int) -> list[dict]:
        """Fetch the files changed in a PR, page by page until an empty one."""
        logger.info(f"Fetching pull request files for {repo_path} PR #{pr_number}")

        page = 1
        files = []
        while True:
            items = self.request(
                "GET", f"repos/{repo_path}/pulls/{pr_number}/files", params=self.page_params(page)
            ).json()
            logger.info(f"Fetched {len(items)} files from {self.name} for PR #{pr_number} (page {page})")
            if not items:
                return files
            files.extend(items)
            page += 1

    def get_default_branch(self, repo_path: str) -> str:
        """The repository's default branch, the one results pull requests go into."""
        return self.request("GET", f"repos/{repo_path}").json()["default_branch"]

    def create_pull_request(
        self, repo_path: str, head_branch: str, base_branch: str, title: str, body: str
    ) -> dict:
        """Create a pull request from head_branch into base_branch."""
        logger.info(f"Creating PR {head_branch} -> {base_branch} in {repo_path}")
        return self.request(
            "POST",
            f"repos/{repo_path}/pulls",
            json={"title": title, "body": body, "head": head_branch, "base": base_branch},
        ).json()

    def merge_pull_request(self, repo_path: str, pr_number: int) -> None:
        """Merge the pull request with a merge commit. Retries on 405 (mergeability computing)."""
        logger.info(f"Merging PR #{pr_number} in {repo_path}")
        for attempt in range(1, MERGE_ATTEMPTS + 1):
            try:
                self._merge(repo_path, pr_number)
                return
            except requests.HTTPError as e:
                if e.response.status_code != 405 or attempt == MERGE_ATTEMPTS:
                    raise
                logger.info(f"Merge returned 405, retrying (attempt {attempt}/{MERGE_ATTEMPTS})")
                time.sleep(MERGE_RETRY_SECONDS)
