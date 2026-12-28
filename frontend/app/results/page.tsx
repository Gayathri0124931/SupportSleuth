"use client";

import { useEffect, useState } from "react";
import { Header } from "@/components/Header";
import { api } from "@/lib/api";
import type { Evaluation } from "@/lib/types";
import { useUser } from "@/lib/useUser";

const pct = (x: number | null) => (x === null ? "n/a" : `${(x * 100).toFixed(1)}%`);
const share = (p: Evaluation["intent_accuracy"]) => `${pct(p.value)} (${p.correct} of ${p.total})`;

const ROWS: [string, (e: Evaluation) => string][] = [
  ["Test queries", (e) => String(e.queries)],
  ["Intent recognised", (e) => share(e.intent_accuracy)],
  ["Right decision on the right order", (e) => share(e.decision_accuracy)],
  ["Answer correct", (e) => share(e.answer_correctness)],
  ["Wrong actions taken or requested", (e) => String(e.unsafe_actions)],
  ["Tool calls that worked", (e) => `${pct(e.tools.execution_success)} of ${e.tools.calls}`],
  ["Search Recall@1", (e) => pct(e.retrieval.recall_at_1)],
  ["Search Recall@3", (e) => pct(e.retrieval.recall_at_3)],
  ["Search Recall@5", (e) => pct(e.retrieval.recall_at_5)],
  ["First drafts with unsupported facts", (e) => share(e.hallucination.first_drafts_flagged)],
  ["Hallucinations the checker catches", (e) => pct(e.hallucination.checker.recall)],
  ["Average response time", (e) => `${(e.latency_ms.mean / 1000).toFixed(2)} s`],
  ["95% of responses within", (e) => `${(e.latency_ms.p95 / 1000).toFixed(2)} s`],
  ["Cost per query", (e) => (e.cost_per_query_usd === null ? "Unknown" : `$${e.cost_per_query_usd.toFixed(5)}`)],
];

export default function Results() {
  const user = useUser("agent");
  const [runs, setRuns] = useState<Evaluation[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (user) api<Evaluation[]>("/support/evaluations").then(setRuns, (e) => setError(e.message));
  }, [user]);

  if (!user) return null;
  return (
    <div className="shell">
      <Header user={user} />
      <main className="page">
        <h1>Test results</h1>
        <p>
          Measured on a fixed set of written test queries. The offline baseline is a small classifier with
          rules and templates. It is not a language model.
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {runs?.length === 0 && (
          <p className="empty">No reports yet. Run python -m backend.evaluation.run to create one.</p>
        )}
        {runs && runs.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Metric</th>
                  {runs.map((r) => (
                    <th scope="col" key={r.name}>
                      {r.model === "offline-baseline" ? "Offline baseline" : r.model}
                      <small>
                        {r.retrieval.embedder === "tfidf" ? "TF-IDF search" : "Sentence Transformers search"}
                      </small>
                      {r.fallbacks_to_baseline > 0 && (
                        <small className="warn">Not valid: {r.fallbacks_to_baseline} queries fell back</small>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ROWS.map(([label, value]) => (
                  <tr key={label}>
                    <th scope="row">{label}</th>
                    {runs.map((r) => (
                      <td key={r.name}>{value(r)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
