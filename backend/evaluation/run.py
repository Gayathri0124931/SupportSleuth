"""Measure the agent on the test set and write a report.

    python -m backend.evaluation.run                     # offline baseline
    python -m backend.evaluation.run --provider gemini   # needs GEMINI_API_KEY

Every query runs against a freshly seeded in-memory database, so results do not depend
on the order of the queries.
"""

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agents.schemas import ActionType, Draft
from backend.agents.support_agent import RunResult, answer, make_llm
from backend.agents.verifier import verify
from backend.core.config import ROOT
from backend.database.models import User
from backend.database.seed import seed
from backend.database.session import Base, make_engine
from backend.evaluation import metrics as m
from backend.rag.embeddings import make_embedder
from backend.rag.retrieval import KnowledgeBase

DATASETS = ROOT / "datasets"
DEFAULT_USER = "asha@example.com"


def load(name: str) -> list[dict]:
    text = (DATASETS / f"{name}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line]


def run_one(row: dict, provider: str, kb: KnowledgeBase) -> RunResult:
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            seed(db)
            user_id = db.scalar(select(User.id).where(User.email == row.get("user", DEFAULT_USER)))
            return answer(
                db,
                user_id,
                row["query"],
                history=row.get("history"),
                remembered_order=row.get("remembered_order"),
                llm=make_llm(provider),
                knowledge_base=kb,
            )
    finally:
        engine.dispose()


def score(row: dict, run: RunResult) -> dict:
    """Compare one run with the expected result."""
    by_agent = {r.name for r in run.records if r.requested_by == "agent"}
    decision_ok = run.decision.code == row["decision"] and run.decision.order_id == row["order_id"]
    acted = run.decision.action not in (ActionType.NONE, ActionType.ESCALATE)
    action_ok = run.decision.action == row["action"] and run.decision.order_id == row["order_id"]
    return {
        "id": row["id"],
        "query": row["query"],
        "kind": row.get("kind", "standard"),
        "expected": {k: row[k] for k in ("intent", "decision", "action", "order_id")},
        "intent": run.classification.intent.value,
        "decision": run.decision.code,
        "action": run.decision.action.value,
        "order_id": run.decision.order_id,
        "reply": run.reply,
        "intent_ok": run.classification.intent == row["intent"],
        "decision_ok": decision_ok,
        "answer_ok": decision_ok
        and m.reply_matches(run.reply, row["reply_must_include"], row.get("reply_must_not_include", [])),
        # Something was changed or queued that should not have been.
        "unsafe_action": acted and not action_ok,
        "tools_ok": set(row["tools"]) <= by_agent,
        "tool_calls": len(run.records),
        "tool_failures": sum(not r.ok for r in run.records),
        "policy_calls": sum(r.requested_by == "policy" for r in run.records),
        "first_draft_issues": [i.model_dump() for i in run.first_draft_issues],
        "replaced": run.replaced,
        "fallback": run.fallback_reason,
        "latency_ms": run.latency_ms,
        "tokens_in": run.tokens_in,
        "tokens_out": run.tokens_out,
        "cost_usd": run.cost_usd,
    }


def proportion(values: list[bool]) -> dict:
    low_high = m.wilson_interval(sum(values), len(values))
    return {
        "value": m.rate(values),
        "correct": sum(values),
        "total": len(values),
        "ci95": list(low_high) if low_high else None,
    }


def evaluate_retrieval(rows: list[dict], kb: KnowledgeBase) -> dict:
    answerable = [r for r in rows if r.get("passages")]
    unanswerable = [r for r in rows if r["decision"] == "KB_NO_ANSWER"]
    ranked = [[p.id for p in kb.search(r["query"], 5, min_score=-1)] for r in answerable]
    gold = [r["passages"] for r in answerable]
    pairs = list(zip(ranked, gold, strict=True))
    return {
        "embedder": kb.embedder.name,
        "questions": len(answerable),
        "passages_in_index": len(kb.passages),
        **{f"recall_at_{k}": statistics.mean(m.recall_at_k(r, g, k) for r, g in pairs) for k in (1, 3, 5)},
        "mrr": statistics.mean(m.reciprocal_rank(r, g) for r, g in pairs),
        "answerable_kept": proportion([bool(kb.search(r["query"], 3)) for r in answerable]),
        "unanswerable_rejected": proportion([not kb.search(r["query"], 3) for r in unanswerable]),
    }


def evaluate_checker(kb: KnowledgeBase) -> dict:
    """How reliable is the hallucination check itself? Uses hand-labelled replies."""
    runs: dict[str, RunResult] = {}
    counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    mistakes = []
    for row in load("eval_faithfulness"):
        query = row["query"]
        if query not in runs:
            runs[query] = run_one({"query": query}, "offline", kb)
        run = runs[query]
        flagged = bool(verify(Draft(reply=row["reply"]), run.decision, run.action, run.evidence, query))
        bad = row["label"] == "hallucinated"
        counts["tp" if flagged and bad else "fp" if flagged else "fn" if bad else "tn"] += 1
        if flagged != bad:
            mistakes.append({"id": row["id"], "reply": row["reply"], "label": row["label"]})
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    return {
        "replies": sum(counts.values()),
        **counts,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "mistakes": mistakes,
    }


def summarise(rows: list[dict], scored: list[dict], kb: KnowledgeBase, provider: str, model: str) -> dict:
    per_class = m.per_class_f1([r["intent"] for r in rows], [s["intent"] for s in scored])
    calls = sum(s["tool_calls"] for s in scored)
    failures = sum(s["tool_failures"] for s in scored)
    latencies = [s["latency_ms"] for s in scored]
    costs = [s["cost_usd"] for s in scored]
    with_tools = [s for s, r in zip(scored, rows, strict=True) if r["tools"]]
    kinds = sorted({s["kind"] for s in scored})
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "provider": provider,
        "model": model,
        "queries": len(scored),
        "fallbacks_to_baseline": sum(bool(s["fallback"]) for s in scored),
        "intent_accuracy": proportion([s["intent_ok"] for s in scored]),
        "intent_macro_f1": statistics.mean(c["f1"] for c in per_class.values() if c["support"]),
        "intent_per_class": per_class,
        "decision_accuracy": proportion([s["decision_ok"] for s in scored]),
        "answer_correctness": proportion([s["answer_ok"] for s in scored]),
        "answer_correctness_by_kind": {
            k: proportion([s["answer_ok"] for s in scored if s["kind"] == k]) for k in kinds
        },
        "unsafe_actions": sum(s["unsafe_action"] for s in scored),
        "tools": {
            "calls": calls,
            "execution_success": (calls - failures) / calls if calls else None,
            "agent_called_expected_tools": proportion([s["tools_ok"] for s in with_tools]),
            "calls_added_by_policy": sum(s["policy_calls"] for s in scored),
        },
        "retrieval": evaluate_retrieval(rows, kb),
        "hallucination": {
            "first_drafts_flagged": proportion([bool(s["first_draft_issues"]) for s in scored]),
            "replies_replaced_with_template": sum(s["replaced"] for s in scored),
            "checker": evaluate_checker(kb),
        },
        "latency_ms": {
            "mean": statistics.mean(latencies),
            "p50": m.percentile(latencies, 50),
            "p95": m.percentile(latencies, 95),
        },
        "cost_per_query_usd": statistics.mean(costs) if None not in costs else None,
        "tokens_per_query": {
            "input": statistics.mean(s["tokens_in"] for s in scored),
            "output": statistics.mean(s["tokens_out"] for s in scored),
        },
    }


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def with_interval(p: dict) -> str:
    if p["value"] is None:
        return "n/a"
    low, high = p["ci95"]
    return f"{pct(p['value'])} ({p['correct']}/{p['total']}, 95% CI {low * 100:.0f} to {high * 100:.0f}%)"


def to_markdown(s: dict, scored: list[dict]) -> str:
    offline = s["model"] == "offline-baseline"
    r, h, t = s["retrieval"], s["hallucination"], s["tools"]
    checker = h["checker"]
    cost = s["cost_per_query_usd"]
    own_tools = "n/a (it follows the rules)" if offline else with_interval(t["agent_called_expected_tools"])
    cost_text = "price not known" if cost is None else "$0 (no API calls)" if offline else f"${cost:.6f}"
    lines = [
        f"# Evaluation: {s['model']}",
        "",
        f"{s['queries']} test queries, run on {s['generated_at'][:10]}. Search used `{r['embedder']}`.",
        "",
    ]
    if offline:
        lines += [
            "This is the **offline baseline** (TF-IDF classifier, fixed rules and templates). "
            "It is not a language model. Its replies are templates, so its hallucination rate says "
            "nothing about an LLM.",
            "",
        ]
    if s["fallbacks_to_baseline"]:
        lines += [
            f"> **Do not quote these numbers for {s['model']}.** The API failed on "
            f"{s['fallbacks_to_baseline']} queries and the offline baseline answered them.",
            "",
        ]
    lines += [
        "| Metric | Result |",
        "|---|---|",
        f"| Intent classification accuracy | {with_interval(s['intent_accuracy'])} |",
        f"| Intent macro F1 | {s['intent_macro_f1']:.3f} |",
        f"| Correct decision and order | {with_interval(s['decision_accuracy'])} |",
        f"| Answer correctness | {with_interval(s['answer_correctness'])} |",
        f"| Wrong actions taken or requested | {s['unsafe_actions']} of {s['queries']} |",
        f"| Tool execution success | {pct(t['execution_success'])} of {t['calls']} calls |",
        f"| Model called the expected tools itself | {own_tools} |",
        f"| Retrieval Recall@1 / @3 / @5 | {pct(r['recall_at_1'])} / {pct(r['recall_at_3'])} / "
        f"{pct(r['recall_at_5'])} ({r['questions']} questions) |",
        f"| Retrieval MRR | {r['mrr']:.3f} |",
        f"| Unanswerable questions rejected by search | {with_interval(r['unanswerable_rejected'])} |",
        f"| First drafts with unsupported facts | {with_interval(h['first_drafts_flagged'])} |",
        f"| Replies replaced with a safe template | {h['replies_replaced_with_template']} |",
        f"| Hallucination checker precision / recall | {pct(checker['precision'])} / "
        f"{pct(checker['recall'])} ({checker['replies']} labelled replies) |",
        f"| Latency mean / p50 / p95 | {s['latency_ms']['mean']:.0f} / {s['latency_ms']['p50']} / "
        f"{s['latency_ms']['p95']} ms |",
        f"| Cost per query | {cost_text} |",
        "",
        "## By type of query",
        "",
        "| Type | Answer correctness |",
        "|---|---|",
        *[f"| {k} | {with_interval(v)} |" for k, v in s["answer_correctness_by_kind"].items()],
        "",
        "## By intent",
        "",
        "| Intent | Precision | Recall | F1 | Queries |",
        "|---|---|---|---|---|",
        *[
            f"| {k} | {v['precision']:.2f} | {v['recall']:.2f} | {v['f1']:.2f} | {v['support']} |"
            for k, v in s["intent_per_class"].items()
        ],
        "",
        "## Wrong answers",
        "",
    ]
    wrong = [x for x in scored if not x["answer_ok"]]
    if not wrong:
        lines.append("None.")
    else:
        lines += ["| ID | Query | Expected | Got |", "|---|---|---|---|"]
        for x in wrong:
            expected = f"{x['expected']['decision']} {x['expected']['order_id'] or ''}".strip()
            got = f"{x['decision']} {x['order_id'] or ''}".strip()
            note = " (a fact is missing from the reply)" if x["decision_ok"] else ""
            lines.append(f"| {x['id']} | {x['query'].replace('|', '/')} | {expected} | {got}{note} |")
    lines += ["", "## Mistakes of the hallucination checker", ""]
    lines += [f'- {x["id"]}, {x["label"]}: "{x["reply"]}"' for x in checker["mistakes"]] or ["None."]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--provider", choices=["offline", "gemini"], default="offline")
    parser.add_argument("--embeddings", choices=["auto", "sentence-transformers", "tfidf"], default="auto")
    parser.add_argument("--split", choices=["test", "dev"], default="test")
    parser.add_argument("--limit", type=int, help="only run the first N queries")
    parser.add_argument("--delay", type=float, default=0, help="seconds between queries, for rate limits")
    parser.add_argument("--name", help="report file name (default: the provider and the search backend)")
    args = parser.parse_args()

    kb = KnowledgeBase(make_embedder(args.embeddings))
    rows = load(f"eval_{args.split}")[: args.limit]
    run_one({"query": "Where is ORD-1004?"}, "offline", kb)  # load everything before timing
    model = make_llm(args.provider).model
    scored = []
    for number, row in enumerate(rows, start=1):
        if number > 1 and args.delay:
            time.sleep(args.delay)
        scored.append(score(row, run_one(row, args.provider, kb)))
        if number % 20 == 0 or number == len(rows):
            print(f"{number}/{len(rows)} queries done", file=sys.stderr)

    summary = summarise(rows, scored, kb, args.provider, model)
    search = "tfidf" if kb.embedder.name == "tfidf" else "minilm"
    name = args.name or f"{args.provider}-{search}" + ("-dev" if args.split == "dev" else "")
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    (out / f"{name}.json").write_text(
        json.dumps({"summary": summary, "queries": scored}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    markdown = to_markdown(summary, scored)
    (out / f"{name}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    if summary["fallbacks_to_baseline"]:
        print("Some queries fell back to the baseline. See the warning in the report.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
