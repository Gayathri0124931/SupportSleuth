"""The rules that decide what may be done.

The language model investigates and writes, but it never chooses an action. Given an
intent and the evidence the tools returned, `decide` picks the action from fixed rules,
so a clever prompt cannot talk the system into a refund.
"""

import re
from dataclasses import dataclass, field
from itertools import pairwise

from backend.agents.schemas import (
    ActionType,
    Decision,
    Evidence,
    Intent,
    References,
    ToolCall,
)

RETURN_WINDOW_DAYS = 10
REFUND_BUSINESS_DAYS = 7
PAYMENT_PROCESSING_HOURS = 24
DELIVERY_GRACE_DAYS = 2

# General rules a reply may always mention. They match the knowledge base.
POLICY_FACTS = [
    "A support specialist usually finishes a review within 1 business day.",
    f"Approved refunds reach the original payment method within {REFUND_BUSINESS_DAYS} business days.",
    "If a payment failed, the bank reverses the money within 5 to 7 business days.",
    f"A payment can stay in processing for up to {PAYMENT_PROCESSING_HOURS} hours.",
    f"Items can be returned within {RETURN_WINDOW_DAYS} days of delivery.",
    "After a return is approved, a courier collects the item within 3 business days.",
    "Unpaid orders are cancelled automatically after 48 hours.",
]

_OTHER_ORDER = re.compile(r"\b(another|different|other)\b", re.I)

ORDER_INTENTS = {
    Intent.PAYMENT_ISSUE,
    Intent.DUPLICATE_CHARGE,
    Intent.ORDER_STATUS,
    Intent.REFUND_STATUS,
    Intent.RETURN_REQUEST,
    Intent.CANCEL_ORDER,
}
# The tools whose results each intent needs before a decision is allowed.
REQUIRED_TOOLS = {
    Intent.PAYMENT_ISSUE: ("get_order", "get_payments"),
    Intent.DUPLICATE_CHARGE: ("get_order", "get_payments", "get_refunds"),
    Intent.ORDER_STATUS: ("get_order", "get_payments"),
    Intent.REFUND_STATUS: ("get_order", "get_refunds"),
    Intent.RETURN_REQUEST: ("get_order", "get_payments", "get_refunds"),
    Intent.CANCEL_ORDER: ("get_order", "get_payments", "get_refunds"),
}


@dataclass
class Target:
    """The order a request is about, or why it is not known."""

    order_id: str | None = None
    not_found: str | None = None
    candidates: list[str] = field(default_factory=list)


def _fits_problem(order: dict, intent: Intent) -> bool:
    status, paid = order["status"], order["successful_payments"]
    match intent:
        case Intent.PAYMENT_ISSUE:
            return status == "PENDING_PAYMENT" and paid > 0
        case Intent.DUPLICATE_CHARGE:
            return paid > 1 and order["refunds"] == 0
        case Intent.REFUND_STATUS:
            return order["refunds"] > 0
        case Intent.ORDER_STATUS:
            return status == "SHIPPED"
        case Intent.RETURN_REQUEST:
            return status == "DELIVERED"
        case Intent.CANCEL_ORDER:
            return status in ("CONFIRMED", "PENDING_PAYMENT", "PAYMENT_FAILED")
    return False


_GENERIC_WORDS = {"card", "case", "pack", "set"}


def _words(text: str) -> list[str]:
    return [w.removesuffix("s") for w in re.findall(r"[a-z]+", text.lower())]


def _orders_named_in(message: str, orders: list[dict]) -> list[str]:
    """Orders whose product the message names: two neighbouring words of the product
    name ("office chair"), or its last word unless that is a generic one ("cushion")."""
    words = _words(message)
    pairs = set(pairwise(words))
    found = []
    for order in orders:
        item = _words(order["item"])
        last_word_named = item[-1] not in _GENERIC_WORDS and item[-1] in words
        if last_word_named or pairs & set(pairwise(item)):
            found.append(order["order_id"])
    return found


def find_target(
    intent: Intent,
    evidence: Evidence,
    refs: References,
    message: str = "",
    remembered: str | None = None,
) -> Target:
    """Work out which order a request is about, from the strongest clue to the weakest:
    an ID, a product name, the order discussed just before, or the only order that fits
    the problem. If several fit, return them all so that the customer can choose."""
    if refs.any:
        if refs.order_ids:
            first = refs.order_ids[0]
            return Target(not_found=first) if first in evidence.not_found else Target(first)
        for groups, key, wanted in (
            (evidence.payments, "payment_id", refs.payment_ids),
            (evidence.refunds, "refund_id", refs.refund_ids),
        ):
            for order_id, rows in groups.items():
                if any(row[key] in wanted for row in rows):
                    return Target(order_id)
        return Target(not_found=(refs.payment_ids + refs.refund_ids)[0])

    named = _orders_named_in(message, evidence.order_list)
    if len(named) == 1:
        return Target(named[0])
    if remembered and not named and not _OTHER_ORDER.search(message):
        return Target(remembered)
    pool = [o for o in evidence.order_list if not named or o["order_id"] in named]
    fitting = [o["order_id"] for o in pool if _fits_problem(o, intent)]
    if len(fitting) == 1:
        return Target(fitting[0])
    return Target(candidates=(fitting or [o["order_id"] for o in pool])[:5])


def required_calls(
    intent: Intent,
    evidence: Evidence,
    refs: References,
    message: str = "",
    remembered: str | None = None,
) -> list[ToolCall]:
    """Tool calls still needed before `decide` may run. If the language model skipped
    one, the graph makes the call itself, so decisions never rest on missing evidence."""
    if intent == Intent.POLICY_QUESTION:
        needed = [] if evidence.searched else [("search_knowledge_base", {"query": message})]
        return [ToolCall(name=name, args=args) for name, args in needed]
    if intent not in ORDER_INTENTS:
        return []
    if not refs.any and not evidence.order_list_loaded:
        return [ToolCall(name="list_orders")]
    target = find_target(intent, evidence, refs, message, remembered)
    if target.not_found and target.not_found not in evidence.not_found:
        # A payment or refund ID has been given but not looked up yet.
        if refs.payment_ids:
            return [ToolCall(name="get_payments", args={"payment_id": refs.payment_ids[0]})]
        return [ToolCall(name="get_refunds", args={"refund_id": refs.refund_ids[0]})]
    if not target.order_id:
        return []
    loaded = {
        "get_order": evidence.orders,
        "get_payments": evidence.payments,
        "get_refunds": evidence.refunds,
    }
    return [
        ToolCall(name=tool, args={"order_id": target.order_id})
        for tool in REQUIRED_TOOLS[intent]
        if target.order_id not in loaded[tool]
    ]


def decide(intent: Intent, evidence: Evidence, target: Target, *, damaged: bool = False) -> Decision:
    match intent:
        case Intent.SPEAK_TO_HUMAN:
            return Decision(code="HUMAN_REQUESTED", action=ActionType.ESCALATE)
        case Intent.OUT_OF_SCOPE:
            return Decision(code="OUT_OF_SCOPE")
        case Intent.POLICY_QUESTION:
            return Decision(code="ANSWER_FROM_KB" if evidence.passages else "KB_NO_ANSWER")

    if target.not_found:
        return Decision(code="NOT_FOUND", facts={"reference": target.not_found})
    if not target.order_id:
        listed = [o for o in evidence.order_list if o["order_id"] in target.candidates]
        return Decision(code="WHICH_ORDER" if listed else "NO_ORDERS", facts={"orders": listed})

    order = evidence.orders[target.order_id]
    payments = evidence.payments.get(target.order_id, [])
    refunds = evidence.refunds.get(target.order_id, [])
    handler = {
        Intent.PAYMENT_ISSUE: _payment_issue,
        Intent.DUPLICATE_CHARGE: _duplicate_charge,
        Intent.ORDER_STATUS: _order_status,
        Intent.REFUND_STATUS: _refund_status,
        Intent.RETURN_REQUEST: _return_request,
        Intent.CANCEL_ORDER: _cancel_order,
    }[intent]
    decision = handler(order, payments, refunds, damaged)
    decision.order_id = target.order_id
    decision.facts = {"order": order, **decision.facts}
    return decision


def _with_status(payments: list[dict], status: str) -> list[dict]:
    return [p for p in payments if p["status"] == status]


def _payment_issue(order, payments, refunds, damaged) -> Decision:
    paid = _with_status(payments, "SUCCESS")
    if len(paid) > 1:
        return _duplicate_charge(order, payments, refunds, damaged)
    if paid:
        if order["status"] in ("PENDING_PAYMENT", "PAYMENT_FAILED"):
            return Decision(
                code="PAID_BUT_PENDING",
                action=ActionType.CONFIRM_ORDER,
                payment_id=paid[0]["payment_id"],
                facts={"payment": paid[0]},
            )
        return Decision(code="PAYMENT_OK", facts={"payment": paid[0]})
    if pending := _with_status(payments, "PENDING"):
        if pending[-1]["hours_processing"] >= PAYMENT_PROCESSING_HOURS:
            return Decision(code="PAYMENT_STUCK", action=ActionType.ESCALATE, facts={"payment": pending[-1]})
        return Decision(code="PAYMENT_PROCESSING", facts={"payment": pending[-1]})
    if failed := _with_status(payments, "FAILED"):
        return Decision(code="PAYMENT_FAILED", facts={"payment": failed[-1]})
    return Decision(code="NO_PAYMENT")


def _duplicate_charge(order, payments, refunds, damaged) -> Decision:
    paid = _with_status(payments, "SUCCESS")
    refunded = {r["payment_id"]: r for r in refunds}
    extra = [p for p in paid[1:] if p["payment_id"] not in refunded]
    if len(paid) > 1 and not extra:
        return Decision(code="DUPLICATE_ALREADY_REFUNDED", facts={"refund": refunds[-1]})
    if extra:
        return Decision(
            code="DUPLICATE_PAYMENT",
            action=ActionType.REFUND_DUPLICATE,
            requires_approval=True,
            payment_id=extra[0]["payment_id"],
            facts={"payment": extra[0], "kept_payment": paid[0]},
        )
    if paid or not payments:
        return Decision(code="NO_DUPLICATE", facts={"payment": paid[0]} if paid else {})
    return _payment_issue(order, payments, refunds, damaged)


def _order_status(order, payments, refunds, damaged) -> Decision:
    status = order["status"]
    if status == "SHIPPED" and order.get("days_overdue", 0) > DELIVERY_GRACE_DAYS:
        return Decision(code="DELIVERY_LATE", action=ActionType.ESCALATE)
    if status in ("PENDING_PAYMENT", "PAYMENT_FAILED"):
        return _payment_issue(order, payments, refunds, damaged)
    return Decision(code=f"STATUS_{status}")


def _refund_status(order, payments, refunds, damaged) -> Decision:
    if not refunds:
        return Decision(code="NO_REFUND")
    refund = refunds[-1]
    if refund["status"] == "COMPLETED":
        return Decision(code="REFUND_COMPLETED", facts={"refund": refund})
    if refund["business_days_elapsed"] > REFUND_BUSINESS_DAYS:
        return Decision(code="REFUND_LATE", action=ActionType.ESCALATE, facts={"refund": refund})
    return Decision(code="REFUND_IN_PROGRESS", facts={"refund": refund})


def _return_request(order, payments, refunds, damaged) -> Decision:
    if refunds:
        return _refund_status(order, payments, refunds, damaged)
    status = order["status"]
    if status in ("PENDING_PAYMENT", "PAYMENT_FAILED", "CONFIRMED"):
        # Nothing has shipped, so getting the money back means cancelling.
        return _cancel_order(order, payments, refunds, damaged)
    if status != "DELIVERED":
        return Decision(code="NOT_DELIVERED")
    if order["days_since_delivery"] > RETURN_WINDOW_DAYS:
        return Decision(code="RETURN_WINDOW_CLOSED")
    if not order["returnable_category"] and not damaged:
        return Decision(code="NOT_RETURNABLE")
    paid = _with_status(payments, "SUCCESS")
    if not paid:
        return Decision(code="NO_PAYMENT")
    return Decision(
        code="RETURN_DAMAGED" if damaged else "RETURN_ELIGIBLE",
        action=ActionType.REFUND_ORDER,
        requires_approval=True,
        payment_id=paid[0]["payment_id"],
        facts={"payment": paid[0]},
    )


def _cancel_order(order, payments, refunds, damaged) -> Decision:
    status = order["status"]
    if status == "CANCELLED":
        return Decision(code="ALREADY_CANCELLED", facts={"refund": refunds[-1]} if refunds else {})
    if status in ("SHIPPED", "DELIVERED", "RETURNED"):
        return Decision(code="TOO_LATE_TO_CANCEL")
    paid = _with_status(payments, "SUCCESS")
    if len(paid) > 1:
        # Two payments to return: more than one refund is for a person to sort out.
        return Decision(code="CANCEL_NEEDS_REVIEW", action=ActionType.ESCALATE)
    if paid:
        return Decision(
            code="CANCEL_PAID",
            action=ActionType.CANCEL_AND_REFUND,
            requires_approval=True,
            payment_id=paid[0]["payment_id"],
            facts={"payment": paid[0]},
        )
    if pending := _with_status(payments, "PENDING"):
        return Decision(code="CANCEL_WAIT_FOR_PAYMENT", facts={"payment": pending[-1]})
    return Decision(code="CANCEL_UNPAID", action=ActionType.CANCEL_UNPAID)
