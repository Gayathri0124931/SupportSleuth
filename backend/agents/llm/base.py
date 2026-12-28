"""What the agent needs from a language model."""

from dataclasses import dataclass, field
from typing import Protocol

from backend.agents.schemas import (
    ActionResult,
    Classification,
    Decision,
    Draft,
    Evidence,
    Issue,
    References,
    ToolCall,
    ToolRecord,
    Usage,
)


class LLMError(Exception):
    """The model could not be reached or did not return a usable answer."""


@dataclass
class Request:
    """One customer message with what is already known about the conversation."""

    message: str
    refs: References
    history: list[dict] = field(default_factory=list)  # [{"role": ..., "content": ...}]
    remembered_order: str | None = None


@dataclass
class ReplyContext:
    request: Request
    classification: Classification
    evidence: Evidence
    decision: Decision
    action: ActionResult
    problems: list[Issue] = field(default_factory=list)  # found in the previous draft


class SupportLLM(Protocol):
    model: str
    usage: Usage

    def classify(self, request: Request) -> Classification: ...

    def next_calls(
        self,
        request: Request,
        classification: Classification,
        evidence: Evidence,
        results: list[ToolRecord],
    ) -> list[ToolCall]:
        """Tools to call next. `results` answers the previous call. Empty means done."""
        ...

    def write_reply(self, context: ReplyContext) -> Draft: ...
