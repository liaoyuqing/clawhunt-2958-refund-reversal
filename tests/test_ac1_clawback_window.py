"""AC1: a day-89 half refund reverses half the reward; a day-91 refund does not.

Timeline is computed from the dates, not from hard-coded day counts:
  paid_at = 2026-01-10  ->  day 89 = 2026-04-09, day 90 = 2026-04-10,
  day 91 = 2026-04-11 (window is inclusive of day 90).
"""

from __future__ import annotations

from datetime import datetime

from app.enums import RewardStatus
from app.services.accrual import register_payment
from app.services.reversal import register_refund
from .conftest import ORG_ID, PAYEE_A, PAYEE_B, SITE_ID

PAID_AT = datetime(2026, 1, 10, 9, 0, 0)
DAY_89 = datetime(2026, 4, 9, 9, 0, 0)
DAY_90 = datetime(2026, 4, 10, 9, 0, 0)
DAY_91 = datetime(2026, 4, 11, 9, 0, 0)


def _payment(session, payee=PAYEE_A, amount_fen=1000):
    result = register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=payee,
        amount_fen=amount_fen,
        paid_at=PAID_AT,
        actor="tester",
    )
    return result


def test_first_payment_accrues_reward(session):
    result = _payment(session)
    assert result.payment.is_first_payment is True
    assert result.reward is not None
    assert result.reward.gross_fen == 1000
    assert result.reward.reversed_fen == 0
    assert result.reward.status == RewardStatus.ACCRUED
    # window is [paid_at, paid_at + 90 days]
    assert (result.reward.accrual_window_end - result.reward.accrual_window_start).days == 90


def test_day89_half_refund_reverses_500_fen(session):
    result = _payment(session)
    refund = register_refund(
        session,
        payment_id=result.payment.id,
        amount_fen=500,
        refunded_at=DAY_89,
        actor="tester",
    )
    assert refund.days_elapsed == 89
    assert refund.in_window is True
    assert refund.clawback_days == 90
    assert refund.requested_fen == 500
    assert refund.applied_fen == 500
    assert refund.adjustment is None  # not settled yet -> direct reduction
    session.refresh(result.reward)
    assert result.reward.reversed_fen == 500
    assert result.reward.net_fen == 500
    assert result.reward.status == RewardStatus.PARTIALLY_REVERSED


def test_day90_half_refund_still_inside_window(session):
    result = _payment(session, payee=PAYEE_B)
    refund = register_refund(
        session,
        payment_id=result.payment.id,
        amount_fen=500,
        refunded_at=DAY_90,
        actor="tester",
    )
    assert refund.days_elapsed == 90
    assert refund.in_window is True
    assert refund.applied_fen == 500


def test_day91_half_refund_reverses_nothing(session):
    result = _payment(session, payee=PAYEE_B)
    refund = register_refund(
        session,
        payment_id=result.payment.id,
        amount_fen=500,
        refunded_at=DAY_91,
        actor="tester",
    )
    assert refund.days_elapsed == 91
    assert refund.in_window is False
    assert refund.requested_fen == 0
    assert refund.applied_fen == 0
    assert refund.adjustment is None
    session.refresh(result.reward)
    assert result.reward.reversed_fen == 0
    assert result.reward.status == RewardStatus.ACCRUED


def test_proportional_floor_uses_integer_math(session):
    """1000 fen reward on a 1000 fen payment: a 333 fen refund -> 333 fen back."""
    result = _payment(session, payee=PAYEE_B)
    refund = register_refund(
        session,
        payment_id=result.payment.id,
        amount_fen=333,
        refunded_at=DAY_89,
        actor="tester",
    )
    assert refund.applied_fen == 1000 * 333 // 1000 == 333
