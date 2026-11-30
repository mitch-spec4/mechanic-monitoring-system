"""Custom fields on jobs, equipment and customers, and custom job statuses

Revision ID: 0025_custom_fields
Revises: 0024_automations
Create Date: 2026-11-30 10:57:06.077172

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0025_custom_fields'
down_revision = '0024_automations'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('custom_field',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('entity', sa.String(length=12), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('options', sa.JSON(), nullable=False),
    sa.Column('customer_visible', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_custom_field_company_id_company')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_custom_field')),
    sa.UniqueConstraint('company_id', 'entity', 'label', name='uq_custom_field_company_entity_label')
    )
    with op.batch_alter_table('custom_field', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_custom_field_company_id'), ['company_id'], unique=False)

    op.create_table('custom_status',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('core_status', sa.String(length=40), nullable=False),
    sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_custom_status_company_id_company')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_custom_status')),
    sa.UniqueConstraint('company_id', 'name', name='uq_custom_status_company_name')
    )
    with op.batch_alter_table('custom_status', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_custom_status_company_id'), ['company_id'], unique=False)

    with op.batch_alter_table('customer', schema=None) as batch_op:
        batch_op.add_column(sa.Column('custom', sa.JSON(), server_default='{}', nullable=False))

    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.add_column(sa.Column('custom', sa.JSON(), server_default='{}', nullable=False))
        batch_op.add_column(sa.Column('custom_status_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_job_custom_status_id_custom_status'), 'custom_status', ['custom_status_id'], ['id'])

    with op.batch_alter_table('machine', schema=None) as batch_op:
        batch_op.add_column(sa.Column('custom', sa.JSON(), server_default='{}', nullable=False))



def downgrade():
    with op.batch_alter_table('machine', schema=None) as batch_op:
        batch_op.drop_column('custom')

    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_job_custom_status_id_custom_status'), type_='foreignkey')
        batch_op.drop_column('custom_status_id')
        batch_op.drop_column('custom')

    with op.batch_alter_table('customer', schema=None) as batch_op:
        batch_op.drop_column('custom')

    with op.batch_alter_table('custom_status', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_custom_status_company_id'))

    op.drop_table('custom_status')
    with op.batch_alter_table('custom_field', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_custom_field_company_id'))

    op.drop_table('custom_field')
