from typing import Any

from pydantic import BaseModel, ConfigDict

from app.dtos.base import DTO, WireDatetime
from app.dtos.user import UserRefDTO


class NodeSettingDTO(DTO):
    name: str
    value: Any
    enabled: bool
    updated_by: UserRefDTO | None
    updated_at: WireDatetime


class NodeSettingRequest(BaseModel):
    """A setting's new value (any JSON value, left as it is if not sent) and, if sent, whether it is enabled."""
    model_config = ConfigDict(extra="forbid")

    value: Any = None
    enabled: bool | None = None


class NewNodeSettingRequest(NodeSettingRequest):
    """A new setting: its name, value and whether it is enabled (default true)."""
    name: str
    value: Any
    enabled: bool = True
