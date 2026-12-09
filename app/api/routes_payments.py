"""Payment and refund endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Reward
from ..schemas import PaymentCreate, PaymentOut, RefundCreate, RefundOut, RewardOut
from ..services import accrual, reversal
from .deps import Actor, Scope, get_actor, get_scope, get_session

router = APIRouter(tags=["ref"])


def _reward_out(reward: Optional[Reward]) -> Optional[RewardOut]:
    if reward is None:
        return None
    return RewardOut(
        id=str(reward.id),
        payee_id=reward.payee_id,
        gross_fen=int(reward.gross_fen),
        reversed_fen=int(reward.reversed_fen),
        net_fen=int(reward.net_fen),
        status=reward.status,
        source_paid_fen=int(reward.source_paid_fen),
        source_paid_at=reward.source_paid_at,
        accrual_window_start=reward.accrual_window_start,
        accrual_window_end=reward.accrual_window_end,
        settlement_id=str(reward.settlement_id) if reward.settlement_id else None,
        calc_trace=reward.calc_trace,
    )


@router.post("/api/v1/ref/payments", status_code=201, response_model=PaymentOut)
def create_payment(
    body: PaymentCreate,
    scope: Scope = Depends(get_scope),
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> PaymentOut:
    result = accrual.register_payment(
        session,
        org_id=scope.org_id,
        site_id=scope.site_id,
        payee_id=body.payee_id,
        amount_fen=body.amount_fen,
        paid_at=body.paid_at,
        actor=actor.actor_id,
        channel_code=body.channel_code,
        external_ref=body.external_ref,
        clawback_days=body.clawback_days,
        accrual_rate_bps=body.accrual_rate_bps,
    )
    payment = result.payment
    return PaymentOut(
        id=str(payment.id),
        payee_id=payment.payee_id,
        amount_fen=int(payment.amount_fen),
        paid_at=payment.paid_at,
        is_first_payment=bool(payment.is_first_payment),
        reward=_reward_out(result.reward),
        calc_trace=result.calc_trace,
    )


@router.post("/api/v1/ref/refunds", status_code=201, response_model=RefundOut)
def create_refund(
    body: RefundCreate,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> RefundOut:
    result = reversal.register_refund(
        session,
        payment_id=body.payment_id,
        amount_fen=body.amount_fen,
        refunded_at=body.refunded_at,
        actor=actor.actor_id,
        reason_text=body.reason_text,
    )
    refund = result.refund
    return RefundOut(
        id=str(refund.id),
        payment_id=str(refund.payment_id),
        reward_id=str(refund.reward_id) if refund.reward_id else None,
        amount_fen=int(refund.amount_fen),
        refunded_at=refund.refunded_at,
        days_after_payment=refund.days_after_payment,
        in_clawback_window=bool(refund.in_clawback_window),
        reversal_fen=int(refund.reversal_fen),
        adjustment_id=str(result.adjustment.id) if result.adjustment else None,
        reward_reversed_fen=(
            int(result.reward.reversed_fen) if result.reward is not None else None
        ),
        calc_trace=refund.calc_trace,
    )


@router.get("/api/v1/ref/rewards", response_model=list[RewardOut])
def list_rewards(
    payee_id: Optional[str] = Query(default=None),
    scope: Scope = Depends(get_scope),
    session: Session = Depends(get_session),
) -> list[RewardOut]:
    stmt = select(Reward).where(
        Reward.org_id == scope.org_id,
        Reward.site_id == scope.site_id,
        Reward.deleted_at.is_(None),
    )
    if payee_id:
        stmt = stmt.where(Reward.payee_id == payee_id)
    rows = session.scalars(stmt.order_by(Reward.created_at)).all()
    return [_reward_out(row) for row in rows]
