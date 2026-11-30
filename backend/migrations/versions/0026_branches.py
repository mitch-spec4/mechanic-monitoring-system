"""Multiple branches: a branch on technicians, customers, equipment and jobs; existing records go into each company's default branch

Revision ID: 0026_branches
Revises: 0025_custom_fields
Create Date: 2026-11-30 11:12:52.380442

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0026_branches'
down_revision = '0025_custom_fields'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('branch',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('address', sa.String(length=200), nullable=True),
    sa.Column('is_default', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id'], name=op.f('fk_branch_company_id_company')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_branch')),
    sa.UniqueConstraint('company_id', 'name', name='uq_branch_company_name')
    )
    with op.batch_alter_table('branch', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_branch_company_id'), ['company_id'], unique=False)

    with op.batch_alter_table('customer', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_customer_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_customer_branch_id_branch'), 'branch', ['branch_id'], ['id'])

    with op.batch_alter_table('invitation', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_invitation_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_invitation_branch_id_branch'), 'branch', ['branch_id'], ['id'])

    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_job_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_job_branch_id_branch'), 'branch', ['branch_id'], ['id'])

    with op.batch_alter_table('machine', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_machine_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_machine_branch_id_branch'), 'branch', ['branch_id'], ['id'])

    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_user_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_user_branch_id_branch'), 'branch', ['branch_id'], ['id'])

    # Every existing company gets a default branch holding all its records.
    bind = op.get_bind()
    companies = bind.execute(sa.text("select id, language from company")).fetchall()
    for company_id, language in companies:
        name = "Tawi kuu" if language == "sw" else "Main branch"
        bind.execute(
            sa.text("insert into branch (company_id, name, is_default, created_at) values (:company, :name, :yes, CURRENT_TIMESTAMP)"),
            {"company": company_id, "name": name, "yes": True},
        )
        branch_id = bind.execute(sa.text("select id from branch where company_id = :company and is_default = :yes"), {"company": company_id, "yes": True}).scalar()
        for table in ("job", "machine", "customer"):
            bind.execute(sa.text(f"update {table} set branch_id = :branch where company_id = :company"), {"branch": branch_id, "company": company_id})
        bind.execute(sa.text('update "user" set branch_id = :branch where company_id = :company and role = \'mechanic\''), {"branch": branch_id, "company": company_id})


def downgrade():
    with op.batch_alter_table('user', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_user_branch_id_branch'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_user_branch_id'))
        batch_op.drop_column('branch_id')

    with op.batch_alter_table('machine', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_machine_branch_id_branch'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_machine_branch_id'))
        batch_op.drop_column('branch_id')

    with op.batch_alter_table('job', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_job_branch_id_branch'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_job_branch_id'))
        batch_op.drop_column('branch_id')

    with op.batch_alter_table('invitation', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_invitation_branch_id_branch'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_invitation_branch_id'))
        batch_op.drop_column('branch_id')

    with op.batch_alter_table('customer', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_customer_branch_id_branch'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_customer_branch_id'))
        batch_op.drop_column('branch_id')

    with op.batch_alter_table('branch', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_branch_company_id'))

    op.drop_table('branch')
