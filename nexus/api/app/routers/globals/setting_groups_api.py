"""
Setting groups (ADR 0037): the area a node setting's name starts with. A group is the record the settings in it are
checked on: grants on it give read, operate (a setting on or off, its value), write (add or remove settings, rename
the group) or manage (its grants, deleting it). The built-in groups (sensor, results, tasks) are never renamed or
deleted (409); a group with settings is not deleted (409). Whoever creates a group manages it.
- GET /global/settings/groups
- GET /global/settings/groups/<id>
- POST /global/settings/groups
- PATCH /global/settings/groups/<id>
- DELETE /global/settings/groups/<id>
"""
from http import HTTPStatus

from fastapi import APIRouter, Depends

from app.database.base_model import db
from app.dtos.setting_group import SettingGroupDTO, SettingGroupRequest
from app.helpers.exceptions import InvalidRequest
from app.helpers.wrappers import Caller, get_caller
from app.models.grant import Grant
from app.models.node_setting import NodeSetting
from app.models.setting_group import SettingGroup
from app.rules.authz import Access, Action, Global, Listing, Readable
from app.rules.ownership import set_creator
from app.rules.state_rules import not_builtin

router = APIRouter(prefix='/global/settings/groups', tags=["setting_groups"])
session = db.session


def _settings_of(group: SettingGroup) -> list[NodeSetting]:
    return NodeSetting.query.filter(NodeSetting.name.like(f"{group.name}.%")).all()


def _check_unique(name: str):
    if SettingGroup.query.filter(SettingGroup.name == name).first():
        raise InvalidRequest(f"Setting group {name} already exists", HTTPStatus.CONFLICT)


@router.get('', response_model=list[SettingGroupDTO])
def get_groups(*, listing: Listing = Depends(Readable(SettingGroup))):
    """
    GET /global/settings/groups — the groups the caller may read, by name
    """
    return [SettingGroupDTO.from_model(g) for g in listing.rows(SettingGroup.query.order_by(SettingGroup.name))]


@router.get('/{group_id}', response_model=SettingGroupDTO)
def get_group(*, group: SettingGroup = Depends(Access(model=SettingGroup, action=Action.READ))):
    """
    GET /global/settings/groups/<id> — one group
    """
    return SettingGroupDTO.from_model(group)


@router.post(
    '', status_code=HTTPStatus.CREATED, response_model=SettingGroupDTO,
    dependencies=[Depends(Access(model=Global, action=Action.WRITE))],
)
def post_group(req: SettingGroupRequest, caller: Caller = Depends(get_caller)):
    """
    POST /global/settings/groups — create a custom group; the name is unique (409). The creator manages it.
    Body: {"name": "lab"}: lower case letters, digits, "_" and "-", no dot.
    """
    _check_unique(req.name)
    group = SettingGroup(name=req.name, builtin=False)
    set_creator(group, caller)
    group.add()
    return SettingGroupDTO.from_model(group)


@router.patch('/{group_id}', response_model=SettingGroupDTO)
def patch_group(
    req: SettingGroupRequest, *, group: SettingGroup = Depends(Access(model=SettingGroup, action=Action.WRITE)),
):
    """
    PATCH /global/settings/groups/<id> — rename a custom group, and the settings in it with it. A built-in group is
    refused (409), so is a name in use (409).
    """
    not_builtin(group.name, group.builtin, "renamed")
    if req.name != group.name:
        _check_unique(req.name)
        for setting in _settings_of(group):
            setting.name = req.name + setting.name.removeprefix(group.name)
        group.name = req.name
    session.commit()
    return SettingGroupDTO.from_model(group)


@router.delete('/{group_id}', status_code=HTTPStatus.NO_CONTENT)
def delete_group(*, group: SettingGroup = Depends(Access(model=SettingGroup, action=Action.MANAGE))):
    """
    DELETE /global/settings/groups/<id> — delete a custom group and its grants. A built-in group is refused (409),
    so is one that still has settings (409).
    """
    not_builtin(group.name, group.builtin, "deleted")
    settings = _settings_of(group)
    if settings:
        raise InvalidRequest(f"Setting group {group.name} still has {len(settings)} settings", HTTPStatus.CONFLICT)
    Grant.delete_for(group)
    group.delete()
