"""The support agent as a LangGraph graph.

    classify -> investigate <-> tools -> check_evidence -> decide -> act -> write -> verify
                                              |  ^                            ^        |
                                              +--+ fetch what is missing      +--------+ once

The language model works in classify, investigate and write. Everything that can change
data (decide, act) and the final fact check (verify) is ordinary code.
"""

import logging
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from sqlalchemy.orm import Session

from backend.agents import replies
from backend.agents.llm.base import LLMError, ReplyContext, Request, SupportLLM
from backend.agents.llm.offline import OfflineLLM
from backend.agents.schemas import (
    ActionResult,
    Classification,
    Decision,
    Draft,
    Intent,
    Issue,
    References,
    ToolCall,
    ToolRecord,
)
from backend.agents.tools import ToolBox
from backend.agents.verifier import verify
from backend.core.config import cost_usd, get_settings
from backend.rag.retrieval import KnowledgeBase, get_knowledge_base
from backend.services import actions, policy

log = logging.getLogger(__name__)
MIN_CONFIDENCE = 0.25
_REFERENCE = re.compile(r"\b(ORD|TXN|RFD)[\s\-_#:]*([A-Z0-9]*\d[A-Z0-9]*)\b", re.I)
_BARE_ORDER = re.compile(r"\border\s*(?:id|no\.?|number)?\s*(?:is\s*)?[#:]?\s*(\d{4,6})\b", re.I)


def extract_references(message: str) -> References:
    """Read IDs with a pattern instead of asking the model, which could make one up."""
    found: dict[str, list[str]] = {"ORD": [], "TXN": [], "RFD": []}
    for match in _REFERENCE.finditer(message):
        reference = f"{match[1].upper()}-{match[2].upper()}"
        if reference not in found[match[1].upper()]:
            found[match[1].upper()].append(reference)
    if not found["ORD"]:
        found["ORD"] = list(dict.fromkeys(f"ORD-{n}" for n in _BARE_ORDER.findall(message)))
    return References(order_ids=found["ORD"], payment_ids=found["TXN"], refund_ids=found["RFD"])


@dataclass
class Deps:
    """What one run needs besides its state."""

    db: Session
    user_id: int
    conversation_id: int | None
    llm: SupportLLM
    tools: ToolBox
    fallback_reason: str | None = None

    def ask(self, method: str, *args):
        """Call the model. If it fails, use the offline baseline for the rest of the run."""
        try:
            return getattr(self.llm, method)(*args)
        except LLMError as error:
            log.warning("%s failed in %s (%s). Using the offline baseline.", self.llm.model, method, error)
            self.fallback_reason = str(error)
            offline = OfflineLLM()
            offline.usage = self.llm.usage  # tokens already spent still count
            self.llm = offline
            return getattr(offline, method)(*args)


class State(TypedDict, total=False):
    request: Request
    classification: Classification
    pending: list[ToolCall]
    last_results: list[ToolRecord]
    records: list[ToolRecord]
    steps: int
    decision: Decision
    action: ActionResult
    draft: Draft
    issues: list[Issue]
    first_draft_issues: list[Issue] | None
    replaced: bool


def classify(state: State, runtime: Runtime[Deps]) -> State:
    return {"classification": runtime.context.ask("classify", state["request"])}


def after_classify(state: State) -> str:
    found = state["classification"]
    needs_facts = found.intent in policy.ORDER_INTENTS or found.intent == Intent.POLICY_QUESTION
    return "investigate" if needs_facts and found.confidence >= MIN_CONFIDENCE else "decide"


def investigate(state: State, runtime: Runtime[Deps]) -> State:
    deps = runtime.context
    calls = deps.ask(
        "next_calls",
        state["request"],
        state["classification"],
        deps.tools.evidence,
        state.get("last_results", []),
    )
    return {"pending": calls, "steps": state.get("steps", 0) + 1}


def after_investigate(state: State) -> str:
    if state["pending"] and state["steps"] <= get_settings().max_agent_steps:
        return "tools"
    return "check_evidence"


def _run(state: State, deps: Deps, calls: list[ToolCall], requested_by: str) -> State:
    results = [deps.tools.run(call, requested_by) for call in calls]
    return {"last_results": results, "records": state.get("records", []) + results}


def tools(state: State, runtime: Runtime[Deps]) -> State:
    return _run(state, runtime.context, state["pending"], "agent")


def check_evidence(state: State, runtime: Runtime[Deps]) -> State:
    """Fetch anything the rules need that the model did not look up."""
    deps, request = runtime.context, state["request"]
    for _ in range(4):  # list, then up to three lookups for the order found
        calls = policy.required_calls(
            state["classification"].intent,
            deps.tools.evidence,
            request.refs,
            request.message,
            request.remembered_order,
        )
        if not calls:
            break
        state = {**state, **_run(state, deps, calls, "policy")}
    return {"records": state.get("records", [])}


def decide(state: State, runtime: Runtime[Deps]) -> State:
    found, request = state["classification"], state["request"]
    if found.confidence < MIN_CONFIDENCE:
        return {"decision": Decision(code="UNCLEAR")}
    evidence = runtime.context.tools.evidence
    target = policy.find_target(
        found.intent, evidence, request.refs, request.message, request.remembered_order
    )
    return {"decision": policy.decide(found.intent, evidence, target, damaged=found.item_damaged)}


def act(state: State, runtime: Runtime[Deps]) -> State:
    deps = runtime.context
    try:
        with deps.db.begin_nested():
            result = actions.perform(
                deps.db,
                state["decision"],
                user_id=deps.user_id,
                conversation_id=deps.conversation_id,
                evidence=[r.model_dump(mode="json") for r in state.get("records", []) if r.ok],
            )
    except actions.ActionNotAllowed as error:
        log.info("Action refused: %s", error)
        result = ActionResult(status="failed")
    return {"action": result}


def write(state: State, runtime: Runtime[Deps]) -> State:
    deps = runtime.context
    context = ReplyContext(
        request=state["request"],
        classification=state["classification"],
        evidence=deps.tools.evidence,
        decision=state["decision"],
        action=state["action"],
        problems=state.get("issues", []),
    )
    return {"draft": deps.ask("write_reply", context)}


def check_reply(state: State, runtime: Runtime[Deps]) -> State:
    evidence = runtime.context.tools.evidence
    issues = verify(state["draft"], state["decision"], state["action"], evidence, state["request"].message)
    if state.get("first_draft_issues") is None:
        return {"issues": issues, "first_draft_issues": issues}
    if issues:  # the second attempt failed too: send a template that is always correct
        safe = replies.from_template(state["decision"], state["action"], evidence)
        return {"issues": issues, "draft": safe, "replaced": True}
    return {"issues": []}


def after_check(state: State) -> str:
    return "write" if state["issues"] and not state.get("replaced") else END


@lru_cache
def build_graph():
    graph = StateGraph(State, context_schema=Deps)
    for name, node in {
        "classify": classify,
        "investigate": investigate,
        "tools": tools,
        "check_evidence": check_evidence,
        "decide": decide,
        "act": act,
        "write": write,
        "verify": check_reply,
    }.items():
        graph.add_node(name, node)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges("classify", after_classify, ["investigate", "decide"])
    graph.add_conditional_edges("investigate", after_investigate, ["tools", "check_evidence"])
    graph.add_edge("tools", "investigate")
    graph.add_edge("check_evidence", "decide")
    graph.add_edge("decide", "act")
    graph.add_edge("act", "write")
    graph.add_edge("write", "verify")
    graph.add_conditional_edges("verify", after_check, ["write", END])
    return graph.compile()


def make_llm(provider: str | None = None) -> SupportLLM:
    if (provider or get_settings().resolved_llm_provider) == "gemini":
        from backend.agents.llm.gemini import GeminiLLM

        return GeminiLLM()
    return OfflineLLM()


@dataclass
class RunResult:
    reply: str
    classification: Classification
    decision: Decision
    action: ActionResult
    records: list[ToolRecord]
    passages: list
    citations: list[str]
    first_draft_issues: list[Issue]
    replaced: bool
    model: str
    fallback_reason: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float | None
    latency_ms: int
    evidence: object = field(repr=False, default=None)

    def as_dict(self) -> dict:
        """The answer in the form the API sends and stores."""
        return {
            "reply": self.reply,
            "intent": self.classification.intent.value,
            "confidence": self.classification.confidence,
            "decision": self.decision.model_dump(mode="json", exclude={"facts"}),
            "action": self.action.model_dump(mode="json"),
            "steps": [r.model_dump(mode="json") for r in self.records],
            "citations": [p.model_dump() for p in self.passages if p.id in self.citations],
            "verification": {
                "first_draft_issues": [i.model_dump() for i in self.first_draft_issues],
                "replaced_with_template": self.replaced,
            },
            "model": self.model,
            "fallback_reason": self.fallback_reason,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
        }


def answer(
    db: Session,
    user_id: int,
    message: str,
    *,
    conversation_id: int | None = None,
    history: list[dict] | None = None,
    remembered_order: str | None = None,
    llm: SupportLLM | None = None,
    knowledge_base: KnowledgeBase | None = None,
) -> RunResult:
    """Answer one message. Database changes are flushed, and the caller commits them."""
    started = time.perf_counter()
    refs = extract_references(message)
    model = llm or make_llm()
    deps = Deps(
        db=db,
        user_id=user_id,
        conversation_id=conversation_id,
        llm=model,
        tools=ToolBox(db, user_id, knowledge_base or get_knowledge_base()),
    )
    request = Request(message, refs, history or [], remembered_order)
    state = build_graph().invoke({"request": request}, context=deps)

    reply = state["draft"].reply
    others = [i for i in refs.order_ids if i != state["decision"].order_id]
    if state["decision"].order_id and others:
        reply += f"\n\nYou also mentioned {', '.join(others)}. Send me a separate message about that order."
    usage = deps.llm.usage
    return RunResult(
        reply=reply,
        classification=state["classification"],
        decision=state["decision"],
        action=state["action"],
        records=state.get("records", []),
        passages=deps.tools.evidence.passages,
        citations=state["draft"].citations,
        first_draft_issues=state["first_draft_issues"],
        replaced=state.get("replaced", False),
        model=deps.llm.model,
        fallback_reason=deps.fallback_reason,
        tokens_in=usage.tokens_in,
        tokens_out=usage.tokens_out,
        cost_usd=cost_usd(model.model, usage.tokens_in, usage.tokens_out),
        latency_ms=round((time.perf_counter() - started) * 1000),
        evidence=deps.tools.evidence,
    )
