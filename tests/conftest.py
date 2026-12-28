"""Every test gets its own empty database. Set TEST_DATABASE_URL to use PostgreSQL."""

import os

os.environ.update(
    LLM_PROVIDER="offline",
    EMBEDDING_BACKEND="tfidf",
    JWT_SECRET="test-secret-that-is-long-enough-for-hs256",
    DATABASE_URL="sqlite://",
    ENVIRONMENT="development",
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.deps import get_db, limiter
from backend.database.models import User
from backend.database.seed import DEMO_PASSWORD, seed
from backend.database.session import Base, make_engine
from backend.main import app
from backend.rag.embeddings import TfidfEmbedder
from backend.rag.retrieval import KnowledgeBase


@pytest.fixture(scope="session")
def kb():
    return KnowledgeBase(TfidfEmbedder())


@pytest.fixture
def engine():
    engine = make_engine(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with Session(engine, expire_on_commit=False) as session:
        seed(session)
        yield session


@pytest.fixture
def asha(db):
    return db.scalar(select(User).where(User.email == "asha@example.com"))


@pytest.fixture
def client(engine, db):
    def _get_db():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    limiter._hits.clear()
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def sign_in(client):
    def _sign_in(name: str) -> dict:
        form = {"username": f"{name}@example.com", "password": DEMO_PASSWORD}
        response = client.post("/auth/login", data=form)
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return _sign_in
