// Plain words for the codes the backend sends.

export const ORDER_STATUS: Record<string, string> = {
  PENDING_PAYMENT: "Waiting for payment",
  PAYMENT_FAILED: "Payment failed",
  CONFIRMED: "Confirmed",
  SHIPPED: "Shipped",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
  RETURNED: "Returned",
};

export const INTENT: Record<string, string> = {
  payment_issue: "Payment problem",
  duplicate_charge: "Charged twice",
  order_status: "Order status",
  refund_status: "Refund status",
  return_request: "Return request",
  cancel_order: "Cancel an order",
  policy_question: "General question",
  speak_to_human: "Wants a person",
  out_of_scope: "Not about the shop",
};

export const ACTION: Record<string, string> = {
  none: "No change made",
  confirm_order: "Order confirmed",
  cancel_unpaid_order: "Unpaid order cancelled",
  refund_duplicate_payment: "Refund the extra payment",
  return_and_refund: "Return and refund",
  cancel_and_refund: "Cancel and refund",
  escalate_to_human: "Passed to a person",
};

export const REASON: Record<string, string> = {
  DUPLICATE_PAYMENT: "The order has two successful payments.",
  RETURN_ELIGIBLE: "Delivered within the 10-day return window.",
  RETURN_DAMAGED: "The customer reports a damaged or wrong item.",
  CANCEL_PAID: "Paid, but not shipped yet.",
  DELIVERY_LATE: "The delivery is overdue.",
  REFUND_LATE: "The refund is overdue.",
  PAYMENT_STUCK: "The payment has been processing for over 24 hours.",
  CANCEL_NEEDS_REVIEW: "Cancellation of an order with two payments.",
  HUMAN_REQUESTED: "The customer asked for a person.",
};
