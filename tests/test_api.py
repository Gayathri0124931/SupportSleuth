"""The HTTP API: sign-in, permissions, chat and approvals."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from backend.core.config import get_settings


def say(client, headers, message, conversation_id=None):
    body = {"message": message, "conversation_id": conversation_id}
    response = client.post("/chat", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_register_then_sign_in(client):
    account = {"email": "New@Example.com", "name": "New", "password": "long enough"}
    assert client.post("/auth/register", json=account).status_code == 201
    assert client.post("/auth/register", json=account).status_code == 409
    form = {"username": "new@example.com", "password": "long enough"}
    token = client.post("/auth/login", data=form).json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert (me["email"], me["role"]) == ("new@example.com", "customer")


def test_nobody_can_register_as_support_staff(client):
    account = {"email": "x@example.com", "name": "X", "password": "long enough", "role": "agent"}
    assert client.post("/auth/register", json=account).json()["user"]["role"] == "customer"


@pytest.mark.parametrize("email", ["asha@example.com", "nobody@example.com"])
def test_wrong_password_and_unknown_email_look_the_same(client, email):
    response = client.post("/auth/login", data={"username": email, "password": "wrong"})
    assert (response.status_code, response.json()["detail"]) == (401, "Wrong email or password")


def test_login_attempts_are_limited(client):
    form = {"username": "asha@example.com", "password": "wrong"}
    codes = [client.post("/auth/login", data=form).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


@pytest.mark.parametrize(
    "token",
    [
        "nonsense",
        jwt.encode({"sub": "1", "exp": datetime.now(UTC) + timedelta(hours=1)}, "x" * 40, "HS256"),
        jwt.encode({"sub": "1", "exp": datetime.now(UTC) + timedelta(hours=1)}, None, "none"),
        jwt.encode(
            {"sub": "1", "exp": datetime.now(UTC) - timedelta(hours=1)},
            get_settings().jwt_secret.get_secret_value(),
            "HS256",
        ),
    ],
    ids=["garbage", "wrong key", "unsigned", "expired"],
)
def test_bad_tokens_are_refused(client, token):
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_customers_cannot_use_support_pages(client, sign_in):
    headers = sign_in("asha")
    for path in ("/support/approvals", "/support/tickets", "/support/stats", "/support/evaluations"):
        assert client.get(path, headers=headers).status_code == 403
    assert client.post("/support/approvals/1", json={"approve": True}, headers=headers).status_code == 403


def test_conversations_are_private(client, sign_in):
    conversation_id = say(client, sign_in("asha"), "Where is ORD-1004?")["conversation_id"]
    rohan = sign_in("rohan")
    assert client.get(f"/conversations/{conversation_id}/messages", headers=rohan).status_code == 404
    body = {"message": "hi", "conversation_id": conversation_id}
    assert client.post("/chat", json=body, headers=rohan).status_code == 404
    assert client.get("/conversations", headers=rohan).json() == []


def test_conversation_remembers_the_order(client, sign_in):
    headers = sign_in("asha")
    first = say(client, headers, "has ORD-1007 shipped?")
    second = say(client, headers, "In that case, please cancel it", first["conversation_id"])
    assert second["result"]["decision"]["order_id"] == "ORD-1007"
    assert second["result"]["action"]["status"] == "awaiting_approval"
    messages = client.get(f"/conversations/{first['conversation_id']}/messages", headers=headers).json()
    assert [m["role"] for m in messages] == ["user", "assistant"] * 2
    assert messages[1]["result"]["decision"]["code"] == "STATUS_CONFIRMED"


def test_refund_from_request_to_approval(client, sign_in):
    asha, agent = sign_in("asha"), sign_in("agent")
    chat = say(client, asha, "I was charged twice for ORD-1003")
    [request] = client.get("/support/approvals", headers=agent).json()
    assert (request["customer"], request["amount"]) == ("Asha Verma", "₹3,999.00")
    assert request["evidence"], "the reviewer needs to see what the agent found"

    path = f"/support/approvals/{request['id']}"
    decided = client.post(path, json={"approve": True}, headers=agent)
    assert decided.json()["status"] == "APPROVED"
    assert client.post(path, json={"approve": True}, headers=agent).status_code == 409

    messages = client.get(f"/conversations/{chat['conversation_id']}/messages", headers=asha).json()
    assert "has been approved" in messages[-1]["content"]
    later = say(client, asha, "Is my refund for ORD-1003 on its way?", chat["conversation_id"])
    assert later["result"]["decision"]["code"] == "REFUND_IN_PROGRESS"


def test_person_can_answer_a_ticket(client, sign_in):
    asha, agent = sign_in("asha"), sign_in("agent")
    first = say(client, asha, "Where is ORD-1004?")
    chat = say(client, asha, "I want to talk to a human", first["conversation_id"])
    [ticket] = client.get("/support/tickets", headers=agent).json()
    assert ticket["question"] == "I want to talk to a human"
    path = f"/support/tickets/{ticket['id']}/reply"
    assert client.post(path, json={"message": "How can I help?"}, headers=agent).status_code == 204
    assert client.post(path, json={"message": "Again"}, headers=agent).status_code == 404
    messages = client.get(f"/conversations/{chat['conversation_id']}/messages", headers=asha).json()
    assert messages[-1]["content"] == "Meera (Support): How can I help?"


@pytest.mark.parametrize("message", ["", "   ", "x" * 2001])
def test_bad_messages_are_refused(client, sign_in, message):
    assert client.post("/chat", json={"message": message}, headers=sign_in("asha")).status_code == 422


def test_chat_is_rate_limited(client, sign_in, monkeypatch):
    monkeypatch.setattr(get_settings(), "chat_requests_per_minute", 2)
    headers = sign_in("asha")
    codes = [client.post("/chat", json={"message": "hi"}, headers=headers).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_statistics_count_messages(client, sign_in):
    say(client, sign_in("asha"), "Where is ORD-1004?")
    stats = client.get("/support/stats", headers=sign_in("agent")).json()
    assert (stats["messages"], stats["intents"]) == (1, [{"intent": "order_status", "count": 1}])
