"""index for a company's newest jobs

Revision ID: 0036_job_list_index
Revises: 0035_assistant
Create Date: 2026-12-26 09:00:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = '0036_job_list_index'
down_revision = '0035_assistant'
branch_labels = None
depends_on = None


def upgrade():
    op.create_index('ix_job_company_id_id', 'job', ['company_id', 'id'], unique=False)


def downgrade():
    op.drop_index('ix_job_company_id_id', table_name='job')
