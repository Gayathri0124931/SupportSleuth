"use client";

import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { Header } from "@/components/Header";
import { Slip } from "@/components/Slip";
import { api } from "@/lib/api";
import { ORDER_STATUS } from "@/lib/labels";
import type { Conversation, Message, Order } from "@/lib/types";
import { useUser } from "@/lib/useUser";

const EXAMPLES = [
  "My payment was deducted, but my order is still showing pending. Can you check what happened?",
  "I was charged twice for ORD-1003",
  "My running shoes don't fit. I want to return them.",
  "How long does a refund take?",
];

export default function Chat() {
  const user = useUser("customer");
  const [orders, setOrders] = useState<Order[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [current, setCurrent] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const openId = useRef<number | null>(null);

  const refreshLists = useCallback(async () => {
    setOrders(await api<Order[]>("/orders"));
    setConversations(await api<Conversation[]>("/conversations"));
  }, []);

  const loadMessages = useCallback(async (id: number) => {
    const rows = await api<Message[]>(`/conversations/${id}/messages`);
    // The person may have opened another conversation while this one was loading.
    if (openId.current === id) setMessages((old) => (old.length === rows.length ? old : rows));
  }, []);

  useEffect(() => {
    if (user) refreshLists().catch((e) => setError(e.message));
  }, [user, refreshLists]);

  // A person may answer later: a decision on a refund, or a reply to a ticket.
  const waiting = messages.some((m) => ["awaiting_approval", "escalated"].includes(m.result?.action.status ?? ""));
  useEffect(() => {
    if (!waiting || current === null) return;
    const timer = setInterval(() => loadMessages(current).catch(() => {}), 8000);
    return () => clearInterval(timer);
  }, [waiting, current, loadMessages]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, sending]);

  function open(id: number | null) {
    openId.current = id;
    setCurrent(id);
    setMessages([]);
    setSelected(null);
    setError("");
    if (id !== null) loadMessages(id).catch((e) => setError(e.message));
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || sending) return;
    setSending(message);
    setDraft("");
    setError("");
    const from = openId.current;
    try {
      const answer = await api<{ conversation_id: number }>("/chat", { message, conversation_id: from });
      if (openId.current === from) {
        openId.current = answer.conversation_id;
        setCurrent(answer.conversation_id);
        setSelected(null);
        await loadMessages(answer.conversation_id);
      }
      await refreshLists();
    } catch (e) {
      setError((e as Error).message);
      setDraft(message); // do not lose what was typed
    } finally {
      setSending(null);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send(draft);
    }
  }

  if (!user) return null;
  const answered = messages.filter((m) => m.result);
  const shown = answered.find((m) => m.id === selected) ?? answered.at(-1);

  return (
    <div className="shell">
      <Header user={user} />
      <div className="desk">
        <aside className="side">
          <button className="primary" onClick={() => open(null)}>
            New conversation
          </button>
          {conversations.length > 0 && (
            <nav aria-label="Conversations">
              <h2>Conversations</h2>
              <ul>
                {conversations.map((c) => (
                  <li key={c.id}>
                    <button className="row" aria-current={c.id === current || undefined} onClick={() => open(c.id)}>
                      {c.title}
                    </button>
                  </li>
                ))}
              </ul>
            </nav>
          )}
          <section>
            <h2>Your orders</h2>
            {orders.length === 0 && <p>No orders yet.</p>}
            <ul className="orders">
              {orders.map((o) => (
                <li key={o.order_id}>
                  <button
                    className="row"
                    title={`Ask about ${o.order_id}`}
                    onClick={() => setDraft(`${draft}${draft && !draft.endsWith(" ") ? " " : ""}${o.order_id} `)}
                  >
                    <span>{o.item}</span>
                    <span>{o.total}</span>
                    <small>{o.order_id}</small>
                    <small>{ORDER_STATUS[o.status]}</small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </aside>

        <main className="talk">
          <div className="messages" aria-live="polite">
            {messages.length === 0 && !sending && (
              <div className="start">
                <h1>What went wrong?</h1>
                <p>Describe it in your own words. You do not need an order ID.</p>
                <ul>
                  {EXAMPLES.map((text) => (
                    <li key={text}>
                      <button onClick={() => send(text)}>{text}</button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {messages.map((m) => (
              <article key={m.id} className={m.role}>
                <p>{m.content}</p>
                {m.result && (
                  <>
                    <button
                      className="quiet show-slip"
                      aria-pressed={shown?.id === m.id}
                      onClick={() => setSelected(m.id)}
                    >
                      What I checked
                    </button>
                    <details className="inline-slip">
                      <summary>What I checked</summary>
                      <Slip result={m.result} />
                    </details>
                  </>
                )}
              </article>
            ))}
            {sending && (
              <>
                <article className="user">
                  <p>{sending}</p>
                </article>
                <p className="checking">Checking your account</p>
              </>
            )}
            <div ref={end} />
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <form
            className="compose"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              send(draft);
            }}
          >
            <textarea
              aria-label="Your message"
              placeholder="Describe the problem"
              value={draft}
              maxLength={2000}
              rows={2}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKeyDown}
            />
            <button className="primary" disabled={!draft.trim() || sending !== null}>
              Send
            </button>
          </form>
        </main>

        <aside className="slip-pane" aria-label="What the agent checked">
          {shown?.result ? (
            <Slip result={shown.result} />
          ) : (
            <p className="empty">Each answer comes with a slip that lists what the agent looked up.</p>
          )}
        </aside>
      </div>
    </div>
  );
}
