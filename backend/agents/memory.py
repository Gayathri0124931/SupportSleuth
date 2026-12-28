"""Conversation memory: the last few messages, read from the database.

The order being discussed is remembered separately in `Conversation.context`, so that
"cancel it" still works when the message naming the order is no longer in the window.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.database.models import Message


def load_history(db: Session, conversation_id: int) -> list[dict]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(get_settings().memory_messages)
    )
    return [{"role": m.role, "content": m.content} for m in reversed(list(rows))]
