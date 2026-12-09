"""Refund registration and reward clawback.

Rules implemented here (from the order text):
  * reverse_fen = gross_fen * refund_fen // paid_fen (floor), only when the
    refund lands inside the locked clawback window (default 90 days).
  * Refunds outside the window never reverse a reward.
  * Cumulative refunds on one payment may not exceed the paid amount, and the
    cumulative reversal may not exceed the accrued reward.
  * Reward not yet inside a settlement  -> reduce the reward row directly.
  * Reward already inside a settlement  -> emit one negative adjustment.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import to_utc_naive, utcnow
from ..enums import (
    AdjustmentKind,
    AdjustmentStatus,
    ReasonCode,
    ReversalKind,
    RewardStatus,
)
from ..models import Adjustment, Payment, Refund, Reversal, Reward
from .errors import ConflictError, DomainError, NotFoundError
from .rules import clawback_days_for

AUTO_CLAWBACK_ACTOR = "system:refund_clawback"


@dataclass
class RefundResult:
    refund: Refund
    reward: Optional[Reward]
    applied_fen: int
    requested_fen: int
    in_window: bool
    days_elapsed: Optional[int]
    clawback_days: int
    adjustment: Optional[Adjustment]
    calc_trace: dict[str, Any] = field(default_factory=dict)


def _as_uuid(value) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def register_refund(
    session: Session,
    *,
    payment_id,
    amount_fen: int,
    refunded_at: datetime,
    actor: str = "system",
    reason_text: Optional[str] = None,
) -> RefundResult:
    """Register a refund and apply the clawback decision."""

    payment = session.get(Payment, _as_uuid(payment_id))
    if payment is None or payment.deleted_at is not None:
        raise NotFoundError("PAYMENT_NOT_FOUND", "payment %s not found" % (payment_id,))
    if amount_fen is None or int(amount_fen) <= 0:
        raise DomainError(
            "REFUND_AMOUNT_INVALID",
            "refund amount_fen must be a positive integer (fen), got %r" % (amount_fen,),
        )

    amount_fen = int(amount_fen)
    refunded_at = to_utc_naive(refunded_at)
    if refunded_at.date() < payment.paid_at.date():
        raise DomainError(
            "REFUND_BEFORE_PAYMENT",
            "refund date %s is before the payment date %s"
            % (refunded_at.date().isoformat(), payment.paid_at.date().isoformat()),
        )

    already_refunded = int(
        session.scalar(
            select(func.coalesce(func.sum(Refund.amount_fen), 0)).where(
                Refund.payment_id == payment.id, Refund.deleted_at.is_(None)
            )
        )
        or 0
    )
    if already_refunded + amount_fen > int(payment.amount_fen):
        raise ConflictError(
            "REFUND_EXCEEDS_PAYMENT",
            "cumulative refund %d fen exceeds the paid amount %d fen"
            % (already_refunded + amount_fen, int(payment.amount_fen)),
        )

    reward = session.scalar(
        select(Reward).where(
            Reward.source_payment_id == payment.id, Reward.deleted_at.is_(None)
        )
    )

    days_elapsed = (refunded_at.date() - payment.paid_at.date()).days
    clawback_days = clawback_days_for(session, reward) if reward else 0
    in_window = (
        reward is not None and reward.deleted_at is None
        and 0 <= days_elapsed <= clawback_days
    )

    requested_fen = 0
    if in_window and reward is not None:
        # Proportional clawback, floored to whole fen.
        requested_fen = reward.gross_fen * amount_fen // int(payment.amount_fen)
    remaining_fen = max(reward.gross_fen - reward.reversed_fen, 0) if reward else 0
    applied_fen = min(requested_fen, remaining_fen) if in_window else 0

    trace: dict[str, Any] = {
        "stage": "refund_clawback_decision",
        "payment_id": str(payment.id),
        "paid_fen": int(payment.amount_fen),
        "paid_at": payment.paid_at.isoformat(),
        "refund_fen": amount_fen,
        "refunded_at": refunded_at.isoformat(),
        "days_after_payment": days_elapsed,
        "clawback_days": clawback_days,
        "in_clawback_window": in_window,
        "formula": "requested_fen = gross_fen * refund_fen // paid_fen",
        "gross_fen": int(reward.gross_fen) if reward else 0,
        "reversed_before_fen": int(reward.reversed_fen) if reward else 0,
        "requested_fen": requested_fen,
        "applied_fen": applied_fen,
        "capped_by_remaining": requested_fen > applied_fen,
    }

    refund = Refund(
        org_id=payment.org_id,
        site_id=payment.site_id,
        payment_id=payment.id,
        reward_id=reward.id if reward else None,
        amount_fen=amount_fen,
        refunded_at=refunded_at,
        days_after_payment=days_elapsed,
        in_clawback_window=in_window,
        reversal_fen=applied_fen,
        calc_trace=trace,
        created_by=actor,
    )
    session.add(refund)
    session.flush()

    adjustment: Optional[Adjustment] = None
    if applied_fen > 0 and reward is not None:
        if reward.settlement_id is not None:
            adjustment = _emit_adjustment(
                session,
                reward=reward,
                refund=refund,
                applied_fen=applied_fen,
                trace=trace,
            )
            trace["path"] = "negative_adjustment"
        else:
            _apply_direct_reduction(session, reward=reward, applied_fen=applied_fen)
            _record_reversal(
                session,
                reward=reward,
                refund=refund,
                applied_fen=applied_fen,
                kind=ReversalKind.DIRECT,
                adjustment=None,
                trace=trace,
            )
            trace["path"] = "direct_reduction"
    else:
        trace["path"] = "no_clawback"

    session.commit()
    return RefundResult(
        refund=refund,
        reward=reward,
        applied_fen=applied_fen,
        requested_fen=requested_fen,
        in_window=in_window,
        days_elapsed=days_elapsed,
        clawback_days=clawback_days,
        adjustment=adjustment,
        calc_trace=trace,
    )


def _apply_direct_reduction(session: Session, *, reward: Reward, applied_fen: int) -> None:
    reward.reversed_fen = int(reward.reversed_fen) + int(applied_fen)
    if reward.reversed_fen >= reward.gross_fen:
        reward.status = RewardStatus.REVERSED
    elif reward.reversed_fen > 0:
        reward.status = RewardStatus.PARTIALLY_REVERSED
    reward.updated_at = utcnow()


def _record_reversal(
    session: Session,
    *,
    reward: Reward,
    refund: Refund,
    applied_fen: int,
    kind: str,
    adjustment: Optional[Adjustment],
    trace: dict[str, Any],
) -> Reversal:
    row = Reversal(
        org_id=reward.org_id,
        site_id=reward.site_id,
        reward_id=reward.id,
        refund_id=refund.id,
        amount_fen=int(applied_fen),
        kind=kind,
        adjustment_id=adjustment.id if adjustment else None,
        calc_trace=dict(trace),
        created_by=AUTO_CLAWBACK_ACTOR,
    )
    session.add(row)
    session.flush()
    return row


def _emit_adjustment(
    session: Session,
    *,
    reward: Reward,
    refund: Refund,
    applied_fen: int,
    trace: dict[str, Any],
) -> Adjustment:
    """A paid/settled reward cannot be edited in place: emit -N for next period."""

    adjustment = Adjustment(
        org_id=reward.org_id,
        site_id=reward.site_id,
        payee_id=reward.payee_id,
        amount_fen=-int(applied_fen),
        reason_code=ReasonCode.REFUND_CLAWBACK,
        reason_text=(
            "refund clawback: refund %s fen on payment %s, day %s of the %s-day window"
            % (
                refund.amount_fen,
                reward.source_payment_id,
                trace.get("days_after_payment"),
                trace.get("clawback_days"),
            )
        ),
        evidence_ref="auto:refund/%s" % (refund.id,),
        status=AdjustmentStatus.APPROVED,
        kind=AdjustmentKind.AUTO_CLAWBACK,
        source_reward_id=reward.id,
        source_refund_id=refund.id,
        approved_by=AUTO_CLAWBACK_ACTOR,
        approved_at=utcnow(),
        calc_trace={
            "stage": "auto_clawback_adjustment",
            "source": "refund",
            "refund_id": str(refund.id),
            "reward_id": str(reward.id),
            "amount_fen": -int(applied_fen),
            "auto_approved": True,
            "inherits": trace,
        },
        created_by=AUTO_CLAWBACK_ACTOR,
    )
    session.add(adjustment)
    session.flush()
    _record_reversal(
        session,
        reward=reward,
        refund=refund,
        applied_fen=applied_fen,
        kind=ReversalKind.ADJUSTMENT,
        adjustment=adjustment,
        trace=trace,
    )
    return adjustment
