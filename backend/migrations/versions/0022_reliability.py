"""Reliability: failure codes (problem, cause, action) on jobs, and equipment downtime

Revision ID: 0022_reliability
Revises: 0021_meters
Create Date: 2026-11-30 10:11:50.360369

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0022_reliability'
down_revision = '0021_meters'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('failure_code',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('label', sa.String(length=120), nullable=False),
    sa.Column('active', sa.Boolean(), server_default='1', nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_failure_code_company_id_company')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_failure_code')),
    sa.UniqueConstraint('company_id', 'kind', 'label', name='uq_failure_code_company_kind_label')
    )
    with op.batch_alter_table('failure_code', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_failure_code_company_id'), ['company_id'], unique=False)

    op.create_table('downtime',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('machine_id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('ended_at', sa.DateTime(), nullable=True),
    sa.Column('note', sa.String(length=300), nullable=True),
    sa.Column('recorded_by', sa.Integer(), nullable=True),
    sa.Column('ended_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_downtime_company_id_company')),
    sa.ForeignKeyConstraint(['ended_by'], ['user.id'], name=op.f('fk_downtime_ended_by_user')),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], name=op.f('fk_downtime_job_id_job')),
    sa.ForeignKeyConstraint(['machine_id'], ['machine.id'], name=op.f('fk_downtime_machine_id_machine')),
    sa.ForeignKeyConstraint(['recorded_by'], ['user.id'], name=op.f('fk_downtime_recorded_by_user')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_downtime'))
    )
    with op.batch_alter_table('downtime', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_downtime_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_downtime_ended_at'), ['ended_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_downtime_job_id'), ['job_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_downtime_machine_id'), ['machine_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_downtime_started_at'), ['started_at'], unique=False)

    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.add_column(sa.Column('failure_problem_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('failure_cause_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('failure_action_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_job_failure_problem_id_failure_code'), 'failure_code', ['failure_problem_id'], ['id'])
        batch_op.create_foreign_key(batch_op.f('fk_job_failure_action_id_failure_code'), 'failure_code', ['failure_action_id'], ['id'])
        batch_op.create_foreign_key(batch_op.f('fk_job_failure_cause_id_failure_code'), 'failure_code', ['failure_cause_id'], ['id'])



def downgrade():
    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_job_failure_cause_id_failure_code'), type_='foreignkey')
        batch_op.drop_constraint(batch_op.f('fk_job_failure_action_id_failure_code'), type_='foreignkey')
        batch_op.drop_constraint(batch_op.f('fk_job_failure_problem_id_failure_code'), type_='foreignkey')
        batch_op.drop_column('failure_action_id')
        batch_op.drop_column('failure_cause_id')
        batch_op.drop_column('failure_problem_id')

    with op.batch_alter_table('downtime', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_downtime_started_at'))
        batch_op.drop_index(batch_op.f('ix_downtime_machine_id'))
        batch_op.drop_index(batch_op.f('ix_downtime_job_id'))
        batch_op.drop_index(batch_op.f('ix_downtime_ended_at'))
        batch_op.drop_index(batch_op.f('ix_downtime_company_id'))

    op.drop_table('downtime')
    with op.batch_alter_table('failure_code', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_failure_code_company_id'))

    op.drop_table('failure_code')
