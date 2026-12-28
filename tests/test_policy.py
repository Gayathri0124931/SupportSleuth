"""The rules that decide actions, and what happens when a person approves them."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from backend.agents.schemas import ActionType, Decision, Evidence, Intent
from backend.database.models import (
    Approval,
    ApprovalStatus,
    Order,
    OrderStatus,
    Payment,
    Refund,
    User,
    utcnow,
)
from backend.rag.retrieval import load_passages
from backend.services import actions, orders, policy
from backend.services.formatting import business_days_between


def decide(db, user_id, intent, order_id, **kwargs):
    order = orders.find_order(db, user_id, order_id)
    evidence = Evidence(
        orders={order_id: orders.order_facts(order)},
        payments={order_id: [orders.payment_facts(p) for p in order.payments]},
        refunds={order_id: [orders.refund_facts(p) for p in order.payments if p.refund]},
    )
    return policy.decide(intent, evidence, policy.Target(order_id), **kwargs)


@pytest.mark.parametrize(
    ("intent", "order_id", "code"),
    [
        (Intent.PAYMENT_ISSUE, "ORD-1001", "PAID_BUT_PENDING"),
        (Intent.PAYMENT_ISSUE, "ORD-1002", "PAYMENT_FAILED"),
        (Intent.PAYMENT_ISSUE, "ORD-1003", "DUPLICATE_PAYMENT"),
        (Intent.PAYMENT_ISSUE, "ORD-1008", "PAYMENT_PROCESSING"),
        (Intent.PAYMENT_ISSUE, "ORD-1013", "NO_PAYMENT"),
        (Intent.DUPLICATE_CHARGE, "ORD-1004", "NO_DUPLICATE"),
        (Intent.ORDER_STATUS, "ORD-1012", "DELIVERY_LATE"),
        (Intent.REFUND_STATUS, "ORD-1009", "REFUND_IN_PROGRESS"),
        (Intent.REFUND_STATUS, "ORD-1010", "REFUND_COMPLETED"),
        (Intent.REFUND_STATUS, "ORD-1014", "REFUND_LATE"),
        (Intent.RETURN_REQUEST, "ORD-1005", "RETURN_ELIGIBLE"),
        (Intent.RETURN_REQUEST, "ORD-1006", "RETURN_WINDOW_CLOSED"),
        (Intent.RETURN_REQUEST, "ORD-1011", "NOT_RETURNABLE"),
        (Intent.CANCEL_ORDER, "ORD-1007", "CANCEL_PAID"),
        (Intent.CANCEL_ORDER, "ORD-1013", "CANCEL_UNPAID"),
        (Intent.CANCEL_ORDER, "ORD-1003", "CANCEL_NEEDS_REVIEW"),
        (Intent.CANCEL_ORDER, "ORD-1008", "CANCEL_WAIT_FOR_PAYMENT"),
    ],
)
def test_decisions(db, asha, intent, order_id, code):
    decision = decide(db, asha.id, intent, order_id)
    assert decision.code == code
    # Whatever the rules say, money never moves without a person.
    moves_money = {ActionType.REFUND_DUPLICATE, ActionType.REFUND_ORDER, ActionType.CANCEL_AND_REFUND}
    assert decision.requires_approval == (decision.action in moves_money)


def test_damage_overrides_the_category_but_not_the_window(db, asha):
    assert decide(db, asha.id, Intent.RETURN_REQUEST, "ORD-1011", damaged=True).code == "RETURN_DAMAGED"
    assert decide(db, asha.id, Intent.RETURN_REQUEST, "ORD-1006", damaged=True).code == "RETURN_WINDOW_CLOSED"


@pytest.mark.parametrize(("days", "code"), [(10, "RETURN_ELIGIBLE"), (11, "RETURN_WINDOW_CLOSED")])
def test_return_window_boundary(db, asha, days, code):
    db.get(Order, "ORD-1005").delivered_at = utcnow() - timedelta(days=days)
    assert decide(db, asha.id, Intent.RETURN_REQUEST, "ORD-1005").code == code


def test_business_days_skip_weekends():
    friday = datetime(2026, 12, 25, 12, tzinfo=UTC)
    assert business_days_between(friday, friday + timedelta(days=3)) == 1
    assert business_days_between(friday, friday + timedelta(days=7)) == 5
    assert business_days_between(friday, friday) == 0


def test_rules_agree_with_the_help_centre():
    text = " ".join(p.text for p in load_passages())
    for phrase in (
        f"within {policy.RETURN_WINDOW_DAYS} days of delivery",
        f"within {policy.REFUND_BUSINESS_DAYS} business days",
        f"up to {policy.PAYMENT_PROCESSING_HOURS} hours",
        f"more than {policy.DELIVERY_GRACE_DAYS} days past",
        "5 to 7 business days",
        "after 48 hours",
    ):
        assert phrase in text, phrase


@pytest.fixture
def queue(db, asha):
    def _queue(intent, order_id):
        decision = decide(db, asha.id, intent, order_id)
        result = actions.perform(db, decision, user_id=asha.id, conversation_id=None, evidence=[])
        db.commit()
        return result.approval_id

    return _queue


@pytest.fixture
def reviewer(db):
    return db.scalar(select(User).where(User.role == "agent")).id


def test_approving_a_cancellation_refunds_and_cancels(db, queue, reviewer):
    approval = actions.decide_approval(
        db, queue(Intent.CANCEL_ORDER, "ORD-1007"), reviewer_id=reviewer, approve=True, note=None
    )
    assert approval.status == ApprovalStatus.APPROVED
    assert db.get(Order, "ORD-1007").status == OrderStatus.CANCELLED
    assert db.scalar(select(Refund).where(Refund.payment_id == "TXN-5008")).amount_paise == 179900


def test_rejecting_changes_nothing(db, queue, reviewer):
    actions.decide_approval(
        db, queue(Intent.CANCEL_ORDER, "ORD-1007"), reviewer_id=reviewer, approve=False, note="no"
    )
    assert db.get(Order, "ORD-1007").status == OrderStatus.CONFIRMED
    assert db.scalar(select(Refund).where(Refund.payment_id == "TXN-5008")) is None


def test_a_request_can_only_be_decided_once(db, queue, reviewer):
    approval_id = queue(Intent.CANCEL_ORDER, "ORD-1007")
    assert actions.decide_approval(db, approval_id, reviewer_id=reviewer, approve=True, note=None)
    assert actions.decide_approval(db, approval_id, reviewer_id=reviewer, approve=True, note=None) is None
    assert len(db.scalars(select(Refund).where(Refund.payment_id == "TXN-5008")).all()) == 1


def test_approval_fails_if_the_order_shipped_meanwhile(db, queue, reviewer):
    approval_id = queue(Intent.CANCEL_ORDER, "ORD-1007")
    db.get(Order, "ORD-1007").status = OrderStatus.SHIPPED
    db.commit()
    approval = actions.decide_approval(db, approval_id, reviewer_id=reviewer, approve=True, note=None)
    assert approval.status == ApprovalStatus.FAILED
    assert db.scalar(select(Refund).where(Refund.payment_id == "TXN-5008")) is None


def test_cannot_queue_a_refund_for_another_customers_payment(db, asha):
    forged = Decision(
        code="X",
        action=ActionType.REFUND_ORDER,
        requires_approval=True,
        order_id="ORD-2001",
        payment_id="TXN-6001",
    )
    with pytest.raises(actions.ActionNotAllowed):
        actions.perform(db, forged, user_id=asha.id, conversation_id=None, evidence=[])
    assert db.scalar(select(Approval)) is None


def test_refund_actions_never_run_without_approval(db, asha):
    decision = Decision(code="X", action=ActionType.REFUND_ORDER, order_id="ORD-1005", payment_id="TXN-5006")
    with pytest.raises(actions.ActionNotAllowed):
        actions.perform(db, decision, user_id=asha.id, conversation_id=None, evidence=[])
    assert db.get(Payment, "TXN-5006").refund is None
