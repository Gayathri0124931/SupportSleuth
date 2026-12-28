"""For support staff: the approval queue, tickets and live statistics."""

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from backend.api.deps import DB, SupportAgent
from backend.core.config import ROOT
from backend.database.models import (
    AgentRun,
    Approval,
    ApprovalStatus,
    Message,
    Order,
    Ticket,
    User,
)
from backend.services.actions import decide_approval
from backend.services.formatting import rupees

router = APIRouter(prefix="/support", tags=["support"])


class ApprovalOut(BaseModel):
    id: int
    action: str
    order_id: str
    item: str
    payment_id: str
    amount: str
    customer: str
    reason: str
    evidence: list[dict[str, Any]]
    status: ApprovalStatus
    note: str | None
    outcome: str | None
    created_at: datetime
    decided_at: datetime | None


class ApprovalDecision(BaseModel):
    approve: bool
    note: str | None = Field(None, max_length=500)


class TicketReply(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class TicketOut(BaseModel):
    id: int
    question: str
    customer: str
    order_id: str | None
    reason: str
    created_at: datetime


def _approval_out(approval: Approval, customer: str, item: str) -> ApprovalOut:
    return ApprovalOut(
        **{
            name: getattr(approval, name)
            for name in (
                "id", "action", "order_id", "payment_id", "reason", "evidence",
                "status", "note", "outcome", "created_at", "decided_at",
            )
        },
        item=item,
        amount=rupees(approval.amount_paise),
        customer=customer,
    )  # fmt: skip


def _approvals():
    return (
        select(Approval, User.name, Order.item)
        .join(User, User.id == Approval.user_id)
        .join(Order, Order.id == Approval.order_id)
    )


@router.get("/approvals")
def list_approvals(
    db: DB, _: SupportAgent, status: ApprovalStatus = ApprovalStatus.PENDING
) -> list[ApprovalOut]:
    rows = db.execute(_approvals().where(Approval.status == status).order_by(Approval.id).limit(100))
    return [_approval_out(*row) for row in rows]


@router.post("/approvals/{approval_id}")
def decide(approval_id: int, body: ApprovalDecision, db: DB, agent: SupportAgent) -> ApprovalOut:
    decided = decide_approval(
        db, approval_id, reviewer_id=agent.id, approve=body.approve, note=body.note or None
    )
    if decided is None:
        if db.get(Approval, approval_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
        raise HTTPException(status.HTTP_409_CONFLICT, "Somebody has already decided this request")
    return _approval_out(*db.execute(_approvals().where(Approval.id == approval_id)).one())


@router.get("/tickets")
def list_tickets(db: DB, _: SupportAgent) -> list[TicketOut]:
    # The message that opened the ticket is saved right after the ticket itself.
    question = (
        select(Message.content)
        .where(
            Message.conversation_id == Ticket.conversation_id,
            Message.role == "user",
            Message.created_at >= Ticket.created_at,
        )
        .order_by(Message.id)
        .limit(1)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Ticket, User.name, question)
        .join(User, User.id == Ticket.user_id)
        .where(Ticket.open)
        .order_by(Ticket.id)
        .limit(100)
    )
    return [
        TicketOut(
            id=t.id,
            question=question or "",
            customer=name,
            order_id=t.order_id,
            reason=t.reason,
            created_at=t.created_at,
        )
        for t, name, question in rows
    ]


@router.post("/tickets/{ticket_id}/reply", status_code=status.HTTP_204_NO_CONTENT)
def reply_to_ticket(ticket_id: int, body: TicketReply, db: DB, agent: SupportAgent) -> None:
    """Send a person's answer into the customer's conversation and close the ticket."""
    closed = db.execute(update(Ticket).where(Ticket.id == ticket_id, Ticket.open).values(open=False))
    if closed.rowcount == 0:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no open ticket with this number")
    ticket = db.get(Ticket, ticket_id)
    db.add(
        Message(
            conversation_id=ticket.conversation_id,
            role="assistant",
            content=f"{agent.name}: {body.message}",
        )
    )
    db.commit()


@router.get("/stats")
def stats(db: DB, _: SupportAgent) -> dict[str, Any]:
    """Totals over every message answered since the database was created."""
    count, latency, tokens_in, tokens_out, cost = db.execute(
        select(
            func.count(AgentRun.id),
            func.avg(AgentRun.latency_ms),
            func.sum(AgentRun.tokens_in),
            func.sum(AgentRun.tokens_out),
            func.sum(AgentRun.cost_usd),
        )
    ).one()
    intents = db.execute(
        select(AgentRun.intent, func.count()).group_by(AgentRun.intent).order_by(func.count().desc())
    )
    return {
        "messages": count,
        "average_latency_ms": round(float(latency)) if latency is not None else None,
        "tokens_in": tokens_in or 0,
        "tokens_out": tokens_out or 0,
        "cost_usd": cost,
        "intents": [{"intent": name, "count": n} for name, n in intents],
    }


@router.get("/evaluations")
def evaluations(_: SupportAgent) -> list[dict[str, Any]]:
    """Summaries of the measured reports in `reports/`."""
    summaries = []
    for path in sorted((ROOT / "reports").glob("*.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))["summary"]
        summaries.append({"name": path.stem, **summary})
    return summaries
