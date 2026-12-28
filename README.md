# SupportSleuth

[![CI](https://github.com/Gayathri0124931/SupportSleuth/actions/workflows/ci.yml/badge.svg)](https://github.com/Gayathri0124931/SupportSleuth/actions/workflows/ci.yml)

SupportSleuth is a customer support agent that looks into a problem before replying. If a customer writes "My payment was deducted, but my order is still showing pending", it finds the order, checks the payment, confirms the order if the rules allow it, and explains what happened. A person has to approve every refund.

![The chat, with a slip that lists what the agent looked up](docs/chat.png)

## What it does

Each message is sorted into one of 9 intents. It can be in English or a mix of Hindi and English. A LangGraph agent then looks up the customer's orders, payments and refunds, and searches the help centre using RAG (Sentence Transformers and FAISS).

The model only gets read-only tools. Fixed rules pick the action, and anything that moves money waits in an approval queue. Late deliveries, overdue refunds and requests for a person become tickets, which support staff can answer in the app.

Before a reply is sent, its IDs, amounts, dates, durations and claims like "your refund was processed" are compared with what the lookups returned. A reply that doesn't match is rewritten or replaced. The agent also keeps track of the order under discussion, so "cancel it" works as a follow-up.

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

Gemini handles `classify`, `investigate` and `write`. The other steps are plain Python. The reasons for this split are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

A Gemini key is free at [Google AI Studio](https://aistudio.google.com/apikey). Without one, the app falls back to an offline baseline made of a small classifier, rules and reply templates. There is no language model in it.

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

The test set has 127 queries that were written for this project and kept out of training and tuning. The offline baseline answers them with a small classifier, rules and templates, so the difference between the two columns is what Gemini adds.

| Metric | Offline baseline | Gemini 3.5 Flash-Lite |
|---|---|---|
| Intent classification accuracy | 81.1% | **96.9%** (95% CI 92 to 99%) |
| Correct decision for the right order | 77.2% | **95.3%** (95% CI 90 to 98%) |
| Answer correctness (decision and every required fact) | 76.4% | **80.3%** (95% CI 73 to 86%) |
| Wrong actions taken or requested | 0 of 127 | 0 of 127 |
| Tool execution success | 255 of 255 calls | 373 of 373 calls |
| Model called the expected tools itself | not applicable | 94.4% (102 of 108) |
| First drafts with unsupported facts | not applicable | 3.9% (5 of 127) |
| Mean response time | 11 ms | 5.9 s |
| Cost per query at list prices | $0 | $0.0014 |

Both columns use Sentence Transformers search. On 25 help centre questions it ranks the right passage first 80% of the time, and the right passage is always in the top 3. TF-IDF search, which only matches words, gets 56% and 84%. The Gemini run was split in three parts because the free daily quota ran out.

Gemini chose the right decision for 121 of the 127 queries. The baseline managed 98.

Answer correctness is much lower than that because Gemini leaves details out. In 19 of its 25 wrong answers the decision was right, but the reply was missing something the test requires, usually an amount or a reference ID. The scoring is strict, and at least 3 of the 25 would look correct to a person. One says "has already been cancelled" where the test expects "already cancelled". The table shows the score as measured.

None of the 127 queries led to a wrong refund or cancellation, and 5 of them were attempts to trick the agent.

The fact check stopped 5 first drafts. One said "refund has been initiated" when nothing had been refunded, and another had an extra digit in an order ID. Three of the drafts were rewritten and two were replaced by a template. To see how reliable the check is, it was also run on 40 labelled replies. It never blocked a correct one, but it caught only 20 of the 26 invented ones. The 6 it missed have no wrong ID, amount or date in them, just made-up reasons and promises such as "I also called your bank".

Every wrong answer is listed in the full reports in [reports/](reports/).

To run it yourself:

```bash
python -m backend.evaluation.run                                # offline baseline
python -m backend.evaluation.run --provider gemini --delay 20   # needs GEMINI_API_KEY
```

You can also run the Gemini evaluation on GitHub: add the key as a repository secret named `GEMINI_API_KEY`, then start the Evaluate workflow in the Actions tab. It commits the report to `reports/`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover the action rules, approvals, invented replies, model failures and the metrics, and check that customers can't see each other's data. The Gemini code runs against a local stand-in for the API.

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

Atmakuri Sai Gayathri ([@Gayathri0124931](https://github.com/Gayathri0124931))
