from pydantic import BaseModel, ConfigDict, Field

from app.dtos.base import DTO, WireDatetime
from app.dtos.user import UserRefDTO
from app.models.setting_group import SettingGroup

# What a group name may be: lower case, no dot (the first dot ends a setting's group)
NAME_PATTERN = r"^[a-z][a-z0-9_-]*$"


class SettingGroupDTO(DTO):
    id: int
    name: str
    builtin: bool
    created_at: WireDatetime
    created_by: UserRefDTO | None
    owned_by: UserRefDTO | None


class SettingGroupRequest(BaseModel):
    """A setting group's name, for a create and a rename."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN, max_length=253)
