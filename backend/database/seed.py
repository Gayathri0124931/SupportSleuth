"""Simulated customers, orders and payments. Dates are relative to now, so that
return windows and delivery estimates stay realistic whenever the app is started."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.security import hash_password
from backend.database.models import (
    Order,
    OrderStatus,
    Payment,
    PaymentStatus,
    Refund,
    RefundStatus,
    Role,
    User,
    utcnow,
)

DEMO_PASSWORD = "demo-pass-123"  # simulated accounts only
OS, P, R = OrderStatus, PaymentStatus, RefundStatus

# id, item, rupees, status, age in days, extra order fields
ASHA_ORDERS = [
    ("ORD-1001", "Wireless headphones", 2499, OS.PENDING_PAYMENT, 0.1, {}),
    ("ORD-1002", "Steel water bottle set", 1299, OS.PAYMENT_FAILED, 1, {}),
    ("ORD-1003", "Mechanical keyboard", 3999, OS.CONFIRMED, 1, {}),
    ("ORD-1004", "Yoga mat", 899, OS.SHIPPED, 3, {"tracking_id": "TRK-77104", "eta": 2}),
    ("ORD-1005", "Running shoes", 5499, OS.DELIVERED, 8, {"delivered": 3}),
    ("ORD-1006", "Desk lamp", 2199, OS.DELIVERED, 46, {"delivered": 40}),
    ("ORD-1007", "Laptop sleeve", 1799, OS.CONFIRMED, 0.5, {}),
    ("ORD-1008", "Phone case", 749, OS.PENDING_PAYMENT, 0.02, {}),
    ("ORD-1009", "Cotton bedsheet", 999, OS.CANCELLED, 5, {}),
    ("ORD-1010", "Travel backpack", 1499, OS.RETURNED, 25, {"delivered": 20}),
    ("ORD-1011", "Digital gift card", 599, OS.DELIVERED, 2, {"delivered": 2, "returnable": False}),
    ("ORD-1012", "Office chair cushion", 2899, OS.SHIPPED, 14, {"tracking_id": "TRK-77112", "eta": -6}),
    ("ORD-1013", "Notebook pack", 1099, OS.PENDING_PAYMENT, 0.3, {}),
    ("ORD-1014", "Bluetooth speaker", 3299, OS.CANCELLED, 22, {}),
]
ROHAN_ORDERS = [
    ("ORD-2001", "Coffee grinder", 4599, OS.SHIPPED, 2, {"tracking_id": "TRK-88201", "eta": 3}),
    ("ORD-2002", "Smart watch", 15999, OS.PENDING_PAYMENT, 0.1, {}),
]
# id, order, status, method, age in days, failure reason
PAYMENTS = [
    ("TXN-5001", "ORD-1001", P.SUCCESS, "UPI", 0.1, None),
    ("TXN-5002", "ORD-1002", P.FAILED, "Debit card", 1, "Bank declined the transaction"),
    ("TXN-5003", "ORD-1003", P.SUCCESS, "Credit card", 1, None),
    ("TXN-5004", "ORD-1003", P.SUCCESS, "Credit card", 0.99, None),
    ("TXN-5005", "ORD-1004", P.SUCCESS, "UPI", 3, None),
    ("TXN-5006", "ORD-1005", P.SUCCESS, "Credit card", 8, None),
    ("TXN-5007", "ORD-1006", P.SUCCESS, "UPI", 46, None),
    ("TXN-5008", "ORD-1007", P.SUCCESS, "UPI", 0.5, None),
    ("TXN-5009", "ORD-1008", P.PENDING, "Net banking", 0.02, None),
    ("TXN-5010", "ORD-1009", P.SUCCESS, "Debit card", 5, None),
    ("TXN-5011", "ORD-1010", P.SUCCESS, "Credit card", 25, None),
    ("TXN-5012", "ORD-1011", P.SUCCESS, "UPI", 2, None),
    ("TXN-5013", "ORD-1012", P.SUCCESS, "UPI", 14, None),
    ("TXN-5014", "ORD-1014", P.SUCCESS, "Credit card", 22, None),
    ("TXN-6001", "ORD-2001", P.SUCCESS, "UPI", 2, None),
    ("TXN-6002", "ORD-2002", P.SUCCESS, "Credit card", 0.1, None),
]
# id, payment, status, age in days, completed days ago, reason
REFUNDS = [
    ("RFD-3001", "TXN-5010", R.PROCESSING, 2, None, "Order cancelled by customer"),
    ("RFD-3002", "TXN-5011", R.COMPLETED, 14, 10, "Item returned"),
    ("RFD-3003", "TXN-5014", R.PROCESSING, 20, None, "Order cancelled by customer"),
]

_hash_cache: dict[str, str] = {}


def seed(db: Session) -> None:
    """Insert the demo data once. Does nothing if the demo customer exists."""
    if db.scalar(select(User).where(User.email == "asha@example.com")):
        return
    now = utcnow()
    if "demo" not in _hash_cache:
        _hash_cache["demo"] = hash_password(DEMO_PASSWORD)
    password_hash = _hash_cache["demo"]
    asha = User(email="asha@example.com", name="Asha Verma", password_hash=password_hash)
    rohan = User(email="rohan@example.com", name="Rohan Mehta", password_hash=password_hash)
    agent = User(
        email="agent@example.com", name="Meera (Support)", password_hash=password_hash, role=Role.AGENT
    )
    db.add_all([asha, rohan, agent])
    db.flush()

    totals = {}
    for user, rows in ((asha, ASHA_ORDERS), (rohan, ROHAN_ORDERS)):
        for order_id, item, rupees, status, age, extra in rows:
            totals[order_id] = rupees * 100
            db.add(
                Order(
                    id=order_id,
                    user_id=user.id,
                    item=item,
                    total_paise=rupees * 100,
                    status=status,
                    returnable=extra.get("returnable", True),
                    tracking_id=extra.get("tracking_id"),
                    created_at=now - timedelta(days=age),
                    expected_delivery_at=now + timedelta(days=extra["eta"]) if "eta" in extra else None,
                    delivered_at=now - timedelta(days=extra["delivered"]) if "delivered" in extra else None,
                )
            )
    db.flush()
    amounts = {}
    for payment_id, order_id, status, method, age, failure in PAYMENTS:
        amounts[payment_id] = totals[order_id]
        db.add(
            Payment(
                id=payment_id,
                order_id=order_id,
                amount_paise=totals[order_id],
                method=method,
                status=status,
                failure_reason=failure,
                created_at=now - timedelta(days=age),
            )
        )
    db.flush()
    for refund_id, payment_id, status, age, completed, reason in REFUNDS:
        db.add(
            Refund(
                id=refund_id,
                payment_id=payment_id,
                amount_paise=amounts[payment_id],
                status=status,
                reason=reason,
                created_at=now - timedelta(days=age),
                completed_at=now - timedelta(days=completed) if completed else None,
            )
        )
    db.commit()
