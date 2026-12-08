"""
A group of node settings: the area a setting's name starts with, before its first dot (sensor in sensor.<name>).
The group is the record the settings' access is checked on (Cedar type Setting, ADR 0037): grants on a group give
read, operate (on or off, values), write (add or remove settings, rename a custom group) or manage (grants, delete).
The built-in groups are created by the migration and are never renamed or deleted.
"""
import sqlalchemy as sa

from app.database.base_model import BaseModel, db
from app.helpers.exceptions import DBRecordNotFoundError
from app.models import sqla_column
from app.models.user import GrantableMixin

BUILTIN_GROUPS = ('sensor', 'results', 'tasks')


def group_name(setting_name: str) -> str:
    """The group a setting is in: its name before the first dot."""
    return setting_name.partition('.')[0]


class SettingGroup(GrantableMixin, db.Model, BaseModel):
    """One group of settings, by name."""
    authz_type = 'Setting'
    __tablename__ = 'setting_groups'

    id = sa.Column(sa.Integer, primary_key=True, autoincrement=True)
    name = sa.Column(sa.String(253), nullable=False)
    # A built-in group is never renamed or deleted
    builtin = sa.Column(sa.Boolean, nullable=False, default=False, server_default=sa.false())
    created_at = sqla_column.created_at()

    __table_args__ = (sa.UniqueConstraint('name', name='uq_setting_groups_name'),)

    @classmethod
    def for_setting(cls, setting_name: str) -> "SettingGroup":
        """The group the setting's name starts with, 404 if there is none."""
        group = cls.query.filter(cls.name == group_name(setting_name)).one_or_none()
        if group is None:
            raise DBRecordNotFoundError(f"Setting {setting_name} is in no setting group")
        return group

    def __repr__(self):
        return f'<SettingGroup ({self.name})>'
