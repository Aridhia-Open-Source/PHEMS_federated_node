"""
Node settings: named JSON values for the whole node, named by area (sensor.<name>, results.*, tasks.*). nexus-api
stores them and never reads their names; the services that use them do (Dagster's settings_sync sensor turns each sensor
on or off from its sensor.<name> row's enabled, or the chart default when it has none). A setting's group is
its name before the first dot (setting_groups); the checks are on the group (ADR 0037): reading needs read, changing
the value or enabled needs operate, creating or removing a setting needs write. A disabled setting stays in the list;
whoever reads it treats it as unset.
- GET /global/settings
- POST /global/settings
- GET /global/settings/<name>
- PUT /global/settings/<name>
- DELETE /global/settings/<name>
"""
import inspect
from http import HTTPStatus

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_

from app.database.base_model import db
from app.dtos.node_setting import NewNodeSettingRequest, NodeSettingDTO, NodeSettingRequest
from app.helpers.exceptions import DBRecordNotFoundError, InvalidRequest
from app.helpers.wrappers import Caller, get_caller
from app.models.node_setting import NodeSetting
from app.models.setting_group import SettingGroup
from app.rules.authz import Access, Action, Listing, Readable, require

router = APIRouter(prefix='/global/settings', tags=["settings"])
session = db.session


def _on_group(action: Action):
    """The check of a setting's route: the action on the group the setting's name starts with."""
    return Depends(Access(model=SettingGroup, action=action, param="name", key_type=str))


class WriteNewSetting(Access):
    """The check of POST /global/settings: write on the group the new setting's name starts with. Returns the body."""

    def __init__(self):
        super().__init__(action=Action.WRITE, model=SettingGroup, param="name", key_type=str)
        self.__signature__ = inspect.Signature([
            inspect.Parameter("req", inspect.Parameter.KEYWORD_ONLY, annotation=NewNodeSettingRequest),
            inspect.Parameter(
                "caller", inspect.Parameter.KEYWORD_ONLY, default=Depends(get_caller), annotation=Caller,
            ),
        ])

    def __call__(self, req: NewNodeSettingRequest, caller: Caller):
        require(caller, self.action, SettingGroup.for_setting(req.name))
        return req


def _get_setting(name: str) -> NodeSetting:
    setting = session.get(NodeSetting, name)
    if setting is None:
        raise DBRecordNotFoundError(f"Setting {name} does not exist")
    return setting


@router.get('', response_model=list[NodeSettingDTO])
def get_settings(
    *, listing: Listing = Depends(Readable(SettingGroup)),
    group: str | None = Query(None, description="Only the settings in this group"),
):
    """
    GET /global/settings — every setting in the groups the caller may read, by name; ?group=<name> keeps one group
    """
    groups = [g for g in listing.rows(SettingGroup.query) if group is None or g.name == group]
    if not groups:
        return []
    query = NodeSetting.query.filter(or_(*(NodeSetting.name.like(f"{g.name}.%") for g in groups)))
    return [NodeSettingDTO.from_model(s) for s in query.order_by(NodeSetting.name)]


@router.post('', response_model=NodeSettingDTO, status_code=HTTPStatus.CREATED)
def post_setting(req: NewNodeSettingRequest = Depends(WriteNewSetting()), caller: Caller = Depends(get_caller)):
    """
    POST /global/settings — create a setting (write on its group; 404 if its name starts with no group, 409 if it
    exists).
    Body: {"name": "sensor.task_launcher_sensor", "value": <any JSON value>, "enabled": true}. enabled defaults to true.
    """
    if session.get(NodeSetting, req.name) is not None:
        raise InvalidRequest(f"Setting {req.name} already exists", HTTPStatus.CONFLICT)
    setting = NodeSetting(name=req.name, value=req.value, enabled=req.enabled, updated_by_id=caller.user.id)
    setting.add()
    return NodeSettingDTO.from_model(setting)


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
    create it (write on its group; 404 if its name starts with no group; 422 without a value).
    Body: {"value": <any JSON value>, "enabled": true}. Both are optional for a setting that exists.
    """
    setting = session.get(NodeSetting, name)
    if setting is None:
        require(caller, Action.WRITE, group)
        if "value" not in req.model_fields_set:
            raise InvalidRequest(f"Setting {name} does not exist: a new setting needs a value",
                                 HTTPStatus.UNPROCESSABLE_ENTITY)
        setting = NodeSetting(name=name)
    if "value" in req.model_fields_set:
        setting.value = req.value
    if req.enabled is not None:
        setting.enabled = req.enabled
    setting.updated_by_id = caller.user.id
    setting.add()
    return NodeSettingDTO.from_model(setting)


@router.delete('/{name}', status_code=HTTPStatus.NO_CONTENT, dependencies=[_on_group(Action.MANAGE)])
def delete_setting(name: str):
    """
    DELETE /global/settings/<name> — remove the setting (manage on its group); whoever reads it then uses its own
    default.
    """
    _get_setting(name).delete()
