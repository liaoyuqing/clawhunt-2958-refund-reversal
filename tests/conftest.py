"""Shared fixtures: a fresh SQLite database per test and an API client."""

from __future__ import annotations

import uuid

import pytest

from app.api.deps import get_session
from app.db import build_session_factory, make_engine
from app.main import create_app
from app.models import Base

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")

# Deliberately fake payees: no real person or company data is used.
PAYEE_A = "CH-MEMBER-0001"
PAYEE_B = "CH-MEMBER-0002"


@pytest.fixture()
def engine():
    eng = make_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture()
def session(engine):
    factory = build_session_factory(engine)
    sess = factory()
    try:
        yield sess
    finally:
        sess.close()


@pytest.fixture()
def client(engine, session):
    app = create_app(engine=engine, session_factory=build_session_factory(engine))
    app.dependency_overrides[get_session] = lambda: session
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client
