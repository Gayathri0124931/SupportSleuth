"""Application settings, read from environment variables or a local .env file."""

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", env_ignore_empty=True)

    environment: Literal["development", "production"] = "development"
    database_url: str = f"sqlite:///{ROOT / 'supportsleuth.db'}"

    # auto = Gemini when a key is present, otherwise the offline baseline.
    llm_provider: Literal["auto", "gemini", "offline"] = "auto"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_base_url: str | None = None  # only for tests and proxies

    # auto = Sentence Transformers when it can be loaded, otherwise TF-IDF.
    embedding_backend: Literal["auto", "sentence-transformers", "tfidf"] = "auto"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    jwt_secret: SecretStr | None = None
    access_token_minutes: int = 60
    cors_origins: str = "http://localhost:3000"
    seed_demo_data: bool = True
    chat_requests_per_minute: int = Field(default=20, ge=1)

    max_agent_steps: int = Field(default=5, ge=1, le=10)
    memory_messages: int = Field(default=8, ge=0, le=40)

    @model_validator(mode="after")
    def _check_secret(self) -> "Settings":
        if self.jwt_secret is None:
            if self.environment == "production":
                raise ValueError("JWT_SECRET must be set when ENVIRONMENT=production")
            # Development only: tokens stop working when the server restarts.
            self.jwt_secret = SecretStr(secrets.token_urlsafe(48))
        elif len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters long")
        return self

    @property
    def resolved_llm_provider(self) -> str:
        if self.llm_provider == "auto":
            return "gemini" if self.gemini_api_key else "offline"
        return self.llm_provider


@lru_cache
def get_settings() -> Settings:
    return Settings()


# USD per one million tokens (input, output) on the paid tier. Check
# https://ai.google.dev/gemini-api/docs/pricing before quoting a cost: prices change.
# gemini-3.8-flash is listed at its rate from 1 January 2027.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.8-flash": (1.50, 7.50),
    "offline-baseline": (0.0, 0.0),
}


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float | None:
    """Cost of a call, or None when the model's price is not in the table."""
    price = MODEL_PRICES.get(model)
    if price is None:
        return None
    return (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000
