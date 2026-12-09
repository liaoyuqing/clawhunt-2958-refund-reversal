"""Settlement period endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..schemas import SettlementCreate
from ..services import settlements as service
from .deps import Actor, Scope, get_actor, get_scope, get_session

router = APIRouter(tags=["ref"])


@router.post("/api/v1/ref/settlements", status_code=201)
def create_settlement(
    body: SettlementCreate,
    scope: Scope = Depends(get_scope),
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    settlement = service.generate_settlement(
        session,
        org_id=scope.org_id,
        site_id=scope.site_id,
        period_no=body.period_no,
        period_start=body.period_start,
        period_end=body.period_end,
        actor=actor.actor_id,
        currency=body.currency,
    )
    return service.serialize_settlement(settlement)


@router.get("/api/v1/ref/settlements/{settlement_id}")
def read_settlement(
    settlement_id: str,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    settlement = service.get_settlement(session, settlement_id)
    return service.serialize_settlement(settlement)


@router.post("/api/v1/ref/settlements/{settlement_id}/pay")
def pay_settlement(
    settlement_id: str,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    settlement = service.mark_settlement_paid(
        session, settlement_id=settlement_id, actor=actor.actor_id
    )
    return service.serialize_settlement(settlement)
