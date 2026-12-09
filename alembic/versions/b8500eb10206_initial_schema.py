"""initial schema

Revision ID: b8500eb10206
Revises: 
Create Date: 2026-12-09 12:47:18.193912
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from app.db import GUID
from sqlalchemy.dialects import postgresql

revision = 'b8500eb10206'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('ref_payments',
    sa.Column('payee_id', sa.String(length=128), nullable=False),
    sa.Column('channel_code', sa.String(length=64), nullable=False),
    sa.Column('amount_fen', sa.Integer(), nullable=False),
    sa.Column('paid_at', sa.DateTime(), nullable=False),
    sa.Column('is_first_payment', sa.Boolean(), nullable=False),
    sa.Column('external_ref', sa.String(length=128), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_payments_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_payments_paid_at'), ['paid_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_payments_payee_id'), ['payee_id'], unique=False)
        batch_op.create_index('ix_ref_payments_payee_paid_at', ['org_id', 'site_id', 'payee_id', 'paid_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_payments_site_id'), ['site_id'], unique=False)

    op.create_table('ref_rule_versions',
    sa.Column('version_label', sa.String(length=64), nullable=False),
    sa.Column('clawback_days', sa.Integer(), nullable=False),
    sa.Column('accrual_rate_bps', sa.Integer(), nullable=False),
    sa.Column('locked_at', sa.DateTime(), nullable=False),
    sa.Column('locked_by', sa.String(length=128), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('org_id', 'site_id', 'version_label', name='uq_ref_rule_version_label')
    )
    with op.batch_alter_table('ref_rule_versions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_rule_versions_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_rule_versions_site_id'), ['site_id'], unique=False)

    op.create_table('ref_settlements',
    sa.Column('period_no', sa.String(length=32), nullable=False),
    sa.Column('period_start', sa.DateTime(), nullable=False),
    sa.Column('period_end', sa.DateTime(), nullable=False),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('total_amount_fen', sa.Integer(), nullable=False),
    sa.Column('line_count', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=8), nullable=False),
    sa.Column('locked_at', sa.DateTime(), nullable=True),
    sa.Column('paid_at', sa.DateTime(), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_settlements', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_settlements_org_id'), ['org_id'], unique=False)
        batch_op.create_index('ix_ref_settlements_period_active', ['org_id', 'site_id', 'period_no'], unique=True, postgresql_where=sa.text('deleted_at IS NULL'), sqlite_where=sa.text('deleted_at IS NULL'))
        batch_op.create_index(batch_op.f('ix_ref_settlements_site_id'), ['site_id'], unique=False)

    op.create_table('ref_rewards',
    sa.Column('payee_id', sa.String(length=128), nullable=False),
    sa.Column('channel_code', sa.String(length=64), nullable=False),
    sa.Column('source_payment_id', GUID(), nullable=False),
    sa.Column('source_paid_fen', sa.Integer(), nullable=False),
    sa.Column('source_paid_at', sa.DateTime(), nullable=False),
    sa.Column('gross_fen', sa.Integer(), nullable=False),
    sa.Column('reversed_fen', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('rule_version_id', GUID(), nullable=False),
    sa.Column('settlement_id', GUID(), nullable=True),
    sa.Column('settled_at', sa.DateTime(), nullable=True),
    sa.Column('accrual_window_start', sa.DateTime(), nullable=False),
    sa.Column('accrual_window_end', sa.DateTime(), nullable=False),
    sa.Column('calc_trace', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['rule_version_id'], ['ref_rule_versions.id'], ),
    sa.ForeignKeyConstraint(['settlement_id'], ['ref_settlements.id'], ),
    sa.ForeignKeyConstraint(['source_payment_id'], ['ref_payments.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source_payment_id')
    )
    with op.batch_alter_table('ref_rewards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_rewards_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_rewards_payee_id'), ['payee_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_rewards_settlement_id'), ['settlement_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_rewards_site_id'), ['site_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_rewards_source_paid_at'), ['source_paid_at'], unique=False)

    op.create_table('ref_settlement_lines',
    sa.Column('settlement_id', GUID(), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('ref_id', GUID(), nullable=True),
    sa.Column('payee_id', sa.String(length=128), nullable=False),
    sa.Column('amount_fen', sa.Integer(), nullable=False),
    sa.Column('note', sa.String(length=512), nullable=True),
    sa.Column('calc_trace', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['settlement_id'], ['ref_settlements.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_settlement_lines', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_settlement_lines_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_settlement_lines_settlement_id'), ['settlement_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_settlement_lines_site_id'), ['site_id'], unique=False)

    op.create_table('ref_refunds',
    sa.Column('payment_id', GUID(), nullable=False),
    sa.Column('reward_id', GUID(), nullable=True),
    sa.Column('amount_fen', sa.Integer(), nullable=False),
    sa.Column('refunded_at', sa.DateTime(), nullable=False),
    sa.Column('days_after_payment', sa.Integer(), nullable=True),
    sa.Column('in_clawback_window', sa.Boolean(), nullable=False),
    sa.Column('reversal_fen', sa.Integer(), nullable=False),
    sa.Column('calc_trace', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['payment_id'], ['ref_payments.id'], ),
    sa.ForeignKeyConstraint(['reward_id'], ['ref_rewards.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_refunds', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_refunds_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_refunds_payment_id'), ['payment_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_refunds_reward_id'), ['reward_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_refunds_site_id'), ['site_id'], unique=False)

    op.create_table('ref_reward_adjustments',
    sa.Column('payee_id', sa.String(length=128), nullable=False),
    sa.Column('amount_fen', sa.Integer(), nullable=False),
    sa.Column('reason_code', sa.String(length=64), nullable=False),
    sa.Column('reason_text', sa.Text(), nullable=False),
    sa.Column('evidence_ref', sa.String(length=512), nullable=True),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('source_reward_id', GUID(), nullable=True),
    sa.Column('source_refund_id', GUID(), nullable=True),
    sa.Column('settlement_id', GUID(), nullable=True),
    sa.Column('approved_by', sa.String(length=128), nullable=True),
    sa.Column('approved_at', sa.DateTime(), nullable=True),
    sa.Column('rejected_by', sa.String(length=128), nullable=True),
    sa.Column('rejected_at', sa.DateTime(), nullable=True),
    sa.Column('calc_trace', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['settlement_id'], ['ref_settlements.id'], ),
    sa.ForeignKeyConstraint(['source_refund_id'], ['ref_refunds.id'], ),
    sa.ForeignKeyConstraint(['source_reward_id'], ['ref_rewards.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_reward_adjustments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_reward_adjustments_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reward_adjustments_payee_id'), ['payee_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reward_adjustments_settlement_id'), ['settlement_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reward_adjustments_site_id'), ['site_id'], unique=False)

    op.create_table('ref_reversals',
    sa.Column('reward_id', GUID(), nullable=False),
    sa.Column('refund_id', GUID(), nullable=False),
    sa.Column('amount_fen', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('adjustment_id', GUID(), nullable=True),
    sa.Column('calc_trace', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('id', GUID(), nullable=False),
    sa.Column('org_id', GUID(), nullable=False),
    sa.Column('site_id', GUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(length=128), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('deleted_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['adjustment_id'], ['ref_reward_adjustments.id'], ),
    sa.ForeignKeyConstraint(['refund_id'], ['ref_refunds.id'], ),
    sa.ForeignKeyConstraint(['reward_id'], ['ref_rewards.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ref_reversals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ref_reversals_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reversals_refund_id'), ['refund_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reversals_reward_id'), ['reward_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ref_reversals_site_id'), ['site_id'], unique=False)



def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table('ref_reversals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_reversals_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reversals_reward_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reversals_refund_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reversals_org_id'))

    op.drop_table('ref_reversals')
    with op.batch_alter_table('ref_reward_adjustments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_reward_adjustments_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reward_adjustments_settlement_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reward_adjustments_payee_id'))
        batch_op.drop_index(batch_op.f('ix_ref_reward_adjustments_org_id'))

    op.drop_table('ref_reward_adjustments')
    with op.batch_alter_table('ref_refunds', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_refunds_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_refunds_reward_id'))
        batch_op.drop_index(batch_op.f('ix_ref_refunds_payment_id'))
        batch_op.drop_index(batch_op.f('ix_ref_refunds_org_id'))

    op.drop_table('ref_refunds')
    with op.batch_alter_table('ref_settlement_lines', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_settlement_lines_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_settlement_lines_settlement_id'))
        batch_op.drop_index(batch_op.f('ix_ref_settlement_lines_org_id'))

    op.drop_table('ref_settlement_lines')
    with op.batch_alter_table('ref_rewards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_rewards_source_paid_at'))
        batch_op.drop_index(batch_op.f('ix_ref_rewards_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_rewards_settlement_id'))
        batch_op.drop_index(batch_op.f('ix_ref_rewards_payee_id'))
        batch_op.drop_index(batch_op.f('ix_ref_rewards_org_id'))

    op.drop_table('ref_rewards')
    with op.batch_alter_table('ref_settlements', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_settlements_site_id'))
        batch_op.drop_index('ix_ref_settlements_period_active', postgresql_where=sa.text('deleted_at IS NULL'), sqlite_where=sa.text('deleted_at IS NULL'))
        batch_op.drop_index(batch_op.f('ix_ref_settlements_org_id'))

    op.drop_table('ref_settlements')
    with op.batch_alter_table('ref_rule_versions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_rule_versions_site_id'))
        batch_op.drop_index(batch_op.f('ix_ref_rule_versions_org_id'))

    op.drop_table('ref_rule_versions')
    with op.batch_alter_table('ref_payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ref_payments_site_id'))
        batch_op.drop_index('ix_ref_payments_payee_paid_at')
        batch_op.drop_index(batch_op.f('ix_ref_payments_payee_id'))
        batch_op.drop_index(batch_op.f('ix_ref_payments_paid_at'))
        batch_op.drop_index(batch_op.f('ix_ref_payments_org_id'))

    op.drop_table('ref_payments')
    # ### end Alembic commands ###