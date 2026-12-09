"""Manual reward adjustments and their approval workflow.

A manual adjustment is created by finance and only takes effect once a
channel_manager approves it. PENDING and REJECTED rows never reach a settlement.
System-generated clawback adjustments are auto-approved (they only restate a
refund that already happened) and are marked kind=AUTO_CLAWBACK so the two
populations stay separable in reporting.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..enums import AdjustmentKind, AdjustmentStatus, normalize_reason_code
from ..models import Adjustment
from .errors import ConflictError, DomainError, NotFoundError


def _as_uuid(value) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def create_manual_adjustment(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    payee_id: str,
    amount_fen: int,
    reason_code: str,
    reason_text: str,
    evidence_ref: Optional[str],
    actor: str,
) -> Adjustment:
    """Create a PENDING manual adjustment (finance role is checked by the API)."""

    if not payee_id or not str(payee_id).strip():
        raise DomainError("PAYEE_ID_REQUIRED", "payee_id is required")
    if amount_fen is None or int(amount_fen) == 0:
        raise DomainError(
            "ADJUSTMENT_AMOUNT_INVALID",
            "amount_fen must be a non-zero integer (fen); negative means clawback",
        )
    if not reason_text or not str(reason_text).strip():
        raise DomainError("REASON_TEXT_REQUIRED", "reason_text is required")
    if not evidence_ref or not str(evidence_ref).strip():
        raise DomainError(
            "EVIDENCE_REQUIRED",
            "evidence_ref (attachment reference) is required for a manual adjustment",
        )

    try:
        code = normalize_reason_code(reason_code)
    except ValueError as exc:
        raise DomainError("REASON_CODE_INVALID", str(exc)) from exc

    row = Adjustment(
        org_id=org_id,
        site_id=site_id,
        payee_id=str(payee_id).strip(),
        amount_fen=int(amount_fen),
        reason_code=code,
        reason_text=str(reason_text).strip(),
        evidence_ref=str(evidence_ref).strip(),
        status=AdjustmentStatus.PENDING,
        kind=AdjustmentKind.MANUAL,
        calc_trace={
            "stage": "manual_adjustment_created",
            "amount_fen": int(amount_fen),
            "reason_code": code,
            "reason_text": str(reason_text).strip(),
            "evidence_ref": str(evidence_ref).strip(),
            "requires_approval": True,
            "approver_role": "channel_manager",
        },
        created_by=actor,
    )
    session.add(row)
    session.commit()
    return row


def get_adjustment(session: Session, adjustment_id) -> Adjustment:
    row = session.get(Adjustment, _as_uuid(adjustment_id))
    if row is None or row.deleted_at is not None:
        raise NotFoundError(
            "ADJUSTMENT_NOT_FOUND", "adjustment %s not found" % (adjustment_id,)
        )
    return row


def approve_adjustment(session: Session, *, adjustment_id, actor: str) -> Adjustment:
    """Approve a PENDING adjustment (channel_manager role is checked by the API)."""

    row = get_adjustment(session, adjustment_id)
    if row.status == AdjustmentStatus.APPROVED:
        return row
    if row.status != AdjustmentStatus.PENDING:
        raise ConflictError(
            "ADJUSTMENT_NOT_PENDING",
            "adjustment %s is %s and cannot be approved" % (row.id, row.status),
        )
    if row.settlement_id is not None:
        raise ConflictError(
            "ADJUSTMENT_ALREADY_SETTLED",
            "adjustment %s is already part of a settlement" % (row.id,),
        )

    row.status = AdjustmentStatus.APPROVED
    row.approved_by = actor
    row.approved_at = utcnow()
    row.updated_at = utcnow()
    trace: dict[str, Any] = dict(row.calc_trace or {})
    trace.update(
        {
            "stage": "manual_adjustment_approved",
            "approved_by": actor,
            "approved_at": row.approved_at.isoformat(),
        }
    )
    row.calc_trace = trace
    session.commit()
    return row


def reject_adjustment(
    session: Session, *, adjustment_id, actor: str, reason: Optional[str] = None
) -> Adjustment:
    row = get_adjustment(session, adjustment_id)
    if row.status == AdjustmentStatus.REJECTED:
        return row
    if row.status != AdjustmentStatus.PENDING:
        raise ConflictError(
            "ADJUSTMENT_NOT_PENDING",
            "adjustment %s is %s and cannot be rejected" % (row.id, row.status),
        )
    row.status = AdjustmentStatus.REJECTED
    row.rejected_by = actor
    row.rejected_at = utcnow()
    row.updated_at = utcnow()
    trace: dict[str, Any] = dict(row.calc_trace or {})
    trace.update(
        {
            "stage": "manual_adjustment_rejected",
            "rejected_by": actor,
            "rejected_at": row.rejected_at.isoformat(),
            "reject_reason": reason,
        }
    )
    row.calc_trace = trace
    session.commit()
    return row


def pending_adjustments(session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID):
    return session.scalars(
        select(Adjustment)
        .where(
            Adjustment.org_id == org_id,
            Adjustment.site_id == site_id,
            Adjustment.status == AdjustmentStatus.PENDING,
            Adjustment.deleted_at.is_(None),
        )
        .order_by(Adjustment.created_at)
    ).all()
