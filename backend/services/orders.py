"""Simulated order management and payment systems.

Every lookup takes the signed-in user's id, so one customer can never read another
customer's records, whatever the message or the language model asks for.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.database.models import Order, OrderStatus, Payment, PaymentStatus, Refund, utcnow
from backend.services.formatting import business_days_between, day, rupees


def find_order(db: Session, user_id: int, order_id: str) -> Order | None:
    return db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))


def find_payment(db: Session, user_id: int, payment_id: str) -> Payment | None:
    return db.scalar(select(Payment).join(Order).where(Payment.id == payment_id, Order.user_id == user_id))


def find_order_by_refund(db: Session, user_id: int, refund_id: str) -> Order | None:
    return db.scalar(
        select(Order).join(Payment).join(Refund).where(Refund.id == refund_id, Order.user_id == user_id)
    )


def recent_orders(db: Session, user_id: int, limit: int = 20) -> list[Order]:
    return list(
        db.scalars(
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.payments).selectinload(Payment.refund))
            .order_by(Order.created_at.desc(), Order.id)
            .limit(limit)
        )
    )


def order_facts(order: Order) -> dict:
    now = utcnow()
    facts = {
        "order_id": order.id,
        "item": order.item,
        "total": rupees(order.total_paise),
        "status": order.status.value,
        "ordered_on": day(order.created_at),
        "returnable_category": order.returnable,
    }
    if order.tracking_id:
        facts["tracking_id"] = order.tracking_id
    if order.expected_delivery_at and order.status == OrderStatus.SHIPPED:
        facts["expected_delivery"] = day(order.expected_delivery_at)
        facts["days_overdue"] = max(0, (now - order.expected_delivery_at).days)
    if order.delivered_at:
        facts["delivered_on"] = day(order.delivered_at)
        facts["days_since_delivery"] = (now - order.delivered_at).days
    return facts


def payment_facts(payment: Payment) -> dict:
    facts = {
        "payment_id": payment.id,
        "order_id": payment.order_id,
        "amount": rupees(payment.amount_paise),
        "method": payment.method,
        "status": payment.status.value,
        "paid_on": day(payment.created_at),
    }
    if payment.failure_reason:
        facts["failure_reason"] = payment.failure_reason
    if payment.status == PaymentStatus.PENDING:
        facts["hours_processing"] = int((utcnow() - payment.created_at).total_seconds() // 3600)
    return facts


def refund_facts(payment: Payment) -> dict:
    refund = payment.refund
    facts = {
        "refund_id": refund.id,
        "payment_id": payment.id,
        "order_id": payment.order_id,
        "amount": rupees(refund.amount_paise),
        "status": refund.status.value,
        "method": payment.method,
        "started_on": day(refund.created_at),
        "business_days_elapsed": business_days_between(refund.created_at, utcnow()),
    }
    if refund.completed_at:
        facts["completed_on"] = day(refund.completed_at)
    return facts
