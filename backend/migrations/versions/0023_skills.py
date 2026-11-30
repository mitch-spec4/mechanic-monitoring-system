"""Smart scheduling: technicians' skills and certificates, and the skills each job type needs

Revision ID: 0023_skills
Revises: 0022_reliability
Create Date: 2026-11-30 10:25:38.005293

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0023_skills'
down_revision = '0022_reliability'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('technician_skill',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('reference', sa.String(length=120), nullable=True),
    sa.Column('expires_on', sa.Date(), nullable=True),
    sa.Column('reminded_for', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_technician_skill_company_id_company')),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], name=op.f('fk_technician_skill_user_id_user')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_technician_skill')),
    sa.UniqueConstraint('user_id', 'name', name='uq_technician_skill_user_name')
    )
    with op.batch_alter_table('technician_skill', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_technician_skill_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_technician_skill_expires_on'), ['expires_on'], unique=False)
        batch_op.create_index(batch_op.f('ix_technician_skill_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('checklist_template', schema=None) as batch_op:
        batch_op.add_column(sa.Column('skills', sa.JSON(), server_default='[]', nullable=False))



def downgrade():
    with op.batch_alter_table('checklist_template', schema=None) as batch_op:
        batch_op.drop_column('skills')

    with op.batch_alter_table('technician_skill', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_technician_skill_user_id'))
        batch_op.drop_index(batch_op.f('ix_technician_skill_expires_on'))
        batch_op.drop_index(batch_op.f('ix_technician_skill_company_id'))

    op.drop_table('technician_skill')
