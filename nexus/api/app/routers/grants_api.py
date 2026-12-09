"""
Grants on projects and global records (ADR 0037). Each record path gets:
- GET <record path>/grants: lists the record's grants
- POST <record path>/grants: adds one (409 on a duplicate)
- DELETE <record path>/grants/{grant_id}: removes one
Only a manage holder or SuperUser changes a record's grants; a deny is a 409 naming the record. Checked through
Cedar (Access(model=..., action=Action.MANAGE)).
Listing them is a read, checked with the other reads.
"""
from http import HTTPStatus

from fastapi import APIRouter, Depends

from app.dtos.grant import GrantDTO, GrantRequest
from app.rules.authz import Access, Action
from app.database.base_model import db
from app.helpers.exceptions import DBRecordNotFoundError, InvalidRequest
from app.dtos.caller import Caller
from app.helpers.wrappers import get_caller
from app.models.dataset import Dataset
from app.models.git_provider import GitProvider
from app.models.grant import Grant
from app.models.project import Project
from app.models.results_repository import ResultsRepository
from app.models.secret import Secret
from app.models.setting_group import SettingGroup
from app.models.trigger_repository import TriggerRepository
from app.models.user import GrantableMixin


def _grants_router(prefix: str, tag: str, model: type[GrantableMixin]) -> APIRouter:
    """
    The grant routes of one record path. Reading them needs read on the record, changing them manage.
    """
    router = APIRouter(prefix=prefix, tags=[tag])
    read = Access(model=model, action=Action.READ)
    manage = Access(model=model, action=Action.MANAGE)

    @router.get('/grants', response_model=list[GrantDTO])
    def get_grants(record: GrantableMixin = Depends(read)):
        """The record's grants, oldest first."""
        return [GrantDTO.from_model(grant) for grant in db.session.scalars(Grant.of(record).order_by(Grant.id))]

    @router.post('/grants', status_code=HTTPStatus.CREATED, response_model=GrantDTO)
    def post_grant(req: GrantRequest, record: GrantableMixin = Depends(manage), caller: Caller = Depends(get_caller)):
        """Adds a grant. Body: {"relation": "read", "subject_type": "group", "subject_id": "/studies/uc1",
        "expires_at": "2027-01-01T00:00:00Z"}; expires_at is optional."""
        duplicate = db.session.scalars(Grant.of(record).where(
            Grant.relation == req.relation, Grant.subject_type == req.subject_type, Grant.subject_id == req.subject_id,
        )).first()
        if duplicate is not None:
            raise InvalidRequest(f"{duplicate!r} already exists", HTTPStatus.CONFLICT)
        grant = Grant(
            object_type=record.authz_type, object_id=record.id, created_by_id=caller.user.id, **req.model_dump(),
        )
        grant.add()
        return GrantDTO.from_model(grant)

    @router.delete('/grants/{grant_id}', status_code=HTTPStatus.NO_CONTENT)
    def delete_grant(grant_id: int, record: GrantableMixin = Depends(manage)):
        """Removes a grant."""
        grant = db.session.scalars(Grant.of(record).where(Grant.id == grant_id)).first()
        if grant is None:
            raise DBRecordNotFoundError(f"Grant {grant_id} does not exist on {record!r}")
        grant.delete()

    return router


routers = (
    _grants_router('/projects/{project_id}', 'projects', Project),
    _grants_router('/global/datasets/{dataset_id}', 'datasets', Dataset),
    _grants_router('/global/providers/{provider_id}', 'git_providers', GitProvider),
    _grants_router('/global/secrets/{label}', 'secrets', Secret),
    _grants_router('/global/repositories/triggers/{repo_id}', 'trigger_repositories', TriggerRepository),
    _grants_router('/global/repositories/results/{repo_id}', 'results_repositories', ResultsRepository),
    _grants_router('/global/settings/groups/{group_id}', 'setting_groups', SettingGroup),
)
