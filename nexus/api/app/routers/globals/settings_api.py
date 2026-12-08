"""
Node settings: named JSON values for the whole node, named by area (sensor.<name>, results.*, tasks.*). nexus-api
stores them and never reads their names; the services that use them do (Dagster's settings_sync sensor turns each
sensor on or off, and sets its interval, from sensor.<name>). A setting's group is its name before the first dot
(setting_groups); the checks are on the group (ADR 0037): reading needs read, changing the value or enabled needs
operate, creating or removing a setting needs write. A disabled setting stays in the list; whoever reads it treats it
as unset.
- GET /global/settings
- GET /global/settings/<name>
- PUT /global/settings/<name>
- DELETE /global/settings/<name>
"""
from http import HTTPStatus

from fastapi import APIRouter, Depends
from sqlalchemy import or_

from app.database.base_model import db
from app.dtos.node_setting import NodeSettingDTO, NodeSettingRequest
from app.helpers.exceptions import DBRecordNotFoundError
from app.helpers.wrappers import Caller, get_caller
from app.models.node_setting import NodeSetting
from app.models.setting_group import SettingGroup
from app.rules.authz import Access, Action, Listing, Readable, require

router = APIRouter(prefix='/global/settings', tags=["settings"])
session = db.session


def _on_group(action: Action):
    """The check of a setting's route: the action on the group the setting's name starts with."""
    return Depends(Access(model=SettingGroup, action=action, param="name", key_type=str))


def _get_setting(name: str) -> NodeSetting:
    setting = session.get(NodeSetting, name)
    if setting is None:
        raise DBRecordNotFoundError(f"Setting {name} does not exist")
    return setting


@router.get('', response_model=list[NodeSettingDTO])
def get_settings(*, listing: Listing = Depends(Readable(SettingGroup))):
    """
    GET /global/settings — every setting in the groups the caller may read, by name
    """
    groups = listing.rows(SettingGroup.query)
    if not groups:
        return []
    query = NodeSetting.query.filter(or_(*(NodeSetting.name.like(f"{g.name}.%") for g in groups)))
    return [NodeSettingDTO.from_model(s) for s in query.order_by(NodeSetting.name)]


@router.get('/{name}', response_model=NodeSettingDTO, dependencies=[_on_group(Action.READ)])
def get_setting(name: str):
    """
    GET /global/settings/<name> — one setting
    """
    return NodeSettingDTO.from_model(_get_setting(name))


@router.put('/{name}', response_model=NodeSettingDTO)
def put_setting(
    name: str, req: NodeSettingRequest, caller: Caller = Depends(get_caller),
    group: SettingGroup = _on_group(Action.OPERATE),
):
    """
    PUT /global/settings/<name> — replace the setting's value, and its enabled if sent (operate on its group), or
    create it (write on its group; 404 if its name starts with no group).
    Body: {"value": <any JSON value>, "enabled": true}. enabled is optional.
    """
    setting = session.get(NodeSetting, name)
    if setting is None:
        require(caller, Action.WRITE, group)
        setting = NodeSetting(name=name)
    setting.value = req.value
    if req.enabled is not None:
        setting.enabled = req.enabled
    setting.updated_by_id = caller.user.id
    setting.add()
    return NodeSettingDTO.from_model(setting)


@router.delete('/{name}', status_code=HTTPStatus.NO_CONTENT, dependencies=[_on_group(Action.WRITE)])
def delete_setting(name: str):
    """
    DELETE /global/settings/<name> — remove the setting (write on its group); whoever reads it then uses its own
    default.
    """
    _get_setting(name).delete()
