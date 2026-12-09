"""Edge cases: cumulative refunds, over-refund rejection, window arithmetic."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.enums import RewardStatus
from app.services.accrual import register_payment
from app.services.errors import ConflictError, DomainError
from app.services.reversal import register_refund
from .conftest import ORG_ID, PAYEE_A, SITE_ID

PAID_AT = datetime(2026, 1, 10, 9, 0, 0)


def _payment(session, amount_fen=1000, rate_bps=None):
    return register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=PAYEE_A,
        amount_fen=amount_fen,
        paid_at=PAID_AT,
        actor="tester",
        accrual_rate_bps=rate_bps,
    )


def test_multiple_partial_refunds_never_exceed_the_paid_amount(session):
    payment = _payment(session)
    for amount in (333, 333, 334):
        result = register_refund(
            session,
            payment_id=payment.payment.id,
            amount_fen=amount,
            refunded_at=datetime(2026, 2, 1, 9, 0, 0),
            actor="tester",
        )
        assert result.in_window is True
    session.refresh(payment.reward)
    assert payment.reward.reversed_fen == 1000  # 333 + 333 + 334
    assert payment.reward.status == RewardStatus.REVERSED

    with pytest.raises(ConflictError) as excinfo:
        register_refund(
            session,
            payment_id=payment.payment.id,
            amount_fen=1,
            refunded_at=datetime(2026, 2, 2, 9, 0, 0),
            actor="tester",
        )
    assert excinfo.value.code == "REFUND_EXCEEDS_PAYMENT"
    assert excinfo.value.http_status == 409


def test_single_refund_above_the_paid_amount_is_rejected(session):
    payment = _payment(session)
    with pytest.raises(ConflictError) as excinfo:
        register_refund(
            session,
            payment_id=payment.payment.id,
            amount_fen=1200,
            refunded_at=datetime(2026, 2, 1, 9, 0, 0),
            actor="tester",
        )
    assert excinfo.value.code == "REFUND_EXCEEDS_PAYMENT"
    session.refresh(payment.reward)
    assert payment.reward.reversed_fen == 0


def test_reversal_is_capped_by_the_accrued_reward(session):
    """Reward 500 fen on a 1000 fen payment: refunds can reverse at most 500."""
    payment = _payment(session, amount_fen=1000, rate_bps=5000)
    assert payment.reward.gross_fen == 500
    first = register_refund(
        session,
        payment_id=payment.payment.id,
        amount_fen=600,
        refunded_at=datetime(2026, 2, 1, 9, 0, 0),
        actor="tester",
    )
    assert first.applied_fen == 300  # 500 * 600 // 1000
    second = register_refund(
        session,
        payment_id=payment.payment.id,
        amount_fen=400,
        refunded_at=datetime(2026, 2, 2, 9, 0, 0),
        actor="tester",
    )
    assert second.applied_fen == 200  # 500 * 400 // 1000
    session.refresh(payment.reward)
    assert payment.reward.reversed_fen == 500
    assert payment.reward.reversed_fen <= payment.reward.gross_fen


def test_refund_before_the_payment_is_rejected(session):
    payment = _payment(session)
    with pytest.raises(DomainError) as excinfo:
        register_refund(
            session,
            payment_id=payment.payment.id,
            amount_fen=100,
            refunded_at=datetime(2026, 1, 9, 9, 0, 0),
            actor="tester",
        )
    assert excinfo.value.code == "REFUND_BEFORE_PAYMENT"


def test_second_payment_does_not_accrue_a_second_reward(session):
    _payment(session)
    second = _payment(session)
    assert second.payment.is_first_payment is False
    assert second.reward is None
