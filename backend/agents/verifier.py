"""Hallucination check: every checkable fact in a reply must appear in the evidence.

It compares IDs, amounts, percentages, durations, dates and claims about what has
happened. It is a set of rules, not another model, so it is fast, free and repeatable.
It cannot catch an invented promise that contains none of these ("free shipping for
life"). `evaluation/` measures how often it is right and how often it misses.
"""

import json
import re

from backend.agents.schemas import ActionResult, Decision, Draft, Evidence, Issue
from backend.services.policy import POLICY_FACTS

_ID = re.compile(r"\b(?:ORD|TXN|RFD|TRK|TCK)-[A-Z0-9]+\b", re.I)
_AMOUNT = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*(?:\.\d+)?)", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b)", re.I)
_DURATION = re.compile(
    r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)(?:\s*(?:-|–|to)\s*(\d+))?[\s-]*"
    r"((?:business|working)\s+)?(minute|hour|day|week|month|year)s?\b",
    re.I,
)
_DATE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
    r"(?:,?\s+(\d{4}))?\b",
    re.I,
)
_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}  # fmt: skip
# Words that make a sentence a rule or a plan instead of a claim about what happened.
_CONDITIONAL = re.compile(r"\b(if|once|when|after|until|unless|before|as soon as)\b", re.I)
_DONE = r"(?:has been|have been|was|is now|has now been|is|has already been)"
_CLAIMS = {
    "refunded": re.compile(
        rf"\brefund\b[^.!?\n]{{0,80}}?\b{_DONE}\s+(?:approved|processed|initiated|issued|started|sent)\b"
        r"|\b(?:I|we)(?:'ve| have)(?: already)? (?:refunded|approved|processed|initiated|issued|started)\b"
        r"[^.!?\n]{0,40}?\brefund|\b(?:I|we)(?:'ve| have)(?: already)? refunded\b",
        re.I,
    ),
    "refund_completed": re.compile(
        rf"\brefund\b[^.!?\n]{{0,80}}?\b{_DONE}\s+(?:completed|credited)\b"
        r"|\bmoney\b[^.!?\n]{0,40}\bhas been (?:returned|credited|refunded)\b",
        re.I,
    ),
    "cancelled": re.compile(
        rf"\border\b[^.!?\n]{{0,60}}?\b{_DONE}\s+(?:already\s+)?cancell?ed\b"
        r"|\b(?:I|we)(?:'ve| have)(?: already)? cancell?ed\b",
        re.I,
    ),
    "confirmed": re.compile(
        rf"\border\b[^.!?\n]{{0,60}}?\b{_DONE}\s+confirmed\b|\b(?:I|we)(?:'ve| have) confirmed the order\b",
        re.I,
    ),
    "delivered": re.compile(rf"\border\b[^.!?\n]{{0,60}}?\b{_DONE}\s+delivered\b", re.I),
}
_STATUS_FOR = {
    "cancelled": {"CANCELLED"},
    "confirmed": {"CONFIRMED", "SHIPPED", "DELIVERED"},
    "delivered": {"DELIVERED", "RETURNED"},
}


def _amounts(text: str) -> dict[float, str]:
    return {float(m[1].replace(",", "")): m[0] for m in _AMOUNT.finditer(text)}


def _durations(text: str) -> dict[tuple, str]:
    found = {}
    for m in _DURATION.finditer(text):
        first = _NUMBER_WORDS.get(m[1].lower(), m[1])
        found[(first, m[2], bool(m[3]), m[4].lower())] = m[0]
    return found


def _dates(text: str) -> dict[tuple, str]:
    return {(int(m[1]), m[2].lower(), m[3]): m[0] for m in _DATE.finditer(text)}


def verify(
    draft: Draft, decision: Decision, action: ActionResult, evidence: Evidence, message: str = ""
) -> list[Issue]:
    """Return every unsupported statement. An empty list means the reply may be sent."""
    reply = draft.reply
    facts = "\n".join(
        [
            json.dumps(evidence.model_dump(), ensure_ascii=False),
            json.dumps(action.model_dump(), ensure_ascii=False),
            *POLICY_FACTS,
        ]
    )
    issues = []

    # An ID the customer typed may be repeated back to them.
    known_ids = {i.upper() for i in _ID.findall(facts + " " + message)}
    issues += [
        Issue(kind="id", text=i) for i in dict.fromkeys(_ID.findall(reply)) if i.upper() not in known_ids
    ]

    supported = _amounts(facts)
    issues += [Issue(kind="amount", text=t) for v, t in _amounts(reply).items() if v not in supported]

    percentages = {float(p) for p in _PERCENT.findall(facts)}
    issues += [
        Issue(kind="percentage", text=m[0])
        for m in _PERCENT.finditer(reply)
        if float(m[1]) not in percentages
    ]

    durations = _durations(facts)
    counted = {str(o[k]) for o in evidence.orders.values() for k in o if k.startswith("days_")}
    for key, text in _durations(reply).items():
        is_day_count = key[1:] == (None, False, "day") and key[0] in counted
        if key not in durations and not is_day_count:
            issues.append(Issue(kind="duration", text=text))

    dates = _dates(facts)
    days = {(d, m) for d, m, _ in dates}
    for (d, m, year), text in _dates(reply).items():
        if (d, m, year) not in dates and not (year is None and (d, m) in days):
            issues.append(Issue(kind="date", text=text))

    issues += _unsupported_claims(reply, decision, action, evidence)

    passages = {p.id for p in evidence.passages}
    issues += [Issue(kind="citation", text=c) for c in draft.citations if c not in passages]
    return issues


def _unsupported_claims(reply, decision, action, evidence) -> list[Issue]:
    """Claims such as "your refund has been processed" when nothing of the sort happened."""
    orders = [evidence.orders[decision.order_id]] if decision.order_id in evidence.orders else []
    orders = orders or evidence.order_list
    statuses = {o["status"] for o in orders}
    if action.order_status:
        statuses = {action.order_status}
    refunds = [r for rows in evidence.refunds.values() for r in rows]
    help_text = " ".join(p.text for p in evidence.passages)
    issues = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", reply):
        for claim, pattern in _CLAIMS.items():
            match = pattern.search(sentence)
            if not match or _CONDITIONAL.search(sentence[: match.end()]) or sentence in help_text:
                continue
            if claim == "refunded":
                supported = bool(refunds)
            elif claim == "refund_completed":
                supported = any(r["status"] == "COMPLETED" for r in refunds)
            else:
                supported = bool(statuses & _STATUS_FOR[claim])
            if not supported:
                issues.append(Issue(kind="status", text=match[0]))
    return issues
