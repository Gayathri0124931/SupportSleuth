"use client";

import { useCallback, useEffect, useState } from "react";
import { Header } from "@/components/Header";
import { Evidence } from "@/components/Slip";
import { api } from "@/lib/api";
import { ACTION, REASON } from "@/lib/labels";
import type { Approval, Stats, Ticket } from "@/lib/types";
import { useUser } from "@/lib/useUser";

export default function Support() {
  const user = useUser("agent");
  const [approvals, setApprovals] = useState<Approval[] | null>(null);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    const [a, t, s] = await Promise.all([
      api<Approval[]>("/support/approvals"),
      api<Ticket[]>("/support/tickets"),
      api<Stats>("/support/stats"),
    ]);
    setApprovals(a);
    setTickets(t);
    setStats(s);
  }, []);

  useEffect(() => {
    if (!user) return;
    refresh().catch((e) => setError(e.message));
    const timer = setInterval(() => refresh().catch(() => {}), 10000);
    return () => clearInterval(timer);
  }, [user, refresh]);

  async function run(work: () => Promise<string>) {
    setError("");
    setNotice("");
    try {
      setNotice(await work());
    } catch (e) {
      setError((e as Error).message);
    }
    await refresh().catch(() => {});
  }

  if (!user) return null;
  return (
    <div className="shell">
      <Header user={user} />
      <main className="page">
        <h1>Requests waiting for you</h1>
        <p>The agent never moves money on its own. Check what it found, then decide.</p>
        <div role="status">{notice && <p className="notice">{notice}</p>}</div>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {approvals?.length === 0 && <p className="empty">No requests are waiting. New ones appear here.</p>}
        {approvals?.map((a) => (
          <ApprovalCard
            key={a.id}
            approval={a}
            decide={(approve, note) =>
              run(async () => {
                const done = await api<Approval>(`/support/approvals/${a.id}`, { approve, note });
                if (done.status === "FAILED") return `Nothing was refunded. ${done.outcome}.`;
                return approve ? `Approved. ${done.outcome}.` : `Rejected the request for ${a.order_id}.`;
              })
            }
          />
        ))}

        <h2>Open tickets</h2>
        {tickets.length === 0 && <p className="empty">No customer is waiting for a person.</p>}
        <ul className="tickets">
          {tickets.map((t) => (
            <TicketRow
              key={t.id}
              ticket={t}
              reply={(message) =>
                run(async () => {
                  await api(`/support/tickets/${t.id}/reply`, { message });
                  return `Replied to ${t.customer} and closed TCK-${t.id}.`;
                })
              }
            />
          ))}
        </ul>

        {stats && stats.messages > 0 && (
          <p className="stats">
            {stats.messages} {stats.messages === 1 ? "message" : "messages"} answered so far, in{" "}
            {((stats.average_latency_ms ?? 0) / 1000).toFixed(2)} s on average
            {stats.tokens_in > 0 && `, using ${(stats.tokens_in + stats.tokens_out).toLocaleString()} tokens`}
            {stats.tokens_in > 0 && stats.cost_usd !== null && ` ($${stats.cost_usd.toFixed(4)})`}.
          </p>
        )}
      </main>
    </div>
  );
}

function ApprovalCard({
  approval: a,
  decide,
}: {
  approval: Approval;
  decide: (approve: boolean, note: string) => Promise<void>;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function choose(approve: boolean) {
    setBusy(true);
    await decide(approve, note);
    setBusy(false);
  }

  return (
    <article className="request">
      <div>
        <h2>
          {ACTION[a.action]} <span>{a.amount}</span>
        </h2>
        <p>
          {a.customer}, {a.item} ({a.order_id}, {a.payment_id})
        </p>
        <p>{REASON[a.reason] ?? a.reason}</p>
        <label>
          Note to the customer if you reject it (optional)
          <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </label>
        <div className="choices">
          <button className="primary" disabled={busy} onClick={() => choose(true)}>
            Approve {a.amount}
          </button>
          <button disabled={busy} onClick={() => choose(false)}>
            Reject
          </button>
        </div>
      </div>
      <div className="slip">
        <Evidence steps={a.evidence} />
      </div>
    </article>
  );
}

function TicketRow({ ticket: t, reply }: { ticket: Ticket; reply: (message: string) => Promise<void> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <li>
      <p>
        <strong>TCK-{t.id}</strong> {t.customer}
        {t.order_id && `, ${t.order_id}`}. {REASON[t.reason] ?? t.reason}
      </p>
      <blockquote>{t.question}</blockquote>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          await reply(text.trim());
          setBusy(false);
        }}
      >
        <input
          aria-label={`Reply to ${t.customer}`}
          placeholder="Write a reply"
          value={text}
          maxLength={2000}
          onChange={(e) => setText(e.target.value)}
        />
        <button disabled={busy || !text.trim()}>Reply and close</button>
      </form>
    </li>
  );
}
