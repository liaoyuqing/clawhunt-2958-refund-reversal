"""Settlement period generation.

A settlement aggregates, for one (org, site, period):
  * every accrued-but-unsettled reward whose source payment falls inside the
    period, at its net amount (gross minus direct reversals);
  * every APPROVED adjustment that is not yet attached to a settlement.

PENDING and REJECTED adjustments are never included. An approved adjustment
that arrives after a settlement was generated stays unattached and therefore
lands in the next period - that is the "next period offset" requirement.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import to_utc_naive, utcnow
from ..enums import AdjustmentStatus, LineKind, RewardStatus, SettlementStatus
from ..models import Adjustment, Reward, Settlement, SettlementLine
from .errors import ConflictError, DomainError, NotFoundError


def _as_uuid(value) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def generate_settlement(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    period_no: str,
    period_start: datetime,
    period_end: datetime,
    actor: str = "system",
    currency: str = "CNY",
) -> Settlement:
    """Create one OPEN settlement for the period and attach its detail lines."""

    if not period_no or not str(period_no).strip():
        raise DomainError("PERIOD_NO_REQUIRED", "period_no is required")
    period_start = to_utc_naive(period_start)
    period_end = to_utc_naive(period_end)
    if period_end <= period_start:
        raise DomainError(
            "PERIOD_RANGE_INVALID", "period_end must be after period_start"
        )

    existing = session.scalar(
        select(Settlement).where(
            Settlement.org_id == org_id,
            Settlement.site_id == site_id,
            Settlement.period_no == str(period_no).strip(),
            Settlement.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise ConflictError(
            "SETTLEMENT_PERIOD_EXISTS",
            "a settlement for period %s already exists (%s)" % (period_no, existing.id),
        )

    settlement = Settlement(
        org_id=org_id,
        site_id=site_id,
        period_no=str(period_no).strip(),
        period_start=period_start,
        period_end=period_end,
        status=SettlementStatus.OPEN,
        total_amount_fen=0,
        line_count=0,
        currency=currency,
        created_by=actor,
    )
    session.add(settlement)
    session.flush()

    lines: list[SettlementLine] = []
    total = 0

    rewards = session.scalars(
        select(Reward)
        .where(
            Reward.org_id == org_id,
            Reward.site_id == site_id,
            Reward.deleted_at.is_(None),
            Reward.settlement_id.is_(None),
            Reward.source_paid_at >= period_start,
            Reward.source_paid_at < period_end,
            Reward.status.in_(
                [
                    RewardStatus.ACCRUED,
                    RewardStatus.PARTIALLY_REVERSED,
                    RewardStatus.REVERSED,
                ]
            ),
        )
        .order_by(Reward.source_paid_at, Reward.created_at)
    ).all()

    for reward in rewards:
        net_fen = int(reward.gross_fen) - int(reward.reversed_fen)
        reward.settlement_id = settlement.id
        reward.settled_at = utcnow()
        reward.updated_at = utcnow()
        if net_fen == 0:
            # Fully clawed back before settlement: nothing to pay, keep the row
            # attached so it can never be paid twice.
            reward.status = RewardStatus.REVERSED
            continue
        reward.status = RewardStatus.SETTLED
        line = SettlementLine(
            org_id=org_id,
            site_id=site_id,
            settlement_id=settlement.id,
            kind=LineKind.ACCRUAL,
            ref_id=reward.id,
            payee_id=reward.payee_id,
            amount_fen=net_fen,
            note="reward accrual net of %d fen reversed" % int(reward.reversed_fen),
            calc_trace={
                "stage": "settlement_accrual_line",
                "gross_fen": int(reward.gross_fen),
                "reversed_fen": int(reward.reversed_fen),
                "net_fen": net_fen,
                "source_paid_at": reward.source_paid_at.isoformat(),
            },
            created_by=actor,
        )
        session.add(line)
        lines.append(line)
        total += net_fen

    adjustments = session.scalars(
        select(Adjustment)
        .where(
            Adjustment.org_id == org_id,
            Adjustment.site_id == site_id,
            Adjustment.deleted_at.is_(None),
            Adjustment.status == AdjustmentStatus.APPROVED,
            Adjustment.settlement_id.is_(None),
        )
        .order_by(Adjustment.created_at)
    ).all()

    for adjustment in adjustments:
        line = SettlementLine(
            org_id=org_id,
            site_id=site_id,
            settlement_id=settlement.id,
            kind=LineKind.ADJUSTMENT,
            ref_id=adjustment.id,
            payee_id=adjustment.payee_id,
            amount_fen=int(adjustment.amount_fen),
            note="%s %s" % (adjustment.kind, adjustment.reason_code),
            calc_trace={
                "stage": "settlement_adjustment_line",
                "reason_code": adjustment.reason_code,
                "kind": adjustment.kind,
                "source_reward_id": (
                    str(adjustment.source_reward_id)
                    if adjustment.source_reward_id
                    else None
                ),
            },
            created_by=actor,
        )
        session.add(line)
        lines.append(line)
        total += int(adjustment.amount_fen)
        adjustment.settlement_id = settlement.id
        adjustment.updated_at = utcnow()

    settlement.total_amount_fen = total
    settlement.line_count = len(lines)
    settlement.updated_at = utcnow()
    session.commit()
    return settlement


def mark_settlement_paid(
    session: Session, *, settlement_id, actor: str = "system"
) -> Settlement:
    """Mark a settlement paid; its accrual lines move the rewards to PAID."""

    settlement = session.get(Settlement, _as_uuid(settlement_id))
    if settlement is None or settlement.deleted_at is not None:
        raise NotFoundError(
            "SETTLEMENT_NOT_FOUND", "settlement %s not found" % (settlement_id,)
        )
    if settlement.status == SettlementStatus.PAID:
        return settlement
    if settlement.status == SettlementStatus.LOCKED:
        # LOCKED means approved for payment; paying it is the next step.
        pass

    settlement.status = SettlementStatus.PAID
    settlement.paid_at = utcnow()
    settlement.locked_at = settlement.locked_at or utcnow()
    settlement.updated_at = utcnow()

    for line in settlement.lines:
        if line.kind != LineKind.ACCRUAL or line.ref_id is None:
            continue
        reward = session.get(Reward, line.ref_id)
        if reward is not None and reward.status == RewardStatus.SETTLED:
            reward.status = RewardStatus.PAID
            reward.updated_at = utcnow()

    session.commit()
    return settlement


def get_settlement(session: Session, settlement_id) -> Settlement:
    settlement = session.get(Settlement, _as_uuid(settlement_id))
    if settlement is None or settlement.deleted_at is not None:
        raise NotFoundError(
            "SETTLEMENT_NOT_FOUND", "settlement %s not found" % (settlement_id,)
        )
    return settlement


def serialize_settlement(settlement: Settlement) -> dict[str, Any]:
    lines = sorted(
        settlement.lines,
        key=lambda line: (line.kind != LineKind.ACCRUAL, line.created_at),
    )
    return {
        "id": str(settlement.id),
        "period_no": settlement.period_no,
        "period_start": settlement.period_start.isoformat(),
        "period_end": settlement.period_end.isoformat(),
        "status": settlement.status,
        "currency": settlement.currency,
        "total_amount_fen": int(settlement.total_amount_fen),
        "line_count": int(settlement.line_count),
        "lines": [
            {
                "id": str(line.id),
                "kind": line.kind,
                "ref_id": str(line.ref_id) if line.ref_id else None,
                "payee_id": line.payee_id,
                "amount_fen": int(line.amount_fen),
                "note": line.note,
            }
            for line in lines
        ],
    }
