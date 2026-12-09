"""AC3: unapproved manual adjustments never enter a settlement.

PENDING and REJECTED adjustments are excluded; approving the PENDING one later
makes it appear in the next settlement period.
"""

from __future__ import annotations

from datetime import datetime

from app.enums import AdjustmentStatus, LineKind
from app.services.accrual import register_payment
from app.services.adjustments import (
    approve_adjustment,
    create_manual_adjustment,
    reject_adjustment,
)
from app.services.settlements import generate_settlement
from .conftest import ORG_ID, PAYEE_A, SITE_ID


def _payment(session):
    return register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_A,
        amount_fen=1200,
        paid_at=datetime(2026, 2, 2, 9, 0, 0),
        actor="tester",
    )


def _settlement(session, period_no, month):
    return generate_settlement(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        period_no=period_no,
        period_start=datetime(2026, month, 1),
        period_end=datetime(2026, month + 1, 1),
        actor="tester",
    )


def test_unapproved_adjustments_are_excluded_then_approved_one_appears(session):
    payment = _payment(session)
    assert payment.reward is not None and payment.reward.gross_fen == 1200

    pending = create_manual_adjustment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_A,
        amount_fen=-200,
        reason_code="MANUAL_CORRECTION",
        reason_text="duplicate channel claim removed",
        evidence_ref="attachment://mock/evidence-pending-001.pdf",
        actor="finance.demo",
    )
    assert pending.status == AdjustmentStatus.PENDING

    rejected = create_manual_adjustment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_A,
        amount_fen=-300,
        reason_code="MANUAL_CORRECTION",
        reason_text="claim rejected by channel manager",
        evidence_ref="attachment://mock/evidence-rejected-001.pdf",
        actor="finance.demo",
    )
    reject = reject_adjustment(
        session, adjustment_id=rejected.id, actor="manager.demo", reason="no evidence"
    )
    assert reject.status == AdjustmentStatus.REJECTED

    period_1 = _settlement(session, "2026-02", 2)
    assert period_1.total_amount_fen == 1200
    assert [line.kind for line in period_1.lines] == [LineKind.ACCRUAL]
    assert pending.settlement_id is None
    assert rejected.settlement_id is None

    approved = approve_adjustment(
        session, adjustment_id=pending.id, actor="manager.demo"
    )
    assert approved.status == AdjustmentStatus.APPROVED
    assert approved.approved_by == "manager.demo"

    period_2 = _settlement(session, "2026-03", 3)
    adjustment_lines = [
        line for line in period_2.lines if line.kind == LineKind.ADJUSTMENT
    ]
    assert len(adjustment_lines) == 1
    assert adjustment_lines[0].amount_fen == -200
    assert adjustment_lines[0].ref_id == pending.id
    assert period_2.total_amount_fen == -200
    assert period_2.line_count == 1
    # the rejected row is still nowhere near a settlement
    session.refresh(rejected)
    assert rejected.settlement_id is None
