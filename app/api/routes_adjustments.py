"""Manual reward adjustment endpoints (finance creates, channel_manager approves)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Adjustment
from ..schemas import AdjustmentCreate, AdjustmentOut, AdjustmentReject
from ..services import adjustments as service
from .deps import (
    ROLE_CHANNEL_MANAGER,
    ROLE_FINANCE,
    Actor,
    Scope,
    get_scope,
    get_session,
    require_roles,
)

router = APIRouter(prefix="/api/admin/ref", tags=["admin-ref"])


def _out(row: Adjustment) -> AdjustmentOut:
    return AdjustmentOut(
        id=str(row.id),
        payee_id=row.payee_id,
        amount_fen=int(row.amount_fen),
        reason_code=row.reason_code,
        reason_text=row.reason_text,
        evidence_ref=row.evidence_ref,
        status=row.status,
        kind=row.kind,
        settlement_id=str(row.settlement_id) if row.settlement_id else None,
        approved_by=row.approved_by,
        calc_trace=row.calc_trace,
    )


@router.post("/adjustments", status_code=201, response_model=AdjustmentOut)
def create_adjustment(
    body: AdjustmentCreate,
    scope: Scope = Depends(get_scope),
    actor: Actor = Depends(require_roles(ROLE_FINANCE)),
    session: Session = Depends(get_session),
) -> AdjustmentOut:
    row = service.create_manual_adjustment(
        session,
        org_id=scope.org_id,
        site_id=scope.site_id,
        payee_id=body.payee_id,
        amount_fen=body.amount_fen,
        reason_code=body.reason_code or "MANUAL_CORRECTION",
        reason_text=body.reason_text,
        evidence_ref=body.evidence_ref,
        actor=actor.actor_id,
    )
    return _out(row)


@router.post("/adjustments/{adjustment_id}/approve", response_model=AdjustmentOut)
def approve_adjustment(
    adjustment_id: str,
    actor: Actor = Depends(require_roles(ROLE_CHANNEL_MANAGER)),
    session: Session = Depends(get_session),
) -> AdjustmentOut:
    row = service.approve_adjustment(
        session, adjustment_id=adjustment_id, actor=actor.actor_id
    )
    return _out(row)


@router.post("/adjustments/{adjustment_id}/reject", response_model=AdjustmentOut)
def reject_adjustment(
    adjustment_id: str,
    body: Optional[AdjustmentReject] = None,
    actor: Actor = Depends(require_roles(ROLE_CHANNEL_MANAGER)),
    session: Session = Depends(get_session),
) -> AdjustmentOut:
    row = service.reject_adjustment(
        session,
        adjustment_id=adjustment_id,
        actor=actor.actor_id,
        reason=body.reason if body else None,
    )
    return _out(row)


@router.get("/adjustments", response_model=list[AdjustmentOut])
def list_adjustments(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    scope: Scope = Depends(get_scope),
    session: Session = Depends(get_session),
) -> list[AdjustmentOut]:
    stmt = select(Adjustment).where(
        Adjustment.org_id == scope.org_id,
        Adjustment.site_id == scope.site_id,
        Adjustment.deleted_at.is_(None),
    )
    if status_filter:
        stmt = stmt.where(Adjustment.status == status_filter.strip().upper())
    rows = session.scalars(stmt.order_by(Adjustment.created_at)).all()
    return [_out(row) for row in rows]
