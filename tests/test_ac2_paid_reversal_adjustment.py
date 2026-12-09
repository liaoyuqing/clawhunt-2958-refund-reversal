"""AC2: reversing a PAID reward emits a negative adjustment for the next period.

Sequence:
  1. payment 1000 fen (2026-01-10) -> reward 1000 fen
  2. settlement 2026-01 -> 1000 fen, marked PAID (reward status PAID)
  3. refund 500 fen at day 89 -> adjustment -500 fen, reason REFUND_CLAWBACK
  4. a new payment 800 fen in 2026-05 -> next settlement = 800 - 500 = 300 fen
"""

from __future__ import annotations

from datetime import datetime

from app.enums import AdjustmentStatus, LineKind, ReasonCode, RewardStatus
from app.services.accrual import register_payment
from app.services.reversal import register_refund
from app.services.settlements import generate_settlement, mark_settlement_paid
from .conftest import ORG_ID, PAYEE_A, PAYEE_B, SITE_ID

PAID_AT = datetime(2026, 1, 10, 9, 0, 0)
REFUND_AT = datetime(2026, 4, 9, 9, 0, 0)


def test_paid_reward_reversal_becomes_next_period_adjustment(session):
    first = register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_A,
        amount_fen=1000,
        paid_at=PAID_AT,
        actor="tester",
    )
    reward = first.reward
    assert reward is not None and reward.gross_fen == 1000

    period_1 = generate_settlement(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        period_no="2026-01",
        period_start=datetime(2026, 1, 1),
        period_end=datetime(2026, 2, 1),
        actor="tester",
    )
    assert period_1.total_amount_fen == 1000
    assert period_1.line_count == 1
    assert period_1.lines[0].kind == LineKind.ACCRUAL
    assert reward.settlement_id == period_1.id

    mark_settlement_paid(session, settlement_id=period_1.id, actor="tester")
    session.refresh(reward)
    assert period_1.status == "PAID"
    assert reward.status == RewardStatus.PAID

    refund = register_refund(
        session,
        payment_id=first.payment.id,
        amount_fen=500,
        refunded_at=REFUND_AT,
        actor="tester",
    )
    assert refund.in_window is True
    assert refund.applied_fen == 500

    adjustment = refund.adjustment
    assert adjustment is not None
    assert adjustment.amount_fen == -500
    assert adjustment.reason_code == ReasonCode.REFUND_CLAWBACK
    assert adjustment.status == AdjustmentStatus.APPROVED
    assert adjustment.settlement_id is None
    assert adjustment.source_reward_id == reward.id
    assert adjustment.source_refund_id == refund.refund.id

    # The paid reward is never edited in place.
    session.refresh(reward)
    assert reward.reversed_fen == 0
    assert reward.gross_fen == 1000
    assert reward.status == RewardStatus.PAID

    second = register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_B,
        amount_fen=800,
        paid_at=datetime(2026, 5, 5, 9, 0, 0),
        actor="tester",
    )
    assert second.reward is not None and second.reward.gross_fen == 800

    period_2 = generate_settlement(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        period_no="2026-05",
        period_start=datetime(2026, 5, 1),
        period_end=datetime(2026, 6, 1),
        actor="tester",
    )
    # 800 accrued - 500 clawback = 300
    assert period_2.total_amount_fen == 300
    assert period_2.line_count == 2

    accrual_lines = [line for line in period_2.lines if line.kind == LineKind.ACCRUAL]
    adjustment_lines = [
        line for line in period_2.lines if line.kind == LineKind.ADJUSTMENT
    ]
    assert len(accrual_lines) == 1 and accrual_lines[0].amount_fen == 800
    assert len(adjustment_lines) == 1 and adjustment_lines[0].amount_fen == -500
    assert adjustment_lines[0].ref_id == adjustment.id
    assert adjustment_lines[0].payee_id == PAYEE_A

    session.refresh(adjustment)
    assert adjustment.settlement_id == period_2.id
