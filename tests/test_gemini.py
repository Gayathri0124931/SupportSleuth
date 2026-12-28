"""The Gemini provider against a local stand-in for the API.

The real SDK sends real HTTP requests, so this checks what we send and how we read the
answers. It cannot show how good Gemini's answers are: `backend.evaluation.run` does that.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import SecretStr

from backend.agents.llm import gemini
from backend.agents.support_agent import answer
from backend.core.config import get_settings


def text(value):
    return {"role": "model", "parts": [{"text": value if isinstance(value, str) else json.dumps(value)}]}


def call(name, args, call_id):
    return {"functionCall": {"name": name, "args": args, "id": call_id}}


@pytest.fixture
def api(monkeypatch):
    """Give it a list of answers. It returns them in order and records the requests."""
    answers, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            content = answers.pop(0) if answers else 400
            if isinstance(content, int):
                status, body = content, {"error": {"code": content, "message": "no", "status": "ERROR"}}
            else:
                usage = {"promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 5}
                status, body = 200, {"candidates": [{"content": content}], "usageMetadata": usage}
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("test-key"))
    monkeypatch.setattr(settings, "gemini_base_url", f"http://127.0.0.1:{server.server_port}")
    gemini._client.cache_clear()
    yield answers, requests
    server.shutdown()
    gemini._client.cache_clear()


INTENT = {"intent": "duplicate_charge", "confidence": 0.97, "item_damaged": False}
REPLY = {"reply": "I have requested a refund of ₹3,999 for the extra payment TXN-5004.", "citations": []}


def ask(db, asha, kb, message="I was charged twice for ORD-1003", **kwargs):
    return answer(db, asha.id, message, llm=gemini.GeminiLLM(), knowledge_base=kb, **kwargs)


def test_full_run_with_parallel_tool_calls(api, db, asha, kb):
    answers, requests = api
    tool_turn = {
        "role": "model",
        "parts": [
            {**call("get_order", {"order_id": "ORD-1003"}, "a"), "thoughtSignature": "c2ln"},
            call("get_payments", {"order_id": "ORD-1003"}, "b"),
            call("get_refunds", {"order_id": "ORD-1003"}, "c"),
        ],
    }
    answers += [text(INTENT), tool_turn, text("DONE"), text(REPLY)]
    run = ask(db, asha, kb)

    assert run.fallback_reason is None
    assert run.reply == REPLY["reply"]
    assert run.decision.code == "DUPLICATE_PAYMENT"
    assert [r.requested_by for r in run.records] == ["agent"] * 3
    assert (run.tokens_in, run.tokens_out) == (400, 100)  # thinking tokens are included
    assert run.cost_usd == pytest.approx((400 * 0.30 + 100 * 2.50) / 1e6)

    classify, _, after_tools, _ = requests
    assert classify["generationConfig"]["responseMimeType"] == "application/json"
    _user, model, results = after_tools["contents"]
    assert model["parts"][0]["thoughtSignature"] == "c2ln"  # Gemini needs this back
    responses = [p["functionResponse"] for p in results["parts"]]
    assert [(r["id"], r["name"]) for r in responses] == [
        ("a", "get_order"),
        ("b", "get_payments"),
        ("c", "get_refunds"),
    ]
    assert "TXN-5004" in json.dumps(responses[1])


def test_customer_ids_are_never_offered_to_the_model(api, db, asha, kb):
    answers, requests = api
    answers += [text(INTENT), text("DONE"), text(REPLY)]
    ask(db, asha, kb)
    assert "user_id" not in json.dumps(requests)


def test_invalid_json_is_retried_once(api, db, asha, kb):
    answers, requests = api
    answers += [text({"intent": "nonsense", "confidence": 3}), text(INTENT), text("DONE"), text(REPLY)]
    run = ask(db, asha, kb)
    assert run.fallback_reason is None
    assert "was not valid" in requests[1]["contents"][0]["parts"][0]["text"]


def test_invented_facts_are_sent_back_for_a_rewrite(api, db, asha, kb):
    answers, requests = api
    invented = {"reply": "Your refund of ₹9,999 has been processed.", "citations": []}
    answers += [text(INTENT), text("DONE"), text(invented), text(REPLY)]
    run = ask(db, asha, kb)
    assert run.reply == REPLY["reply"]
    assert {i.kind for i in run.first_draft_issues} == {"amount", "status"}
    assert "₹9,999" in requests[-1]["contents"][0]["parts"][0]["text"]


def test_api_error_uses_the_baseline_and_hides_details(api, db, asha, kb):
    answers, _ = api
    answers.append(403)
    run = ask(db, asha, kb)
    assert run.fallback_reason == "ClientError 403"
    assert run.decision.code == "DUPLICATE_PAYMENT"


def test_failure_after_the_tools_keeps_the_evidence(api, db, asha, kb):
    answers, _ = api
    turn = {"role": "model", "parts": [call("get_payments", {"order_id": "ORD-1003"}, "a")]}
    answers += [text(INTENT), turn, 400]
    run = ask(db, asha, kb)
    assert run.fallback_reason == "ClientError 400"
    assert [r.name for r in run.records].count("get_payments") == 1
    assert run.action.status == "awaiting_approval"


def test_history_reaches_the_model(api, db, asha, kb):
    answers, requests = api
    answers += [text(INTENT), text("DONE"), text(REPLY)]
    ask(db, asha, kb, history=[{"role": "user", "content": "I bought a keyboard"}])
    assert "I bought a keyboard" in requests[0]["contents"][0]["parts"][0]["text"]
