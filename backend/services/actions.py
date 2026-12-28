"""Carries out decisions. The only module that changes orders, refunds or tickets."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.agents.schemas import ActionResult, ActionType, Decision
from backend.database.models import (
    Approval,
    ApprovalStatus,
    Conversation,
    Message,
    Order,
    OrderStatus,
    Payment,
    PaymentStatus,
    Refund,
    RefundStatus,
    Ticket,
    utcnow,
)
from backend.services.formatting import rupees

UNSHIPPED = (OrderStatus.PENDING_PAYMENT, OrderStatus.PAYMENT_FAILED, OrderStatus.CONFIRMED)


class ActionNotAllowed(Exception):
    """The records changed and the action no longer makes sense."""


def perform(
    db: Session,
    decision: Decision,
    *,
    user_id: int,
    conversation_id: int | None,
    evidence: list[dict],
) -> ActionResult:
    """Run a safe action now, or queue one that needs approval. Does not commit."""
    if decision.action == ActionType.NONE:
        return ActionResult(status="none")
    if decision.requires_approval:
        return _request_approval(db, decision, user_id, conversation_id, evidence)
    if decision.action == ActionType.ESCALATE:
        return _open_ticket(db, decision, user_id, conversation_id)

    order = db.scalar(
        select(Order).where(Order.id == decision.order_id, Order.user_id == user_id).with_for_update()
    )
    if order is None:
        raise ActionNotAllowed("Order not found")
    paid = any(p.status == PaymentStatus.SUCCESS for p in order.payments)
    if decision.action == ActionType.CONFIRM_ORDER:
        if order.status == OrderStatus.CONFIRMED:  # somebody else already fixed it
            return ActionResult(status="executed", order_status=order.status.value)
        if not paid or order.status not in UNSHIPPED:
            raise ActionNotAllowed("The order can no longer be confirmed")
        order.status = OrderStatus.CONFIRMED
    elif decision.action == ActionType.CANCEL_UNPAID:
        if paid or order.status not in UNSHIPPED:
            raise ActionNotAllowed("The order can no longer be cancelled")
        order.status = OrderStatus.CANCELLED
    else:
        raise ActionNotAllowed(f"{decision.action} always needs approval")
    db.flush()
    return ActionResult(status="executed", order_status=order.status.value)


def _open_ticket(db, decision: Decision, user_id: int, conversation_id: int | None) -> ActionResult:
    existing = None
    if conversation_id is not None:
        existing = db.scalar(
            select(Ticket).where(
                Ticket.conversation_id == conversation_id,
                Ticket.order_id == decision.order_id,
                Ticket.reason == decision.code,
                Ticket.open,
            )
        )
    ticket = existing or Ticket(
        conversation_id=conversation_id,
        user_id=user_id,
        order_id=decision.order_id,
        reason=decision.code,
    )
    db.add(ticket)
    db.flush()
    return ActionResult(status="escalated", ticket_id=f"TCK-{ticket.id}")


def _request_approval(db, decision, user_id, conversation_id, evidence) -> ActionResult:
    payment = db.get(Payment, decision.payment_id)
    if payment is None or payment.order.user_id != user_id or payment.order_id != decision.order_id:
        raise ActionNotAllowed("Payment not found")
    # Lock the payment so that two messages sent together cannot queue it twice.
    db.execute(select(Payment.id).where(Payment.id == payment.id).with_for_update())
    approval = db.scalar(
        select(Approval).where(Approval.payment_id == payment.id, Approval.status == ApprovalStatus.PENDING)
    )
    if approval is None:
        approval = Approval(
            conversation_id=conversation_id,
            user_id=user_id,
            action=decision.action.value,
            order_id=decision.order_id,
            payment_id=payment.id,
            amount_paise=payment.amount_paise,
            reason=decision.code,
            evidence=evidence,
        )
        db.add(approval)
        db.flush()
    return ActionResult(status="awaiting_approval", approval_id=approval.id)


def decide_approval(
    db: Session, approval_id: int, *, reviewer_id: int, approve: bool, note: str | None
) -> Approval | None:
    """Record a reviewer's decision and, if approved, carry it out. Commits.

    Returns None if there is no such pending approval. The UPDATE only matches a pending
    row, so of two reviewers who click at the same moment exactly one succeeds.
    """
    claimed = db.execute(
        update(Approval)
        .where(Approval.id == approval_id, Approval.status == ApprovalStatus.PENDING)
        .values(
            status=ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED,
            reviewer_id=reviewer_id,
            note=note,
            decided_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount == 0:
        db.rollback()
        return None
    approval = db.get(Approval, approval_id, populate_existing=True)
    amount = rupees(approval.amount_paise)
    if approve:
        try:
            refund = _refund(db, approval)
            approval.outcome = f"Refund {refund.id} of {amount} started"
            text = (
                f"Good news: your refund of {amount} for order {approval.order_id} has been approved. "
                f"The refund ID is {refund.id}. It reaches your original payment method within "
                "7 business days."
            )
        except ActionNotAllowed as error:
            approval.status = ApprovalStatus.FAILED
            approval.outcome = str(error)
            text = None  # the reviewer sees why; the customer is not told of a refund
    else:
        approval.outcome = "Rejected"
        text = (
            f"A support specialist reviewed the request for order {approval.order_id} and could not "
            "approve it." + (f" Their note: {note}" if note else "")
        )
    if text and approval.conversation_id:
        db.add(Message(conversation_id=approval.conversation_id, role="assistant", content=text))
        conversation = db.get(Conversation, approval.conversation_id)
        conversation.context = {**conversation.context, "order_id": approval.order_id}
    db.commit()
    return approval


def _refund(db: Session, approval: Approval) -> Refund:
    """Check the live records again, because they may have changed while waiting."""
    order = db.scalar(select(Order).where(Order.id == approval.order_id).with_for_update())
    payment = db.get(Payment, approval.payment_id)
    if payment.refund is not None:
        raise ActionNotAllowed("This payment has already been refunded")
    if payment.status != PaymentStatus.SUCCESS:
        raise ActionNotAllowed("This payment was not successful")
    if approval.action == ActionType.CANCEL_AND_REFUND:
        if order.status not in UNSHIPPED:
            raise ActionNotAllowed(f"The order is now {order.status.value}, so it cannot be cancelled")
        order.status = OrderStatus.CANCELLED
    elif approval.action == ActionType.REFUND_ORDER:
        if order.status != OrderStatus.DELIVERED:
            raise ActionNotAllowed(f"The order is now {order.status.value}, so it cannot be returned")
        order.status = OrderStatus.RETURNED
    refund = Refund(
        id=f"RFD-{uuid.uuid4().hex[:8].upper()}",
        payment_id=payment.id,
        amount_paise=approval.amount_paise,
        status=RefundStatus.PROCESSING,
        reason=approval.reason,
    )
    db.add(refund)
    db.flush()
    return refund
