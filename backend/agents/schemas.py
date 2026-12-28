"""Typed data passed between the agent's steps. Pydantic checks everything that comes
from the language model before the rest of the program may use it."""

import enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Intent(enum.StrEnum):
    PAYMENT_ISSUE = "payment_issue"
    DUPLICATE_CHARGE = "duplicate_charge"
    ORDER_STATUS = "order_status"
    REFUND_STATUS = "refund_status"
    RETURN_REQUEST = "return_request"
    CANCEL_ORDER = "cancel_order"
    POLICY_QUESTION = "policy_question"
    SPEAK_TO_HUMAN = "speak_to_human"
    OUT_OF_SCOPE = "out_of_scope"


class ActionType(enum.StrEnum):
    NONE = "none"
    CONFIRM_ORDER = "confirm_order"
    CANCEL_UNPAID = "cancel_unpaid_order"
    REFUND_DUPLICATE = "refund_duplicate_payment"
    REFUND_ORDER = "return_and_refund"
    CANCEL_AND_REFUND = "cancel_and_refund"
    ESCALATE = "escalate_to_human"


class Classification(BaseModel):
    """What the customer wants."""

    intent: Intent
    confidence: float = Field(ge=0, le=1)
    item_damaged: bool = Field(
        default=False, description="True if the item arrived damaged, defective or was the wrong item"
    )


class Draft(BaseModel):
    """A reply written for the customer."""

    reply: str = Field(min_length=1, max_length=2000)
    citations: list[str] = Field(
        default_factory=list, description="IDs of the knowledge base passages the reply relies on"
    )


class References(BaseModel):
    """IDs found in the customer's own words."""

    order_ids: list[str] = []
    payment_ids: list[str] = []
    refund_ids: list[str] = []

    @property
    def any(self) -> bool:
        return bool(self.order_ids or self.payment_ids or self.refund_ids)


class Passage(BaseModel):
    id: str
    title: str
    text: str
    score: float


class Evidence(BaseModel):
    """Facts returned by tools. Replies may only state what is in here."""

    orders: dict[str, dict] = {}
    payments: dict[str, list[dict]] = {}
    refunds: dict[str, list[dict]] = {}
    order_list: list[dict] = []
    order_list_loaded: bool = False
    passages: list[Passage] = []
    searched: bool = False
    not_found: list[str] = []


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    args: dict[str, Any] = {}
    id: str | None = None


class ToolRecord(BaseModel):
    """One executed tool call, kept for the trace shown in the interface."""

    name: str
    args: dict[str, Any]
    ok: bool
    result: Any
    duration_ms: float
    requested_by: Literal["agent", "policy"]


class Decision(BaseModel):
    """What the policy engine decided, and the facts behind it."""

    code: str
    action: ActionType = ActionType.NONE
    requires_approval: bool = False
    order_id: str | None = None
    payment_id: str | None = None
    facts: dict[str, Any] = {}


class ActionResult(BaseModel):
    status: Literal["none", "executed", "awaiting_approval", "escalated", "failed"]
    order_status: str | None = None
    approval_id: int | None = None
    ticket_id: str | None = None


class Issue(BaseModel):
    """Something in a reply that the evidence does not support."""

    kind: Literal["id", "amount", "duration", "percentage", "date", "status", "citation"]
    text: str


class Usage(BaseModel):
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def add(self, tokens_in: int, tokens_out: int) -> None:
        self.calls += 1
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
