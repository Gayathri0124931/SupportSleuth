# SupportSleuth

[![CI](https://github.com/Gayathri0124931/SupportSleuth/actions/workflows/ci.yml/badge.svg)](https://github.com/Gayathri0124931/SupportSleuth/actions/workflows/ci.yml)

A customer support agent that investigates a problem before it answers. A customer writes "My payment was deducted, but my order is still showing pending". The agent finds the order, checks the payment, confirms the order if the rules allow it, and explains what happened. Refunds always wait for a person to approve them.

![The chat, with a slip that lists what the agent looked up](docs/chat.png)

## What it does

- **Understands the request.** Sorts each message into one of 9 intents, in English or mixed Hindi and English.
- **Uses tools.** A LangGraph agent looks up orders, payments and refunds, and searches the help centre (RAG with Sentence Transformers and FAISS).
- **Acts within limits.** The model has read-only tools. Fixed rules choose the action, and anything that moves money goes to an approval queue.
- **Checks its own reply.** Every ID, amount, date, duration and "your refund was processed" claim must match the evidence. If it does not, the reply is rewritten or replaced.
- **Remembers the conversation.** "Cancel it" works, because the agent knows which order you were discussing.
- **Hands over.** Late deliveries, overdue refunds and requests for a person become tickets that support staff can answer.

![The approval queue for support staff](docs/support.png)

## Architecture

```mermaid
flowchart LR
    Q[Customer message] --> C[classify]
    C --> I[investigate]
    I <--> T[read-only tools]
    T --- DB[(PostgreSQL<br/>orders, payments, refunds)]
    T --- KB[(Help centre<br/>FAISS)]
    I --> E[check evidence]
    E --> D[decide<br/>fixed rules]
    D --> A[act]
    A -->|refunds| H[human approval]
    A --> W[write reply]
    W --> V[verify facts]
    V -->|unsupported fact| W
    V --> R[Reply, evidence, action]
```

Gemini works in `classify`, `investigate` and `write`. The other steps are ordinary code. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains the design decisions.

| Part | Technology |
|---|---|
| Agent | LangGraph, Gemini API (structured output and function calling), Pydantic |
| Search | Sentence Transformers (all-MiniLM-L6-v2), FAISS |
| Backend | Python, FastAPI, SQLAlchemy, PostgreSQL, JWT |
| Frontend | Next.js, React, TypeScript |
| Delivery | Docker Compose, GitHub Actions, AWS EC2 guide |

## Run it

You need Docker.

```bash
git clone https://github.com/Gayathri0124931/SupportSleuth.git
cd SupportSleuth
cp .env.example .env    # then set JWT_SECRET, POSTGRES_PASSWORD and GEMINI_API_KEY
docker compose up --build
```

Open http://localhost:3000 and use one of the two demo buttons. The API documentation is at http://localhost:8000/docs.

A Gemini key is free at [Google AI Studio](https://aistudio.google.com/apikey). Without one, the app runs on an **offline baseline** (a small classifier, rules and templates), which is not a language model.

<details>
<summary>Run it without Docker</summary>

You need Python 3.12 or newer and Node.js 22. The backend uses SQLite unless `DATABASE_URL` is set.

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn backend.main:app

# in a second terminal
cd frontend
npm install
npm run dev
```

</details>

To put it online, see [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md).

## Evaluation

Measured on 127 written test queries that were not used for training or tuning. This is the **offline baseline**, so it shows what the project does *without* a language model. Gemini has not been measured yet.

| Metric | TF-IDF search | Sentence Transformers search |
|---|---|---|
| Intent classification accuracy | 81.1% | 81.1% |
| Answer correctness | 73.2% | **76.4%** (95% CI 68 to 83%) |
| Wrong actions taken or requested | 0 of 127 | 0 of 127 |
| Tool execution success | 255 of 255 calls | 255 of 255 calls |
| Retrieval Recall@1 / Recall@3 (25 questions) | 56% / 84% | **80% / 100%** |
| Hallucination checker precision / recall (40 labelled replies) | 100% / 77% | 100% / 77% |
| Mean response time | 9 ms | 11 ms |

What the results say:

- **Searching by meaning beats searching by words.** Sentence Transformers puts the right passage in the top 3 for all 25 questions. TF-IDF misses 4.
- **The baseline's weak spot is recognising general questions.** It finds only half of them, because a small classifier cannot cover every wording. This is where a language model should help most.
- **When the baseline was wrong, it did no damage.** Its mistakes led to a question or an unhelpful answer. None of the 127 queries caused a wrong refund or cancellation.
- **The hallucination checker has a blind spot.** It caught 20 of 26 invented replies. The 6 it missed contain no wrong ID, amount or date, only invented reasons and promises such as "I also called your bank".

The full reports, with every wrong answer, are in [reports/](reports/).

Run it yourself:

```bash
python -m backend.evaluation.run                                # offline baseline
python -m backend.evaluation.run --provider gemini --delay 20   # needs GEMINI_API_KEY
```

You can also run the Gemini evaluation on GitHub: add the key as a repository secret named `GEMINI_API_KEY`, then start the **Evaluate** workflow in the Actions tab. It commits the report to `reports/`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover the rules, permissions between customers, approvals, invented replies, failures of the model and the metrics. The Gemini code is tested against a local stand-in for the API.

## Project structure

```
backend/
  agents/        LangGraph agent, tools, prompts, hallucination check
  rag/           embeddings, FAISS search, help centre articles
  services/      rules, actions, simulated orders and payments
  evaluation/    metrics and the test runner
  api/           login, chat, support staff
  database/      tables and demo data
frontend/        Next.js app
datasets/        training examples and test queries
reports/         measured results
tests/
docs/
```

The shop, its customers and all payments are simulated.

## Author

**Atmakuri Sai Gayathri** ([@Gayathri0124931](https://github.com/Gayathri0124931))
