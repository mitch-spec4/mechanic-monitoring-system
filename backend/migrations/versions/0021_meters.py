"""Meters on equipment and their readings; maintenance plans by date, by reading or whichever comes first

Revision ID: 0021_meters
Revises: 0020_feedback
Create Date: 2026-11-30 09:59:37.118577

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0021_meters'
down_revision = '0020_feedback'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('meter',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('machine_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('unit', sa.String(length=10), nullable=False),
    sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_meter_company_id_company')),
    sa.ForeignKeyConstraint(['machine_id'], ['machine.id'], name=op.f('fk_meter_machine_id_machine')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meter')),
    sa.UniqueConstraint('machine_id', 'name', name='uq_meter_machine_name')
    )
    with op.batch_alter_table('meter', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meter_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meter_machine_id'), ['machine_id'], unique=False)

    op.create_table('meter_reading',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('meter_id', sa.Integer(), nullable=False),
    sa.Column('value', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('reading_at', sa.DateTime(), nullable=False),
    sa.Column('is_reset', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('recorded_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_meter_reading_company_id_company')),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], name=op.f('fk_meter_reading_job_id_job')),
    sa.ForeignKeyConstraint(['meter_id'], ['meter.id'], name=op.f('fk_meter_reading_meter_id_meter')),
    sa.ForeignKeyConstraint(['recorded_by'], ['user.id'], name=op.f('fk_meter_reading_recorded_by_user')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_meter_reading'))
    )
    with op.batch_alter_table('meter_reading', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_meter_reading_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meter_reading_job_id'), ['job_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meter_reading_meter_id'), ['meter_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_meter_reading_reading_at'), ['reading_at'], unique=False)

    with op.batch_alter_table('maintenance_plan', schema=None) as batch_op:
        batch_op.add_column(sa.Column('trigger', sa.String(length=10), server_default='date', nullable=False))
        batch_op.add_column(sa.Column('meter_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('every_reading', sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column('next_reading', sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.add_column(sa.Column('reminded_reading', sa.Numeric(precision=14, scale=2), nullable=True))
        batch_op.alter_column('every',
               existing_type=sa.INTEGER(),
               nullable=True)
        batch_op.alter_column('unit',
               existing_type=sa.VARCHAR(length=10),
               nullable=True)
        batch_op.alter_column('next_due',
               existing_type=sa.DATE(),
               nullable=True)
        batch_op.create_index(batch_op.f('ix_maintenance_plan_meter_id'), ['meter_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_maintenance_plan_meter_id_meter'), 'meter', ['meter_id'], ['id'])



def downgrade():
    with op.batch_alter_table('maintenance_plan', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_maintenance_plan_meter_id_meter'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_maintenance_plan_meter_id'))
        batch_op.alter_column('next_due',
               existing_type=sa.DATE(),
               nullable=False)
        batch_op.alter_column('unit',
               existing_type=sa.VARCHAR(length=10),
               nullable=False)
        batch_op.alter_column('every',
               existing_type=sa.INTEGER(),
               nullable=False)
        batch_op.drop_column('reminded_reading')
        batch_op.drop_column('next_reading')
        batch_op.drop_column('every_reading')
        batch_op.drop_column('meter_id')
        batch_op.drop_column('trigger')

    with op.batch_alter_table('meter_reading', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meter_reading_reading_at'))
        batch_op.drop_index(batch_op.f('ix_meter_reading_meter_id'))
        batch_op.drop_index(batch_op.f('ix_meter_reading_job_id'))
        batch_op.drop_index(batch_op.f('ix_meter_reading_company_id'))

    op.drop_table('meter_reading')
    with op.batch_alter_table('meter', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_meter_machine_id'))
        batch_op.drop_index(batch_op.f('ix_meter_company_id'))

    op.drop_table('meter')
