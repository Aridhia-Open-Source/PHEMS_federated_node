"""Node settings: named JSON values for the whole node, in setting groups.

Revision ID: 003_node_settings
Revises: 002_drop_owned_by
Create Date: 2026-12-07 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '003_node_settings'
down_revision = '002_drop_owned_by'
branch_labels = None
depends_on = None


OBJECT_TYPES = "'Project', 'Dataset', 'GitProvider', 'Secret', 'TriggerRepository', 'ResultsRepository'"


def upgrade() -> None:
    op.create_table('setting_groups',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('name', sa.String(length=253), nullable=False),
        sa.Column('builtin', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_setting_groups_name')
    )
    op.execute("INSERT INTO setting_groups (name, builtin) VALUES ('sensor', true), ('results', true), ('tasks', true)")
    op.create_table('node_settings',
        sa.Column('name', sa.String(length=253), nullable=False),
        sa.Column('value', sa.JSON(), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('updated_by', sa.String(length=255), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('name')
    )
    op.drop_constraint('ck_grants_object_type', 'grants', type_='check')
    op.create_check_constraint('ck_grants_object_type', 'grants', f"object_type IN ({OBJECT_TYPES}, 'Setting')")


def downgrade() -> None:
    op.execute("DELETE FROM grants WHERE object_type = 'Setting'")
    op.drop_constraint('ck_grants_object_type', 'grants', type_='check')
    op.create_check_constraint('ck_grants_object_type', 'grants', f"object_type IN ({OBJECT_TYPES})")
    op.drop_table('node_settings')
    op.drop_table('setting_groups')
