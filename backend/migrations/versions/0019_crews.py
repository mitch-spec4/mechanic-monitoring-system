"""Crew jobs (a lead and crew members) and staff-only notes on equipment

Revision ID: 0019_crews
Revises: 0018_removed_people
Create Date: 2026-11-30 09:39:04.089576

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0019_crews'
down_revision = '0018_removed_people'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('equipment_note',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('machine_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_equipment_note_company_id_company')),
    sa.ForeignKeyConstraint(['machine_id'], ['machine.id'], name=op.f('fk_equipment_note_machine_id_machine')),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], name=op.f('fk_equipment_note_user_id_user')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_equipment_note'))
    )
    with op.batch_alter_table('equipment_note', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_equipment_note_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_equipment_note_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_equipment_note_machine_id'), ['machine_id'], unique=False)

    op.create_table('job_crew_member',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('added_by', sa.Integer(), nullable=True),
    sa.Column('added_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['added_by'], ['user.id'], name=op.f('fk_job_crew_member_added_by_user')),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], name=op.f('fk_job_crew_member_job_id_job')),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], name=op.f('fk_job_crew_member_user_id_user')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_job_crew_member')),
    sa.UniqueConstraint('job_id', 'user_id', name='uq_job_crew_member')
    )
    with op.batch_alter_table('job_crew_member', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_job_crew_member_job_id'), ['job_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_job_crew_member_user_id'), ['user_id'], unique=False)



def downgrade():
    with op.batch_alter_table('job_crew_member', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_job_crew_member_user_id'))
        batch_op.drop_index(batch_op.f('ix_job_crew_member_job_id'))

    op.drop_table('job_crew_member')
    with op.batch_alter_table('equipment_note', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_equipment_note_machine_id'))
        batch_op.drop_index(batch_op.f('ix_equipment_note_created_at'))
        batch_op.drop_index(batch_op.f('ix_equipment_note_company_id'))

    op.drop_table('equipment_note')
