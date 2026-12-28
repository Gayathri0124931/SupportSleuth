"""Reply templates, one per decision code.

They only insert values taken from the evidence, so they are always safe to send. The
offline baseline uses them, and they replace a model reply that fails the fact check.
"""

from backend.agents.schemas import ActionResult, Decision, Draft, Evidence

STATUS_WORDS = {
    "PENDING_PAYMENT": "waiting for payment",
    "PAYMENT_FAILED": "on hold because the payment failed",
    "CONFIRMED": "confirmed",
    "SHIPPED": "shipped",
    "DELIVERED": "delivered",
    "CANCELLED": "cancelled",
    "RETURNED": "returned",
}

_APPROVAL = " A support specialist will review it, usually within 1 business day."
_REFUND_TIME = " Once approved, the money reaches your original payment method within 7 business days."

TEMPLATES = {
    "PAID_BUT_PENDING": (
        "I checked order {order[order_id]} ({order[item]}). Your payment {payment[payment_id]} of "
        "{payment[amount]} was successful, but the order had not been updated. I have confirmed the "
        "order now, so you do not need to pay again."
    ),
    "PAYMENT_OK": (
        "Your payment {payment[payment_id]} of {payment[amount]} for order {order[order_id]} was "
        "successful. The order is {status}, so there is nothing you need to do."
    ),
    "PAYMENT_PROCESSING": (
        "Your payment {payment[payment_id]} of {payment[amount]} for order {order[order_id]} is still "
        "being processed by the bank. This can take up to 24 hours. Please do not pay again in the "
        "meantime."
    ),
    "PAYMENT_STUCK": (
        "Your payment {payment[payment_id]} of {payment[amount]} for order {order[order_id]} has been in "
        "processing for longer than 24 hours, which is not normal. I have passed this to a support "
        "specialist as ticket {ticket}. Please do not pay again."
    ),
    "PAYMENT_FAILED": (
        "Your payment {payment[payment_id]} of {payment[amount]} for order {order[order_id]} did not go "
        "through. Reason: {payment[failure_reason]}. If the money left your account, your bank returns it "
        "automatically within 5 to 7 business days. You can place the order again at any time."
    ),
    "NO_PAYMENT": (
        "I could not find any payment for order {order[order_id]} ({order[item]}). The order is {status}. "
        "If you see a deduction on your bank statement, please send me the payment ID, which starts "
        "with TXN."
    ),
    "DUPLICATE_PAYMENT": (
        "You are right: order {order[order_id]} was charged twice. Payment {kept_payment[payment_id]} pays "
        "for the order. I have requested a refund of {payment[amount]} for the extra payment "
        "{payment[payment_id]}." + _APPROVAL + _REFUND_TIME
    ),
    "DUPLICATE_ALREADY_REFUNDED": (
        "The extra payment for order {order[order_id]} is already being refunded. The refund ID is "
        "{refund[refund_id]} and the amount is {refund[amount]}."
    ),
    "NO_DUPLICATE": (
        "I checked order {order[order_id]} and it does not have more than one successful payment. If your "
        "bank shows two deductions, one may be a temporary hold. Please send me the payment ID if it stays."
    ),
    "STATUS_CONFIRMED": (
        "Your order {order[order_id]} ({order[item]}) is confirmed and has not shipped yet. You get a "
        "tracking ID as soon as it ships."
    ),
    "STATUS_SHIPPED": (
        "Your order {order[order_id]} ({order[item]}) is on its way. The tracking ID is "
        "{order[tracking_id]} and the expected delivery date is {order[expected_delivery]}."
    ),
    "STATUS_DELIVERED": (
        "Our records show order {order[order_id]} ({order[item]}) as delivered on {order[delivered_on]}. "
        "If you did not receive it, reply and ask for a person, and we will look into it."
    ),
    "STATUS_CANCELLED": "Order {order[order_id]} ({order[item]}) is cancelled.",
    "STATUS_RETURNED": "Order {order[order_id]} ({order[item]}) is recorded as returned.",
    "DELIVERY_LATE": (
        "I am sorry, order {order[order_id]} ({order[item]}) is late. It was expected on "
        "{order[expected_delivery]}. I have opened ticket {ticket} so that a support specialist can "
        "investigate with the courier. The tracking ID is {order[tracking_id]}."
    ),
    "NO_REFUND": (
        "I could not find a refund for order {order[order_id]} ({order[item]}). The order is {status}. If "
        "you want to cancel or return it, tell me and I will check whether that is possible."
    ),
    "REFUND_IN_PROGRESS": (
        "Your refund {refund[refund_id]} of {refund[amount]} for order {order[order_id]} started on "
        "{refund[started_on]} and is being processed. It reaches your original payment method "
        "({refund[method]}) within 7 business days of that date."
    ),
    "REFUND_COMPLETED": (
        "Your refund {refund[refund_id]} of {refund[amount]} for order {order[order_id]} was completed on "
        "{refund[completed_on]}. It went to your original payment method ({refund[method]})."
    ),
    "REFUND_LATE": (
        "I am sorry, your refund {refund[refund_id]} of {refund[amount]} for order {order[order_id]} should "
        "have arrived by now. It started on {refund[started_on]}. I have opened ticket {ticket} so that "
        "our payment team can trace it with the bank."
    ),
    "RETURN_ELIGIBLE": (
        "Order {order[order_id]} ({order[item]}) was delivered on {order[delivered_on]}, so it can still be "
        "returned. I have requested the return and a refund of {payment[amount]}." + _APPROVAL + _REFUND_TIME
    ),
    "RETURN_DAMAGED": (
        "I am sorry about the problem with your {order[item]}. I have requested a return and a full refund "
        "of {payment[amount]} for order {order[order_id]}." + _APPROVAL + _REFUND_TIME
    ),
    "RETURN_WINDOW_CLOSED": (
        "Order {order[order_id]} ({order[item]}) was delivered on {order[delivered_on]}. Items can be "
        "returned within 10 days of delivery, so this order can no longer be returned."
    ),
    "NOT_RETURNABLE": (
        "I am sorry, but your {order[item]} from order {order[order_id]} belongs to a category that cannot "
        "be returned unless it arrived damaged or defective. If that happened, tell me what is wrong."
    ),
    "NOT_DELIVERED": (
        "Order {order[order_id]} ({order[item]}) is {status} at the moment. You can ask for a return within "
        "10 days of delivery."
    ),
    "CANCEL_PAID": (
        "Order {order[order_id]} ({order[item]}) has not shipped, so it can be cancelled. I have requested "
        "the cancellation and a refund of {payment[amount]}." + _APPROVAL + _REFUND_TIME
    ),
    "CANCEL_UNPAID": (
        "I have cancelled order {order[order_id]} ({order[item]}). You had not been charged for it, so no "
        "refund is needed."
    ),
    "CANCEL_WAIT_FOR_PAYMENT": (
        "The payment {payment[payment_id]} for order {order[order_id]} is still being processed, so I cannot "
        "cancel the order yet. This can take up to 24 hours. Please ask again when it has finished."
    ),
    "CANCEL_NEEDS_REVIEW": (
        "Order {order[order_id]} has more than one successful payment, so a support specialist needs to "
        "handle this cancellation. I have opened ticket {ticket}."
    ),
    "ALREADY_CANCELLED": "Order {order[order_id]} ({order[item]}) is already cancelled.",
    "TOO_LATE_TO_CANCEL": (
        "Order {order[order_id]} ({order[item]}) is already {status}, so it cannot be cancelled. You can ask "
        "for a return within 10 days of delivery."
    ),
    "NOT_FOUND": (
        "I could not find {reference} in your account. Please check the ID, and make sure you are signed in "
        "with the account you used for the order."
    ),
    "NO_ORDERS": "I could not find any orders in your account.",
    "HUMAN_REQUESTED": (
        "I have passed your conversation to a support specialist. Your ticket is {ticket}, and they will "
        "reply here."
    ),
    "KB_NO_ANSWER": (
        'I could not find this in our help centre, and I do not want to guess. Reply "talk to a person" '
        "and I will pass your question to a support specialist."
    ),
    "OUT_OF_SCOPE": (
        "I can help with DemoStore orders, payments, refunds, returns and store policies. What can I check "
        "for you?"
    ),
    "UNCLEAR": (
        "I am not sure what you need. Is it about a payment, an order, a refund or a return? If you have an "
        "order ID, please include it."
    ),
    "ACTION_FAILED": (
        "I looked at order {order[order_id]}, but I could not complete the change because its records were "
        "just updated. Please ask me again in a moment."
    ),
}


def from_template(decision: Decision, action: ActionResult, evidence: Evidence) -> Draft:
    if decision.code == "ANSWER_FROM_KB":
        best = evidence.passages[0]
        return Draft(reply=best.text, citations=[best.id])
    if decision.code == "WHICH_ORDER":
        lines = [
            f"- {o['order_id']}: {o['item']} ({STATUS_WORDS[o['status']]})" for o in decision.facts["orders"]
        ]
        return Draft(reply="Which order do you mean? Please tell me its ID.\n" + "\n".join(lines))
    code = "ACTION_FAILED" if action.status == "failed" else decision.code
    order = decision.facts.get("order", {})
    values = {**decision.facts, "status": STATUS_WORDS.get(order.get("status")), "ticket": action.ticket_id}
    reply = TEMPLATES[code].format_map(values)
    if code == "ALREADY_CANCELLED" and "refund" in decision.facts:
        refund = decision.facts["refund"]
        reply += f" Refund {refund['refund_id']} of {refund['amount']} started on {refund['started_on']}."
    return Draft(reply=reply)
