"""Conversations between a customer and the agent."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from backend.agents.memory import load_history
from backend.agents.support_agent import answer
from backend.api.deps import DB, CurrentUser, chat_limit
from backend.database.models import AgentRun, Conversation, Message
from backend.services import orders

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(max_length=2000)
    conversation_id: int | None = None

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.replace("\x00", "").strip()  # PostgreSQL text cannot hold NUL
        if not value:
            raise ValueError("Please type a message")
        return value


class ChatResponse(BaseModel):
    conversation_id: int
    run_id: int
    result: dict[str, Any]


class ConversationOut(BaseModel):
    id: int
    title: str
    created_at: datetime


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    created_at: datetime
    result: dict[str, Any] | None = None


def _own_conversation(db, user_id: int, conversation_id: int) -> Conversation:
    conversation = db.scalar(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


@router.post("/chat", dependencies=[Depends(chat_limit)])
def chat(body: ChatRequest, db: DB, user: CurrentUser) -> ChatResponse:
    if body.conversation_id is None:
        conversation = Conversation(user_id=user.id, title=body.message[:80], context={})
        db.add(conversation)
        db.flush()
    else:
        conversation = _own_conversation(db, user.id, body.conversation_id)

    run = answer(
        db,
        user.id,
        body.message,
        conversation_id=conversation.id,
        history=load_history(db, conversation.id),
        remembered_order=conversation.context.get("order_id"),
    )
    result = run.as_dict()
    record = AgentRun(
        conversation_id=conversation.id,
        intent=result["intent"],
        confidence=result["confidence"],
        result=result,
        model=run.model,
        tokens_in=run.tokens_in,
        tokens_out=run.tokens_out,
        cost_usd=run.cost_usd,
        latency_ms=run.latency_ms,
    )
    db.add(record)
    db.flush()
    db.add(Message(conversation_id=conversation.id, role="user", content=body.message))
    db.flush()  # keeps the question before the answer
    db.add(Message(conversation_id=conversation.id, role="assistant", content=run.reply, run_id=record.id))
    if run.decision.order_id:
        conversation.context = {**conversation.context, "order_id": run.decision.order_id}
    db.commit()
    return ChatResponse(conversation_id=conversation.id, run_id=record.id, result=result)


@router.get("/conversations")
def list_conversations(db: DB, user: CurrentUser) -> list[ConversationOut]:
    rows = db.scalars(
        select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.id.desc()).limit(50)
    )
    return [ConversationOut.model_validate(row, from_attributes=True) for row in rows]


@router.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: int, db: DB, user: CurrentUser) -> list[MessageOut]:
    _own_conversation(db, user.id, conversation_id)
    rows = db.execute(
        select(Message, AgentRun.result)
        .outerjoin(AgentRun, AgentRun.id == Message.run_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id)
    )
    return [
        MessageOut(id=m.id, role=m.role, content=m.content, created_at=m.created_at, result=result)
        for m, result in rows
    ]


@router.get("/orders")
def list_orders(db: DB, user: CurrentUser) -> list[dict[str, Any]]:
    return [orders.order_facts(order) for order in orders.recent_orders(db, user.id)]
