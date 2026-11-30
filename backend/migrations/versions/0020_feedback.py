"""Customer feedback: "How did we do?" emails with a one-time rating link, and the company's review page

Revision ID: 0020_feedback
Revises: 0019_crews
Create Date: 2026-11-30 09:48:39.747249

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0020_feedback'
down_revision = '0019_crews'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('feedback_request',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('service_record_id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=150), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('send_after', sa.DateTime(), nullable=False),
    sa.Column('sent_at', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('answered_at', sa.DateTime(), nullable=True),
    sa.Column('review_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_feedback_request_company_id_company')),
    sa.ForeignKeyConstraint(['customer_id'], ['customer.id'], name=op.f('fk_feedback_request_customer_id_customer')),
    sa.ForeignKeyConstraint(['job_id'], ['job.id'], name=op.f('fk_feedback_request_job_id_job')),
    sa.ForeignKeyConstraint(['review_id'], ['review.id'], name=op.f('fk_feedback_request_review_id_review')),
    sa.ForeignKeyConstraint(['service_record_id'], ['service_record.id'], name=op.f('fk_feedback_request_service_record_id_service_record')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_feedback_request')),
    sa.UniqueConstraint('job_id', name=op.f('uq_feedback_request_job_id')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_feedback_request_token_hash'))
    )
    with op.batch_alter_table('feedback_request', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_feedback_request_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_feedback_request_customer_id'), ['customer_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_feedback_request_send_after'), ['send_after'], unique=False)

    with op.batch_alter_table('company', schema=None) as batch_op:
        batch_op.add_column(sa.Column('feedback_enabled', sa.Boolean(), server_default='1', nullable=False))
        batch_op.add_column(sa.Column('feedback_delay_days', sa.Integer(), server_default='1', nullable=False))
        batch_op.add_column(sa.Column('review_link', sa.String(length=500), nullable=True))



def downgrade():
    with op.batch_alter_table('company', schema=None) as batch_op:
        batch_op.drop_column('review_link')
        batch_op.drop_column('feedback_delay_days')
        batch_op.drop_column('feedback_enabled')

    with op.batch_alter_table('feedback_request', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_feedback_request_send_after'))
        batch_op.drop_index(batch_op.f('ix_feedback_request_customer_id'))
        batch_op.drop_index(batch_op.f('ix_feedback_request_company_id'))

    op.drop_table('feedback_request')
