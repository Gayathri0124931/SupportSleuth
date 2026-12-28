"""A baseline that needs no API key and is not a language model.

It classifies intent with TF-IDF and logistic regression, makes the tool calls the
policy requires, and fills in reply templates. It keeps tests repeatable, gives Gemini
something to be compared with, and takes over if Gemini is unavailable.
"""

import json
import re
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline, make_union

from backend.agents import replies
from backend.agents.llm.base import ReplyContext, Request
from backend.agents.schemas import (
    Classification,
    Draft,
    Evidence,
    Intent,
    ToolCall,
    ToolRecord,
    Usage,
)
from backend.core.config import ROOT
from backend.services import policy

TRAINING_FILE = ROOT / "datasets" / "intent_train.jsonl"
_ID = re.compile(r"\b(?:ORD|TXN|RFD|TRK)[\s\-_#]*\d+\b", re.I)
_DAMAGED = re.compile(
    r"\b(damaged?|broken|broke|defective|faulty|torn|cracked|not working|doesn'?t work|stopped working"
    r"|wrong (?:item|product|one|size|colou?r)|kharab|toota|tuta)\b",
    re.I,
)


def _normalise(text: str) -> str:
    return _ID.sub(" someid ", text.lower())


@lru_cache
def _intent_model():
    rows = [json.loads(line) for line in TRAINING_FILE.read_text(encoding="utf-8").splitlines() if line]
    model = make_pipeline(
        make_union(
            TfidfVectorizer(preprocessor=_normalise, ngram_range=(1, 2), sublinear_tf=True),
            TfidfVectorizer(
                preprocessor=_normalise, analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True
            ),
        ),
        LogisticRegression(alpha=0.1, max_iter=2000, class_weight="balanced"),
    )
    return model.fit([r["text"] for r in rows], [r["intent"] for r in rows])


class OfflineLLM:
    model = "offline-baseline"

    def __init__(self):
        self.usage = Usage()

    def classify(self, request: Request) -> Classification:
        model = _intent_model()
        probabilities = model.predict_proba([request.message])[0]
        best = probabilities.argmax()
        return Classification(
            intent=Intent(model.classes_[best]),
            confidence=round(float(probabilities[best]), 3),
            item_damaged=bool(_DAMAGED.search(request.message)),
        )

    def next_calls(
        self,
        request: Request,
        classification: Classification,
        evidence: Evidence,
        results: list[ToolRecord],
    ) -> list[ToolCall]:
        return policy.required_calls(
            classification.intent, evidence, request.refs, request.message, request.remembered_order
        )

    def write_reply(self, context: ReplyContext) -> Draft:
        return replies.from_template(context.decision, context.action, context.evidence)
