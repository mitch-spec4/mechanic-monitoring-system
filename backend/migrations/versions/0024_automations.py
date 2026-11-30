"""Workflow automations: rules (trigger, conditions, action) and the log of every run

Revision ID: 0024_automations
Revises: 0023_skills
Create Date: 2026-11-30 10:53:32.473026

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0024_automations'
down_revision = '0023_skills'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('automation_rule',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('trigger', sa.String(length=30), nullable=False),
    sa.Column('conditions', sa.JSON(), nullable=False),
    sa.Column('action', sa.String(length=30), nullable=False),
    sa.Column('params', sa.JSON(), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('preset', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_automation_rule_company_id_company')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_automation_rule')),
    sa.UniqueConstraint('company_id', 'preset', name='uq_automation_rule_company_preset')
    )
    with op.batch_alter_table('automation_rule', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_automation_rule_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_automation_rule_trigger'), ['trigger'], unique=False)

    op.create_table('automation_run',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('rule_id', sa.Integer(), nullable=True),
    sa.Column('trigger', sa.String(length=30), nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('request_id', sa.Integer(), nullable=True),
    sa.Column('outcome', sa.String(length=10), nullable=False),
    sa.Column('detail', sa.String(length=300), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_automation_run_company_id_company')),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], name=op.f('fk_automation_run_job_id_job')),
    sa.ForeignKeyConstraint(['request_id'], ['service_request.id'], name=op.f('fk_automation_run_request_id_service_request')),
    sa.ForeignKeyConstraint(['rule_id'], ['automation_rule.id'], name=op.f('fk_automation_run_rule_id_automation_rule')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_automation_run'))
    )
    with op.batch_alter_table('automation_run', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_automation_run_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_automation_run_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_automation_run_job_id'), ['job_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_automation_run_rule_id'), ['rule_id'], unique=False)



def downgrade():
    with op.batch_alter_table('automation_run', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_automation_run_rule_id'))
        batch_op.drop_index(batch_op.f('ix_automation_run_job_id'))
        batch_op.drop_index(batch_op.f('ix_automation_run_created_at'))
        batch_op.drop_index(batch_op.f('ix_automation_run_company_id'))

    op.drop_table('automation_run')
    with op.batch_alter_table('automation_rule', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_automation_rule_trigger'))
        batch_op.drop_index(batch_op.f('ix_automation_rule_company_id'))

    op.drop_table('automation_rule')
