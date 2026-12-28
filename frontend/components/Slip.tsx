// The duplicate slip: what the agent checked before it answered.
import { ACTION, INTENT, ORDER_STATUS } from "@/lib/labels";
import type { AgentResult, Order, Payment, Refund, ToolRecord } from "@/lib/types";

const TOOL: Record<string, string> = {
  list_orders: "Orders in the account",
  get_order: "Order",
  get_payments: "Payments",
  get_refunds: "Refunds",
  search_knowledge_base: "Help centre",
};

const sentence = (text: string) => text.charAt(0) + text.slice(1).toLowerCase();

function lines(step: ToolRecord): [string, string][] {
  const result = step.result;
  if (!step.ok) return [["Lookup failed", String(result.error)]];
  if (result.found === false) return [[Object.values(step.args)[0], "Not found"]];
  switch (step.name) {
    case "get_order": {
      const order = result as unknown as Order;
      return [
        [order.order_id, ORDER_STATUS[order.status]],
        [order.item, order.total],
      ];
    }
    case "get_payments": {
      const payments = result.payments as Payment[];
      if (!payments.length) return [["No payments", ""]];
      return payments.map((p) => [`${p.payment_id}, ${sentence(p.status)}`, p.amount]);
    }
    case "get_refunds": {
      const refunds = result.refunds as Refund[];
      if (!refunds.length) return [["No refunds", ""]];
      return refunds.map((r) => [`${r.refund_id}, ${sentence(r.status)}`, r.amount]);
    }
    case "list_orders":
      return [["Orders checked", String((result.orders as unknown[]).length)]];
    case "search_knowledge_base": {
      const passages = result.passages as { title: string; score: number }[];
      if (!passages.length) return [["Nothing relevant", ""]];
      return passages.map((p) => [p.title, `${Math.round(p.score * 100)}% match`]);
    }
    default:
      return [];
  }
}

export function Evidence({ steps }: { steps: ToolRecord[] }) {
  return (
    <ol className="evidence">
      {steps.map((step, i) => (
        <li key={i}>
          <h3>
            {TOOL[step.name] ?? step.name}
            {step.requested_by === "policy" && (
              <span title="The rules needed this, and the model had not looked it up"> (added by the rules)</span>
            )}
          </h3>
          <dl>
            {lines(step).map(([label, value], j) => (
              <div key={j}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ol>
  );
}

function stamp({ action, decision }: AgentResult): { text: string; tone: string } {
  switch (action.status) {
    case "awaiting_approval":
      return { text: `${ACTION[decision.action]}: waiting for approval`, tone: "wait" };
    case "escalated":
      return { text: `Passed to a person, ${action.ticket_id}`, tone: "wait" };
    case "executed":
      return { text: ACTION[decision.action], tone: "done" };
    case "failed":
      return { text: "The change was not possible", tone: "stop" };
    default:
      return { text: ACTION.none, tone: "none" };
  }
}

export function Slip({ result }: { result: AgentResult }) {
  const { text, tone } = stamp(result);
  const problems = result.verification.first_draft_issues.length;
  return (
    <div className="slip">
      <p className="slip-intent">
        <strong>{INTENT[result.intent]}</strong>
        <span>{Math.round(result.confidence * 100)}% sure</span>
      </p>
      {result.steps.length > 0 ? <Evidence steps={result.steps} /> : <p>No lookup was needed.</p>}
      <p className={`stamp ${tone}`}>{text}</p>
      <p className="slip-check">
        {problems === 0
          ? "Every checked fact in the reply matches the records above."
          : result.verification.replaced_with_template
            ? "The model's replies contained unsupported facts, so a standard reply was sent."
            : `The first draft had ${problems} unsupported ${problems === 1 ? "fact" : "facts"}. It was rewritten.`}
      </p>
      {result.citations.length > 0 && (
        <p className="slip-check">Source: {result.citations.map((c) => c.title).join(", ")}</p>
      )}
      {result.fallback_reason && (
        <p className="slip-check warn">
          Gemini did not answer ({result.fallback_reason}), so the offline baseline took over.
        </p>
      )}
      <p className="slip-foot">
        {result.model}, {(result.latency_ms / 1000).toFixed(2)} s
        {result.tokens_in > 0 && `, ${result.tokens_in + result.tokens_out} tokens`}
        {result.tokens_in > 0 && result.cost_usd !== null && `, $${result.cost_usd.toFixed(5)}`}
      </p>
    </div>
  );
}
