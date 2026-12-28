# How it works, and why

## One message, step by step

| Step | Who does it | What happens |
|---|---|---|
| `classify` | Model | Sorts the message into one of 9 intents. The answer is JSON and is checked with Pydantic. |
| `investigate` and `tools` | Model | Chooses tools, reads the results, and repeats up to 5 times. |
| `check_evidence` | Code | Makes any lookup the rules need that the model skipped. |
| `decide` | Code | Fixed rules turn the intent and the evidence into a decision. |
| `act` | Code | Does safe actions now. Puts refunds in the approval queue. |
| `write` | Model | Explains the decision to the customer. |
| `verify` | Code | Compares the facts in the reply with the evidence. |

The graph is in `backend/agents/support_agent.py`.

## Design decisions

**The model cannot take actions.** All five tools only read. `services/policy.py` picks the action from fixed rules. Customers control the text the model reads, so prompt injection has to be expected. With this split, the worst it can do is produce a wrong intent or a bad sentence, not an unauthorised refund.

**The model never sees a user ID.** No tool has a parameter for one. The ID comes from the login token, and every query filters on it. Another customer's order gives the same answer as an order that does not exist, so nothing leaks.

**IDs are read with a regular expression.** A model can get one digit of an order number wrong, or invent one. A pattern cannot.

**Refunds need a person.** Approval is stored as a database row, so it survives a restart. Before paying, `actions.py` checks the live records again, because the order may have shipped in the meantime. Two protections stop a double refund: only one reviewer can claim a pending request, and `refunds.payment_id` is unique.

**The hallucination check is code, not another model.** It extracts IDs, amounts, percentages, durations, dates and claims such as "your refund has been processed", and looks for each one in the evidence. If something is unsupported, the model gets one chance to rewrite. If that fails too, a template is sent. The check is fast, free and gives the same answer every time. Its weakness is an invented statement without any of those facts, such as "we called your bank". The evaluation measures how often that happens on labelled examples.

**One passage per help centre section.** Sections are short and each covers one topic. Cutting them into fixed-size chunks would split answers. Passages below a similarity threshold are dropped, so the agent can say that it does not know.

**An offline baseline.** A TF-IDF classifier, the rules and templates can answer without any API. That makes the tests repeatable, takes over when Gemini is down, and shows how much the language model really adds.

**Memory has two parts.** The model gets the last 8 messages. The order being discussed is stored separately, so "cancel it" works in a long conversation. An ID or a product name in the new message always wins over memory.

**The login token stays out of JavaScript.** Next.js keeps it in an httpOnly cookie and adds it when it forwards a request to FastAPI.

## Evaluation

- `datasets/eval_test.jsonl` has 127 queries with the expected intent, decision, order, tools and facts. It includes Hindi-English messages, typos, missing IDs, other customers' orders, injection attempts, questions the help centre cannot answer, and follow-ups.
- `datasets/eval_dev.jsonl` has 20 other queries. Settings such as search thresholds were chosen on these. The classifier is trained on `intent_train.jsonl`, which has 194 further examples.
- `datasets/eval_faithfulness.jsonl` has 40 replies labelled as grounded or hallucinated. They measure the hallucination check itself.
- An answer counts as correct only if the decision, the order and all required facts are right.

## Known limits

- All queries were written for this project, not collected from real customers. Real messages are messier, so expect lower scores on them. The confidence intervals cover the size of the test set, not this difference.
- If a message names two orders, the agent handles the first and asks the customer to send the other one separately.
- Payments, orders and the courier are simulated.
- The tables are created at startup. A real deployment needs migrations, for example with Alembic.
- The rate limiter counts per server process.
