"""FastAPI application. Start it with `uvicorn backend.main:app`."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.api import auth, chat, support
from backend.api.deps import DB
from backend.core.config import get_settings
from backend.database.seed import seed
from backend.database.session import Base, get_engine, get_sessionmaker
from backend.rag.retrieval import get_knowledge_base

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("supportsleuth")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    Base.metadata.create_all(get_engine())
    if settings.seed_demo_data:
        with get_sessionmaker()() as db:
            seed(db)
    knowledge_base = get_knowledge_base()  # load it now, not during the first request
    log.info("Ready. Model: %s. Search: %s.", settings.resolved_llm_provider, knowledge_base.embedder.name)
    yield


app = FastAPI(
    title="SupportSleuth",
    version="1.0.0",
    contact={"name": "Atmakuri Sai Gayathri", "url": "https://github.com/Gayathri0124931"},
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(support.router)


@app.get("/health", tags=["health"])
def health(db: DB) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    settings = get_settings()
    return {
        "status": "ok",
        "llm": settings.gemini_model if settings.resolved_llm_provider == "gemini" else "offline-baseline",
        "search": get_knowledge_base().embedder.name,
    }
