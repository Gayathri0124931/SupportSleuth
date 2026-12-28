"""Shared FastAPI dependencies: the signed-in user, roles and rate limiting."""

import time
from collections import defaultdict, deque
from threading import Lock
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.security import decode_access_token
from backend.database.models import Role, User
from backend.database.session import get_db

DB = Annotated[Session, Depends(get_db)]
_oauth2 = OAuth2PasswordBearer(tokenUrl="auth/login")


def current_user(db: DB, token: Annotated[str, Depends(_oauth2)]) -> User:
    user_id = decode_access_token(token)
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Your session has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def support_agent(user: CurrentUser) -> User:
    if user.role != Role.AGENT:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only support staff can do this")
    return user


SupportAgent = Annotated[User, Depends(support_agent)]


class RateLimiter:
    """Sliding window kept in memory, so it counts per server process. Use Redis
    instead if the API ever runs on more than one."""

    def __init__(self, window_seconds: float = 60):
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True


limiter = RateLimiter()


def chat_limit(user: CurrentUser) -> None:
    if not limiter.allow(f"chat:{user.id}", get_settings().chat_requests_per_minute):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many messages. Please wait a minute and try again."
        )
