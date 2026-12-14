"""
Node settings: named JSON values that hold for the whole node, named by area (sensor.<name>, results.*, tasks.*).
nexus-api stores them and never reads their names; the services that use them do (Dagster's settings_sync sensor reads
sensor.<name>). A row is seeded from the chart (seed_settings.py), written by an admin, or written by the nexus
operator from a Setting resource. Its group (setting_groups) is the part of its name before the first dot. A disabled row is
treated by whoever reads it as unset.
"""
import sqlalchemy as sa
from sqlalchemy.orm import relationship

from app.database.base_model import BaseModel, db
from app.models import sqla_column


class NodeSetting(db.Model, BaseModel):
    """One setting, by name."""
    __tablename__ = 'node_settings'

    name = sa.Column(sa.String(253), primary_key=True)
    value = sa.Column(sa.JSON, nullable=False)
    enabled = sa.Column(sa.Boolean, nullable=False, default=True, server_default=sa.true())
    # None for a row seeded from the chart
    updated_by_id = sa.Column('updated_by', sa.String(255), sa.ForeignKey('users.id'), nullable=True)
    updated_by = relationship("User", foreign_keys=[updated_by_id])
    updated_at = sqla_column.updated_at()
