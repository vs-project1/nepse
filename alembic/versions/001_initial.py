"""Initial database tables

Revision ID: 001_initial
Revises: 
Create Date: 2026-06-18 21:45:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '001_initial'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create companies table
    op.create_table(
        'companies',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('symbol', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('sector', sa.String(length=100), nullable=True),
        sa.Column('listed_shares', sa.BigInteger(), nullable=True),
        sa.Column('market_cap', sa.BigInteger(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_companies_symbol'), 'companies', ['symbol'], unique=True)

    # 2. Create daily_prices table
    op.create_table(
        'daily_prices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('open', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('high', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('low', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('close', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('volume', sa.BigInteger(), nullable=False),
        sa.Column('turnover', sa.Numeric(precision=20, scale=2), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'date', name='uq_company_price_date')
    )
    op.create_index('ix_daily_prices_company_date', 'daily_prices', ['company_id', 'date'], unique=False)

    # 3. Create market_snapshots table
    op.create_table(
        'market_snapshots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=False),
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('ltp', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('change', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('volume', sa.BigInteger(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('symbol', 'timestamp', name='uq_snapshot_symbol_timestamp')
    )
    op.create_index('ix_snapshots_symbol_timestamp', 'market_snapshots', ['symbol', 'timestamp'], unique=False)

    # 4. Create collector_runs table
    op.create_table(
        'collector_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('collector_name', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_collector_runs_collector_name'), 'collector_runs', ['collector_name'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_collector_runs_collector_name'), table_name='collector_runs')
    op.drop_table('collector_runs')
    op.drop_index('ix_snapshots_symbol_timestamp', table_name='market_snapshots')
    op.drop_table('market_snapshots')
    op.drop_index('ix_daily_prices_company_date', table_name='daily_prices')
    op.drop_table('daily_prices')
    op.drop_index(op.f('ix_companies_symbol'), table_name='companies')
    op.drop_table('companies')
