"""Request-scoped dependencies: DB session, identity stub, role guard.

In production the identity of the caller is injected by the platform API
gateway (portal session -> actor id + role). This delivery keeps a thin,
explicit stub: identity arrives in headers and org/site default from the
environment. No secret is read from code.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from typing import Iterator

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

DEFAULT_ORG_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_SITE_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")

ROLE_FINANCE = "finance"
ROLE_CHANNEL_MANAGER = "channel_manager"


@dataclass(frozen=True)
class Actor:
    actor_id: str
    role: str


@dataclass(frozen=True)
class Scope:
    org_id: uuid.UUID
    site_id: uuid.UUID


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


def get_actor(
    x_actor_id: str = Header(default="", alias="X-Actor-Id"),
    x_actor_role: str = Header(default="operator", alias="X-Actor-Role"),
) -> Actor:
    actor_id = (x_actor_id or "").strip() or "anonymous"
    role = (x_actor_role or "operator").strip().lower()
    return Actor(actor_id=actor_id, role=role)


def get_scope(
    x_org_id: str = Header(default="", alias="X-Org-Id"),
    x_site_id: str = Header(default="", alias="X-Site-Id"),
) -> Scope:
    org_raw = (x_org_id or "").strip() or os.environ.get("REF_DEFAULT_ORG_ID", "")
    site_raw = (x_site_id or "").strip() or os.environ.get("REF_DEFAULT_SITE_ID", "")
    try:
        org_id = uuid.UUID(org_raw) if org_raw else DEFAULT_ORG_ID
        site_id = uuid.UUID(site_raw) if site_raw else DEFAULT_SITE_ID
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "SCOPE_INVALID", "message": str(exc)},
        ) from exc
    return Scope(org_id=org_id, site_id=site_id)


def require_roles(*roles: str):
    """Dependency factory: 403 unless the caller holds one of the roles."""

    allowed = {role.lower() for role in roles}

    def _guard(actor: Actor = Depends(get_actor)) -> Actor:
        if actor.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "ROLE_FORBIDDEN",
                    "message": "role %r is not allowed here, required one of: %s"
                    % (actor.role, ", ".join(sorted(allowed))),
                },
            )
        return actor

    return _guard
