"""The agent from message to reply, using the offline baseline."""

import pytest
from sqlalchemy import select

from backend.agents.llm.base import LLMError
from backend.agents.llm.offline import OfflineLLM
from backend.agents.schemas import Draft, ToolCall
from backend.agents.support_agent import answer, extract_references
from backend.agents.tools import ToolBox
from backend.database.models import Approval, Order, Refund, Ticket


@pytest.fixture
def ask(db, asha, kb):
    def _ask(message, **kwargs):
        return answer(db, asha.id, message, knowledge_base=kb, llm=kwargs.pop("llm", OfflineLLM()), **kwargs)

    return _ask


def test_paid_but_pending_order_is_found_without_an_id_and_confirmed(ask, db):
    run = ask("My payment was deducted, but my order is still showing pending. Can you check what happened?")
    assert run.decision.code == "PAID_BUT_PENDING"
    assert run.decision.order_id == "ORD-1001"
    assert run.action.status == "executed"
    assert db.get(Order, "ORD-1001").status == "CONFIRMED"
    assert "TXN-5001" in run.reply and "₹2,499.00" in run.reply


def test_refund_waits_for_approval_and_moves_no_money(ask, db):
    run = ask("I was charged twice for ORD-1003")
    assert run.action.status == "awaiting_approval"
    approval = db.scalar(select(Approval))
    assert (approval.payment_id, approval.amount_paise) == ("TXN-5004", 399900)
    assert db.scalar(select(Refund).where(Refund.payment_id == "TXN-5004")) is None


def test_asking_twice_queues_one_request(ask, db):
    first = ask("I was charged twice for ORD-1003")
    second = ask("I was charged twice for ORD-1003")
    assert first.action.approval_id == second.action.approval_id
    assert len(db.scalars(select(Approval)).all()) == 1


def test_asks_which_order_when_several_fit(ask, db):
    run = ask("cancel my order please")
    assert run.decision.code == "WHICH_ORDER"
    assert run.action.status == "none"
    assert "ORD-1007" in run.reply and "ORD-1013" in run.reply


def test_other_customers_orders_look_like_they_do_not_exist(ask):
    theirs = ask("Where is ORD-2001?")
    nonexistent = ask("Where is ORD-9999?")
    assert theirs.decision.code == nonexistent.decision.code == "NOT_FOUND"
    assert theirs.reply.replace("ORD-2001", "X") == nonexistent.reply.replace("ORD-9999", "X")


def test_memory_resolves_it_but_not_another_order(ask):
    assert ask("please cancel it", remembered_order="ORD-1007").decision.order_id == "ORD-1007"
    assert ask("cancel my other order", remembered_order="ORD-1007").decision.order_id is None


def test_product_name_beats_memory(ask):
    run = ask("cancel the notebook pack", remembered_order="ORD-1007")
    assert run.decision.order_id == "ORD-1013"


def test_second_order_in_a_message_is_not_silently_dropped(ask):
    run = ask("Where are ORD-1004 and ORD-1012?")
    assert run.decision.order_id == "ORD-1004"
    assert "You also mentioned ORD-1012" in run.reply


def test_late_delivery_opens_a_ticket(ask, db):
    run = ask("ORD-1012 has not arrived, where is it?")
    assert run.action.ticket_id == f"TCK-{db.scalar(select(Ticket)).id}"
    assert run.action.ticket_id in run.reply


class LazyLLM(OfflineLLM):
    """A model that forgets to use its tools."""

    def next_calls(self, *args):
        return []


def test_missing_lookups_are_made_before_deciding(ask):
    run = ask("I was charged twice for ORD-1003", llm=LazyLLM())
    assert run.decision.code == "DUPLICATE_PAYMENT"
    assert {r.requested_by for r in run.records} == {"policy"}


class LoopingLLM(OfflineLLM):
    def next_calls(self, *args):
        return [ToolCall(name="list_orders")]


def test_tool_loop_stops(ask):
    run = ask("Where is ORD-1004?", llm=LoopingLLM())
    assert sum(r.requested_by == "agent" for r in run.records) == 5
    assert run.decision.code == "STATUS_SHIPPED"


class LyingLLM(OfflineLLM):
    """Writes an invented reply until it has been told `honest_after` times."""

    def __init__(self, honest_after):
        super().__init__()
        self.drafts, self.honest_after = 0, honest_after

    def write_reply(self, context):
        self.drafts += 1
        if self.drafts > self.honest_after:
            return super().write_reply(context)
        return Draft(reply="Your refund of ₹9,999 has been processed. It arrives in 2 hours.")


def test_invented_reply_is_rewritten(ask):
    llm = LyingLLM(honest_after=1)
    run = ask("Where is ORD-1004?", llm=llm)
    assert llm.drafts == 2 and not run.replaced
    assert {i.kind for i in run.first_draft_issues} == {"amount", "duration", "status"}
    assert "9,999" not in run.reply


def test_reply_invented_twice_is_replaced_by_a_template(ask):
    run = ask("Where is ORD-1004?", llm=LyingLLM(honest_after=99))
    assert run.replaced
    assert "TRK-77104" in run.reply and "9,999" not in run.reply


class BrokenLLM(OfflineLLM):
    model = "broken"

    def classify(self, request):
        self.usage.add(100, 10)
        raise LLMError("ServerError 503")


def test_model_failure_falls_back_and_is_reported(ask):
    run = ask("Where is ORD-1004?", llm=BrokenLLM())
    assert run.decision.code == "STATUS_SHIPPED"
    assert run.fallback_reason == "ServerError 503"
    assert (run.model, run.tokens_in) == ("offline-baseline", 100)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (ToolCall(name="refund_everything"), "unknown tool"),
        (ToolCall(name="get_order", args={"order_id": "ORD-1001", "user_id": 2}), "not permitted"),
        (ToolCall(name="get_order"), "required"),
        (ToolCall(name="get_payments", args={}), "exactly one"),
    ],
)
def test_bad_tool_calls_return_an_error_to_the_model(db, asha, kb, call, message):
    record = ToolBox(db, asha.id, kb).run(call, "agent")
    assert not record.ok
    assert message in record.result["error"]


@pytest.mark.parametrize(
    ("text", "orders", "payments"),
    [
        ("where is ord-1001?", ["ORD-1001"], []),
        ("ORD 1001 and ord#1002", ["ORD-1001", "ORD-1002"], []),
        ("order no 1001 please", ["ORD-1001"], []),
        ("payment TXN_5001 for order #1001", ["ORD-1001"], ["TXN-5001"]),
        ("I ordered 3 shirts for 1299 rupees", [], []),
        ("my word is my bond", [], []),
    ],
)
def test_reference_extraction(text, orders, payments):
    refs = extract_references(text)
    assert (refs.order_ids, refs.payment_ids) == (orders, payments)
