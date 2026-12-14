"""
results repository endpoints, global: a project is assigned one under
/projects/<id>/repositories/results (see projects_api.py). Create, edit and delete are admin
only. Deleting one is a soft delete, refused with a 409 naming the projects it is assigned to unless ?force=true. A secret_label naming a disabled secret is a 400 on POST and PATCH.
- GET /global/repositories/results
- GET /global/repositories/results/<id>
- POST /global/repositories/results
- PATCH /global/repositories/results/<id>
- DELETE /global/repositories/results/<id>
- POST /global/repositories/results/<id>/token
- GET /global/repositories/results/<id>/healthcheck
"""
from http import HTTPStatus

from fastapi import APIRouter, Body, Depends

from app.dtos.git_token import GitTokenDTO, GitTokenRequest
from app.dtos.repository_uri import RepositoryPatchRequest, RepositoryRequest
from app.dtos.results_repository import ResultsRepositoryDTO
from app.database.base_model import db
from app.helpers.exceptions import InvalidRequest
from app.helpers.git import repository_token
from app.rules.ownership import set_creator
from app.database.soft_delete import delete_global
from app.models.project_results_repository import ProjectResultsRepository
from app.rules.authz import Access, Action, Global, Listing, Readable, require, require_each
from app.helpers.wrappers import Caller, get_caller
from app.models.git_provider import GitProvider
from app.models.results_repository import ResultsRepository
from app.models.secret import Secret
from app.dtos.healthcheck import RepositoryConnectionDTO
from app.health.repositories import prepare_repository_health

router = APIRouter(
    prefix='/global/repositories/results', tags=["results_repositories"]
)
session = db.session


@router.get('', response_model=list[ResultsRepositoryDTO])
def get_repositories(*, listing: Listing = Depends(Readable(ResultsRepository))):
    """
    GET /global/repositories/results/ — list the repositories the caller may read
    """
    query = ResultsRepository.query.order_by(ResultsRepository.id)
    return [ResultsRepositoryDTO.from_model(r) for r in listing.rows(query)]


@router.get('/{repo_id}', response_model=ResultsRepositoryDTO)
def get_repository(*, repo: ResultsRepository = Depends(Access(model=ResultsRepository, action=Action.READ))):
    """
    GET /global/repositories/results/<id> — get a single repository
    """
    return ResultsRepositoryDTO.from_model(repo)


@router.post('/{repo_id}/token', response_model=GitTokenDTO)
def post_token(
    req: GitTokenRequest = Body(default_factory=GitTokenRequest),
    repo: ResultsRepository = Depends(Access(model=ResultsRepository, action=Action.SYSTEM)),
):
    """
    POST /global/repositories/results/<id>/token — a short-lived write token for the repository, minted from the
    credential in its secret or taken from the secret's cache (helpers/git.py). Refused with 403 when the
    repository, its provider or its secret is disabled or revoked and, when a project_id is sent, the project or
    its resource for the repository is revoked (deleted counts as revoked) or the project has none; a disabled
    project or resource still gets a token. Dagster asks at the moment of use.
    Body: {"project_id": int | null}
    Responds with token and expires_at (UTC).
    """
    assignment = None if req.project_id is None else ProjectResultsRepository.latest(req.project_id, repo.id)
    repo.require_token_allowed(req.project_id, assignment)
    token, expires_at = repository_token(repo, repo.TOKEN_PERMISSION)
    return GitTokenDTO(token=token, expires_at=expires_at)


@router.delete('/{repo_id}', status_code=HTTPStatus.NO_CONTENT)
def delete_repository(
    force: bool = False, *, repo: ResultsRepository = Depends(Access(model=ResultsRepository, action=Action.MANAGE)),
    caller: Caller = Depends(get_caller),
):
    """
    DELETE /global/repositories/%s/<id> — soft delete the repository. A 409 names the projects it is assigned to, unless ?force=true, which also revokes and deletes their project resources: the caller needs write on each of those projects.
    """
    if force:
        require_each(caller, Action.WRITE, [assignment.project for assignment in repo.project_assignments])
    delete_global(repo, repo.project_assignments, force)


@router.post(
    '', status_code=HTTPStatus.CREATED, response_model=ResultsRepositoryDTO,
    dependencies=[Depends(Access(model=Global, action=Action.WRITE))],
)
def post_repository(req: RepositoryRequest, caller: Caller = Depends(get_caller)):
    """
    POST /global/repositories/results/ — create a new repository, assigned to no project yet. project_id
    and target_dir are not accepted, results repositories are global: assign one with
    PUT /projects/<id>/repositories/results/<repository id>
    """
    provider = GitProvider.get_by_request_id(req.provider_id)
    secret = Secret.get_enabled_by_label(req.secret_label)

    repo = ResultsRepository(
        provider_id=provider.id,
        repo_path=req.repo_path,
        secret_id=secret.id,
        enabled=req.enabled,
    )
    if ResultsRepository.query.filter_by(provider_id=provider.id, repo_path=repo.repo_path).first():
        raise InvalidRequest(
            f"Results repository {provider.uri}/{repo.repo_path} already exists", code=HTTPStatus.CONFLICT
        )
    set_creator(repo, caller)
    repo.add()

    return ResultsRepositoryDTO.from_model(repo)


@router.patch('/{repo_id}', response_model=ResultsRepositoryDTO)
def patch_repository(
    req: RepositoryPatchRequest, *, caller: Caller = Depends(get_caller),
    repo: ResultsRepository = Depends(Access(model=ResultsRepository, action=Action.OPERATE)),
):
    """
    PATCH /global/repositories/results/<id> — update repository. The tasks created
    before are pinned to the old setup and fail instead of running against the new one. A disabled secret cannot be
    named (400), unless it is the one already in use. Enabling the repository is a 409 while its secret (the new one,
    if secret_label is also sent) is disabled or deleted. `revoked` (a boolean) withdraws the repository from every
    project at once, or restores it, and does not change `enabled`: see Task.revoked_resources. Switching `enabled` alone needs operate; any other field needs write.
    """

    sent = req.model_fields_set
    if not sent:
        raise InvalidRequest("No fields provided to update")
    if not sent <= {'enabled'}:
        require(caller, Action.WRITE, repo)

    secret = repo.secret
    if 'secret_label' in sent:
        secret = Secret.get_enabled_by_label(req.secret_label, repo.secret_id)
    if 'enabled' in sent and req.enabled:
        secret.require_usable()
    repo.secret_id = secret.id

    if 'enabled' in sent:
        repo.enabled = req.enabled

    if 'revoked' in sent:
        repo.revoked = req.revoked

    if 'provider_id' in sent:
        provider = GitProvider.get_by_request_id(req.provider_id)
        if ResultsRepository.query.filter(
            ResultsRepository.provider_id == provider.id, ResultsRepository.repo_path == repo.repo_path, ResultsRepository.id != repo.id
        ).first():
            raise InvalidRequest(
                f"Results repository {provider.uri}/{repo.repo_path} already exists", code=HTTPStatus.CONFLICT
            )
        repo.provider_id = provider.id

    session.commit()
    return ResultsRepositoryDTO.from_model(repo)


@router.get('/{repository_id}/healthcheck', response_model=RepositoryConnectionDTO)
def results_repository_healthcheck(
    *,
    repository: ResultsRepository = Depends(Access(model=ResultsRepository, action=Action.READ, param="repository_id")),
):
    """
    GET /global/repositories/results/<repository_id>/healthcheck endpoint. Whether the repository
    can be reached with its own secret.
    """
    return prepare_repository_health(repository)()
