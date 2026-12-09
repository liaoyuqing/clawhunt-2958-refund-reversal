"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import routes_adjustments, routes_payments, routes_settlements
from .config import load_settings
from .db import build_session_factory, make_engine
from .models import Base
from .services.errors import DomainError


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings = load_settings()
    if settings.auto_create_tables:
        # Dev convenience only. Production schema changes go through Alembic.
        Base.metadata.create_all(app.state.engine)
    yield


def create_app(*, session_factory=None, engine=None) -> FastAPI:
    """Build the app; tests inject their own engine/session factory."""

    if engine is None:
        engine = make_engine()
    if session_factory is None:
        session_factory = build_session_factory(engine)

    app = FastAPI(
        title="Channel Reward Settlement Service",
        version="1.0.0",
        description=(
            "Reward accrual, refund clawback inside the locked window, and "
            "approved reward adjustments folded into settlement periods."
        ),
        lifespan=_lifespan,
    )
    app.state.engine = engine
    app.state.session_factory = session_factory

    @app.exception_handler(DomainError)
    async def _domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.as_dict())

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(routes_payments.router)
    app.include_router(routes_settlements.router)
    app.include_router(routes_adjustments.router)
    return app


app = create_app()
