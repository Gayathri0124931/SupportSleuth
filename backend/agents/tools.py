"""Tools the agent can call. All of them only read.

No tool accepts a user id. It comes from the login token through `ToolBox`, so the
language model has no way to ask for another customer's data.
"""

import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.orm import Session

from backend.agents.schemas import Evidence, ToolCall, ToolRecord
from backend.database.models import PaymentStatus
from backend.rag.retrieval import KnowledgeBase
from backend.services import orders


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ListOrdersArgs(_Args):
    pass


class GetOrderArgs(_Args):
    order_id: str = Field(max_length=20, description="Order ID such as ORD-1001")


class GetPaymentsArgs(_Args):
    order_id: str | None = Field(None, max_length=20, description="Order ID such as ORD-1001")
    payment_id: str | None = Field(None, max_length=20, description="Payment ID such as TXN-5001")

    @model_validator(mode="after")
    def _one_id(self):
        if bool(self.order_id) == bool(self.payment_id):
            raise ValueError("give exactly one of order_id and payment_id")
        return self


class GetRefundsArgs(_Args):
    order_id: str | None = Field(None, max_length=20, description="Order ID such as ORD-1001")
    refund_id: str | None = Field(None, max_length=20, description="Refund ID such as RFD-3001")

    @model_validator(mode="after")
    def _one_id(self):
        if bool(self.order_id) == bool(self.refund_id):
            raise ValueError("give exactly one of order_id and refund_id")
        return self


class SearchArgs(_Args):
    query: str = Field(min_length=1, max_length=2000, description="What to look up, in plain words")


TOOLS: dict[str, tuple[type[_Args], str]] = {
    "list_orders": (
        ListOrdersArgs,
        "List the customer's recent orders with their status and payment summary. "
        "Use it when the customer did not give an order ID.",
    ),
    "get_order": (GetOrderArgs, "Get one order: item, total, status, tracking and delivery dates."),
    "get_payments": (
        GetPaymentsArgs,
        "Get every payment made for an order. Give an order ID or a payment ID.",
    ),
    "get_refunds": (
        GetRefundsArgs,
        "Get every refund for an order. Give an order ID or a refund ID.",
    ),
    "search_knowledge_base": (
        SearchArgs,
        "Search the help centre for policies: payments, refunds, returns, shipping, "
        "orders, accounts, coupons, gift cards and warranty.",
    ),
}


class ToolBox:
    """Runs tool calls for one signed-in customer and collects the evidence."""

    def __init__(self, db: Session, user_id: int, knowledge_base: KnowledgeBase):
        self.db = db
        self.user_id = user_id
        self.knowledge_base = knowledge_base
        self.evidence = Evidence()

    def run(self, call: ToolCall, requested_by: str) -> ToolRecord:
        started = time.perf_counter()
        ok = True
        try:
            if call.name not in TOOLS:
                raise ValueError(f"unknown tool {call.name}")
            args = TOOLS[call.name][0].model_validate(call.args)
            result: Any = getattr(self, f"_{call.name}")(args)
        except ValidationError as error:
            ok, result = False, {"error": error.errors()[0]["msg"]}
        except ValueError as error:
            ok, result = False, {"error": str(error)}
        return ToolRecord(
            name=call.name,
            args=call.args,
            ok=ok,
            result=result,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            requested_by=requested_by,
        )

    def _missing(self, reference: str) -> dict:
        if reference not in self.evidence.not_found:
            self.evidence.not_found.append(reference)
        return {"found": False, "message": f"{reference} was not found in this customer's account"}

    def _list_orders(self, _args: ListOrdersArgs) -> dict:
        rows = [
            {
                "order_id": order.id,
                "item": order.item,
                "status": order.status.value,
                "successful_payments": sum(p.status == PaymentStatus.SUCCESS for p in order.payments),
                "refunds": sum(p.refund is not None for p in order.payments),
            }
            for order in orders.recent_orders(self.db, self.user_id)
        ]
        self.evidence.order_list = rows
        self.evidence.order_list_loaded = True
        return {"orders": rows}

    def _get_order(self, args: GetOrderArgs) -> dict:
        order = orders.find_order(self.db, self.user_id, args.order_id.upper())
        if order is None:
            return self._missing(args.order_id.upper())
        self.evidence.orders[order.id] = orders.order_facts(order)
        return self.evidence.orders[order.id]

    def _get_payments(self, args: GetPaymentsArgs) -> dict:
        if args.payment_id:
            payment = orders.find_payment(self.db, self.user_id, args.payment_id.upper())
            order = payment.order if payment else None
        else:
            order = orders.find_order(self.db, self.user_id, args.order_id.upper())
        if order is None:
            return self._missing((args.payment_id or args.order_id).upper())
        rows = [orders.payment_facts(p) for p in order.payments]
        self.evidence.payments[order.id] = rows
        return {"order_id": order.id, "payments": rows}

    def _get_refunds(self, args: GetRefundsArgs) -> dict:
        if args.refund_id:
            order = orders.find_order_by_refund(self.db, self.user_id, args.refund_id.upper())
        else:
            order = orders.find_order(self.db, self.user_id, args.order_id.upper())
        if order is None:
            return self._missing((args.refund_id or args.order_id).upper())
        rows = [orders.refund_facts(p) for p in order.payments if p.refund]
        self.evidence.refunds[order.id] = rows
        return {"order_id": order.id, "refunds": rows}

    def _search_knowledge_base(self, args: SearchArgs) -> dict:
        self.evidence.searched = True
        known = {p.id for p in self.evidence.passages}
        passages = self.knowledge_base.search(args.query, k=3)
        self.evidence.passages += [p for p in passages if p.id not in known]
        return {"passages": [p.model_dump() for p in passages]}
