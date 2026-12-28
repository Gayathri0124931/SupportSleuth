# Architecture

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

### Who chooses the action

All five tools are read-only, and `services/policy.py` picks the action from fixed rules. Customers control part of the text the model reads, so prompt injection has to be expected. If someone manages it, they can get a wrong intent or an odd sentence out of the model. They can't get a refund.

### Keeping customers apart

No tool takes a user ID. It comes from the login token, and every query filters on it. If you ask about another customer's order, you get the same answer as for an order that doesn't exist.

### Reading IDs

Order, payment and refund IDs are pulled out of the message with a regular expression, because a model can change a digit or make up an ID.

### Refund approval

A request for approval is a database row, so it survives a restart. The order may have shipped while the request was waiting, so `actions.py` checks the live records again before it refunds anything. Double refunds are blocked in two places: only one reviewer can claim a pending request, and `refunds.payment_id` is unique.

### Checking replies for invented facts

`verifier.py` pulls the IDs, amounts, percentages, durations and dates out of a reply, along with claims such as "your refund has been processed", and looks for each one in the evidence. If something is missing there, the model gets one chance to rewrite. After a second failure the customer gets a template. The check is written as rules, so it costs nothing and gives the same result every time. It can't catch an invented statement that has none of these in it, such as "we called your bank". The evaluation counts how often that happens on labelled examples.

### Help centre passages

Each section of a help centre article is one passage. The sections are short and stick to one topic, and fixed-size chunks would cut answers in half. Passages below a similarity threshold are dropped, which lets the agent say it doesn't know.

### The offline baseline

A TF-IDF classifier, the rules and the templates can answer without any API. The tests use this baseline because it gives the same output every time. It also takes over when Gemini is down, and it is the comparison for Gemini's results.

### Memory

The model sees the last 8 messages. The order under discussion is stored separately, so "cancel it" still works late in a long conversation. If a new message contains an ID or a product name, that wins over memory.

### Login token

Next.js keeps the token in an httpOnly cookie, where scripts on the page can't read it, and adds it when it forwards a request to FastAPI.

## Evaluation

`datasets/eval_test.jsonl` holds the 127 test queries with the expected intent, decision, order, tools and facts. It includes Hindi-English messages, typos, missing IDs, other customers' orders, injection attempts, follow-ups, and questions the help centre can't answer. An answer only counts as correct if the decision, the order and all required facts are right.

Settings such as the search thresholds were chosen on 20 other queries in `datasets/eval_dev.jsonl`. The classifier is trained on another 194 examples in `intent_train.jsonl`. The 40 labelled replies in `datasets/eval_faithfulness.jsonl` measure the check for invented facts.

## Known limits

- All queries were written for this project. Messages from real customers are messier, so expect lower scores on them. The confidence intervals only account for the size of the test set.
- If a message names two orders, the agent handles the first and asks the customer to send the other one separately.
- Payments, orders and the courier are simulated.
- The tables are created at startup. A real deployment needs migrations, for example with Alembic.
- The rate limiter counts per server process.
