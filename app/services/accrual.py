"""Reward accrual on the first received payment."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import to_utc_naive
from ..enums import RewardStatus
from ..models import Payment, Reward
from .errors import DomainError
from .rules import resolve_rule_version


@dataclass
class PaymentResult:
    payment: Payment
    reward: Optional[Reward]
    calc_trace: dict[str, Any]


def _count_prior_payments(
    session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID, payee_id: str
) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.org_id == org_id,
                Payment.site_id == site_id,
                Payment.payee_id == payee_id,
                Payment.deleted_at.is_(None),
            )
        )
        or 0
    )


def register_payment(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    payee_id: str,
    amount_fen: int,
    paid_at: datetime,
    actor: str = "system",
    channel_code: str = "direct",
    external_ref: Optional[str] = None,
    clawback_days: Optional[int] = None,
    accrual_rate_bps: Optional[int] = None,
) -> PaymentResult:
    """Record a payment; the first one for a payee accrues a reward."""

    if not payee_id or not str(payee_id).strip():
        raise DomainError("PAYEE_ID_REQUIRED", "payee_id is required")
    if amount_fen <= 0:
        raise DomainError(
            "PAYMENT_AMOUNT_INVALID",
            "amount_fen must be a positive integer (fen), got %r" % (amount_fen,),
        )

    paid_at = to_utc_naive(paid_at)
    first = (
        _count_prior_payments(
            session, org_id=org_id, site_id=site_id, payee_id=payee_id
        )
        == 0
    )

    payment = Payment(
        org_id=org_id,
        site_id=site_id,
        payee_id=payee_id,
        channel_code=channel_code,
        amount_fen=int(amount_fen),
        paid_at=paid_at,
        is_first_payment=first,
        external_ref=external_ref,
        created_by=actor,
    )
    session.add(payment)
    session.flush()

    reward: Optional[Reward] = None
    trace: dict[str, Any] = {
        "stage": "payment_registered",
        "is_first_payment": first,
        "paid_fen": int(amount_fen),
    }
    if first:
        reward = accrue_reward(
            session,
            payment=payment,
            actor=actor,
            clawback_days=clawback_days,
            accrual_rate_bps=accrual_rate_bps,
        )
    session.commit()
    return PaymentResult(payment=payment, reward=reward, calc_trace=trace)


def accrue_reward(
    session: Session,
    *,
    payment: Payment,
    actor: str = "system",
    clawback_days: Optional[int] = None,
    accrual_rate_bps: Optional[int] = None,
) -> Optional[Reward]:
    """Accrue one reward row for the payment (idempotent per payment)."""

    existing = session.scalar(
        select(Reward).where(
            Reward.source_payment_id == payment.id, Reward.deleted_at.is_(None)
        )
    )
    if existing is not None:
        return existing

    rule = resolve_rule_version(
        session,
        org_id=payment.org_id,
        site_id=payment.site_id,
        clawback_days=clawback_days,
        accrual_rate_bps=accrual_rate_bps,
        actor=actor,
    )
    gross_fen = int(payment.amount_fen) * int(rule.accrual_rate_bps) // 10000
    if gross_fen <= 0:
        return None

    window_end = payment.paid_at + timedelta(days=int(rule.clawback_days))
    reward = Reward(
        org_id=payment.org_id,
        site_id=payment.site_id,
        payee_id=payment.payee_id,
        channel_code=payment.channel_code,
        source_payment_id=payment.id,
        source_paid_fen=int(payment.amount_fen),
        source_paid_at=payment.paid_at,
        gross_fen=gross_fen,
        reversed_fen=0,
        status=RewardStatus.ACCRUED,
        rule_version_id=rule.id,
        accrual_window_start=payment.paid_at,
        accrual_window_end=window_end,
        calc_trace={
            "stage": "reward_accrued",
            "formula": "gross_fen = paid_fen * accrual_rate_bps // 10000",
            "paid_fen": int(payment.amount_fen),
            "accrual_rate_bps": int(rule.accrual_rate_bps),
            "gross_fen": gross_fen,
            "rule_version": rule.version_label,
            "clawback_days": int(rule.clawback_days),
            "window_start": payment.paid_at.isoformat(),
            "window_end": window_end.isoformat(),
        },
        created_by=actor,
    )
    session.add(reward)
    session.flush()
    return reward
