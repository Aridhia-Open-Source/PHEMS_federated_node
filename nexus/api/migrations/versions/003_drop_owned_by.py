"""Drop owned_by: ownership is the manage grant.

Revision ID: 003_drop_owned_by
Revises: 002_node_settings
Create Date: 2026-12-07 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '003_drop_owned_by'
down_revision = '002_node_settings'
branch_labels = None
depends_on = None

TABLES = ('git_providers', 'secrets', 'datasets', 'results_repositories', 'trigger_repositories', 'projects', 'setting_groups')


def upgrade():
    for table in TABLES:
        op.drop_column(table, 'owned_by')


def downgrade():
    for table in TABLES:
        op.add_column(table, sa.Column('owned_by', sa.String(length=255), sa.ForeignKey('users.id'), nullable=True))
