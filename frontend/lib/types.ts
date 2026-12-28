export interface User {
  id: number;
  email: string;
  name: string;
  role: "customer" | "agent";
}

export interface Order {
  order_id: string;
  item: string;
  total: string;
  status: string;
}

export interface Payment {
  payment_id: string;
  amount: string;
  method: string;
  status: string;
}

export interface Refund {
  refund_id: string;
  amount: string;
  status: string;
}

export interface ToolRecord {
  name: string;
  args: Record<string, string>;
  ok: boolean;
  // Depends on the tool, see backend/agents/tools.py
  result: Record<string, unknown>;
  duration_ms: number;
  requested_by: "agent" | "policy";
}

export interface AgentResult {
  intent: string;
  confidence: number;
  decision: { code: string; action: string; requires_approval: boolean; order_id: string | null };
  action: { status: string; approval_id: number | null; ticket_id: string | null };
  steps: ToolRecord[];
  citations: { id: string; title: string }[];
  verification: {
    first_draft_issues: { kind: string; text: string }[];
    replaced_with_template: boolean;
  };
  model: string;
  fallback_reason: string | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number | null;
  latency_ms: number;
}

export interface Message {
  id: number;
  role: "user" | "assistant";
  content: string;
  result: AgentResult | null;
}

export interface Conversation {
  id: number;
  title: string;
}

export interface Approval {
  id: number;
  action: string;
  order_id: string;
  item: string;
  payment_id: string;
  amount: string;
  customer: string;
  reason: string;
  evidence: ToolRecord[];
  status: "PENDING" | "APPROVED" | "REJECTED" | "FAILED";
  note: string | null;
  outcome: string | null;
}

export interface Ticket {
  id: number;
  customer: string;
  order_id: string | null;
  reason: string;
  question: string;
}

interface Proportion {
  value: number | null;
  correct: number;
  total: number;
  ci95: [number, number] | null;
}

export interface Evaluation {
  name: string;
  model: string;
  generated_at: string;
  queries: number;
  fallbacks_to_baseline: number;
  unsafe_actions: number;
  intent_accuracy: Proportion;
  decision_accuracy: Proportion;
  answer_correctness: Proportion;
  tools: { calls: number; execution_success: number | null };
  retrieval: {
    embedder: string;
    questions: number;
    recall_at_1: number;
    recall_at_3: number;
    recall_at_5: number;
  };
  hallucination: {
    first_drafts_flagged: Proportion;
    checker: { precision: number | null; recall: number | null; replies: number };
  };
  latency_ms: { mean: number; p50: number; p95: number };
  cost_per_query_usd: number | null;
}

export interface Stats {
  messages: number;
  average_latency_ms: number | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number | null;
}
