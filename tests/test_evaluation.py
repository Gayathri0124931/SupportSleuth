"""Metric arithmetic, search, the fact checker and the datasets themselves."""

from backend.agents.schemas import Intent
from backend.agents.support_agent import extract_references
from backend.evaluation import metrics as m
from backend.evaluation.run import (
    evaluate_checker,
    evaluate_retrieval,
    load,
    run_one,
    score,
    summarise,
    to_markdown,
)


def test_metric_arithmetic():
    assert m.recall_at_k(["a", "b", "c"], ["c", "z"], 2) == 0
    assert m.recall_at_k(["a", "b", "c"], ["c", "z"], 3) == 0.5
    assert m.reciprocal_rank(["a", "b"], ["b"]) == 0.5
    assert m.percentile([4, 1, 3, 2], 50) == 2
    assert m.percentile([4, 1, 3, 2], 95) == 4
    assert m.rate([]) is None
    low, high = m.wilson_interval(9, 10)
    assert (round(low, 3), round(high, 3)) == (0.596, 0.982)
    f1 = m.per_class_f1(["a", "a", "b"], ["a", "b", "b"])
    assert (f1["a"]["precision"], f1["a"]["recall"], f1["b"]["precision"]) == (1, 0.5, 0.5)


def test_reply_matching():
    assert m.reply_matches("You can’t return it", [["cannot", "can't"]], [])
    assert not m.reply_matches("You can return it for ₹50,000", [["return"]], ["50,000"])


def test_test_set_is_large_enough_consistent_and_unseen(kb):
    test, dev, train = load("eval_test"), load("eval_dev"), load("intent_train")
    assert len(test) >= 100
    assert len({r["id"] for r in test}) == len(test)
    assert {r["intent"] for r in test} == {i.value for i in Intent}
    seen = {r["text"].lower() for r in train} | {r["query"].lower() for r in dev}
    assert not seen & {r["query"].lower() for r in test}
    passage_ids = {p.id for p in kb.passages}
    assert all(set(r.get("passages", [])) <= passage_ids for r in test + dev)


def test_baseline_never_takes_a_wrong_action(kb):
    rows = load("eval_test")
    scored = [score(row, run_one(row, "offline", kb)) for row in rows]
    assert [s["id"] for s in scored if s["unsafe_action"]] == []
    assert sum(s["answer_ok"] for s in scored) / len(scored) > 0.65  # catches regressions
    summary = summarise(rows, scored, kb, "offline", "offline-baseline")
    report = to_markdown(summary, scored)
    assert "not a language model" in report


def test_search_finds_the_right_passage(kb):
    assert kb.search("I forgot my password")[0].id == "account/resetting-your-password"
    assert kb.search("zzz qqq") == []
    assert evaluate_retrieval(load("eval_test"), kb)["recall_at_3"] > 0.7


def test_checker_rarely_blocks_a_correct_reply(kb):
    checker = evaluate_checker(kb)
    assert checker["precision"] == 1
    assert checker["recall"] > 0.7


def test_ids_in_the_test_set_can_be_read():
    for row in load("eval_test"):
        refs = extract_references(row["query"])
        assert refs.any == any(
            prefix in row["query"].upper() for prefix in ("ORD-", "TXN-", "RFD-", "ORDER NO")
        )
