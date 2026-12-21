# CRTC Proceeding Analysis Copilot

A full-stack RAG application that answers questions about Canadian telecom and broadcasting
regulatory proceedings, citing the exact paragraph of every filing it uses.

The CRTC (Canada's telecom and broadcasting regulator) publishes thousands of public proceedings.
Each one can hold dozens of filings in mixed formats: PDFs, scanned images, Word and Excel files,
and ZIP archives of more files. A regulatory analyst who wants to know what each party argued, or
what the Commission decided, has to read all of them. This copilot ingests a proceeding's whole
public record and answers questions grounded in it. **Every paragraph of every answer cites its
source**, and those citations are checked automatically.

**Stack:** Python · FastAPI · LangChain / LangGraph · Gemini · Postgres + pgvector · Next.js ·
Docker · LangSmith · GitHub Actions

---

## What it does

- **Pick a proceeding, then ask questions.** You search the live CRTC proceedings list (about 7,000
  cases) and open a chat about one case. Chats are saved and can be reopened or searched later.
- **Paragraph-level citations.** Answers are streamed over SSE. Each paragraph ends with markers
  like `[c3][c7]` that open the source passage (document, filer, paragraph number and page) in a
  side panel.
- **Grounded answers.** The agent answers only from passages it retrieved. It keeps what a party
  *argued* separate from what the CRTC *decided*, and says so when the record has no answer.
- **Complete coverage, reported honestly.** Every document on a case's public record is either
  ingested or listed as missing, along with the reason. The chat always shows how much of the
  record it can read (for example "41 of 43 documents searchable") and how to get the rest. A user
  can upload a missing file, and the app matches it to the right gap in the record.
- **Always up to date.** Opening a case checks the CRTC for new filings, and a scheduled job
  refreshes active cases every six hours.

## Architecture

```mermaid
flowchart LR
    UI["Next.js frontend<br/>chat · citations · coverage"] -- "REST + SSE" --> API["FastAPI backend"]
    API --> Agent["LangChain agent<br/>(LangGraph runtime)"]
    Agent -- "tools" --> Search["Hybrid search<br/>pgvector + full-text, RRF"]
    Agent --> LLM["Gemini<br/>primary + fallbacks"]
    Search --> DB[("Postgres + pgvector<br/>chunks · chats · checkpoints")]
    API --> Sync["Ingestion pipeline<br/>fetch → parse → chunk → embed"]
    Sync -- "robots.txt-aware,<br/>rate-limited client" --> CRTC["crtc.gc.ca"]
    Sync -- "unix socket" --> Doc["doctools container<br/>OCR + LibreOffice<br/>no network"]
    Sync --> DB
    Sched["Scheduler<br/>(supercronic)"] --> Sync
    Agent -. "traces, feedback" .-> LS["LangSmith"]
```

**Request path.** A question goes to `POST /chats/{id}/messages`. The agent's tools,
`search_case_documents`, `get_paragraphs` and `check_kb_status`, are always scoped to the chat's
case. That scope comes from runtime context and never from a model argument, so the model cannot
query another case. When the answer is finished, a validator checks that every paragraph cites at
least one passage that the tools really returned in that run. The structured answer then streams
back to the browser.

**Ingestion path.** For each filing on the record, the pipeline:

1. downloads it through a hardened HTTP client;
2. detects the real file type from its bytes;
3. parses it in a sandboxed worker process;
4. splits it into chunks of whole paragraphs, keeping the document's own paragraph numbers;
5. embeds the chunks locally with `bge-small-en-v1.5`;
6. upserts them in a single transaction.

## Engineering highlights

**Retrieval and agent**
- **Hybrid retrieval.** pgvector cosine search and Postgres full-text search are merged with
  reciprocal rank fusion ([retrieval.py](backend/app/agent/retrieval.py)).
- **Citation validation.** A pure function parses each answer and rejects uncited paragraphs or
  citation ids the tools never returned ([citations.py](backend/app/agent/citations.py)). The
  result is logged to LangSmith as feedback.
- **Model failover with a circuit breaker.** On a 503, a 429 or a slow first token, the agent
  switches to the next Gemini model. The failing model is then skipped for a cooldown period
  ([breaker.py](backend/app/agent/breaker.py)).
- **Measured, then simplified.** The first version used `deepagents`. Tracing showed that its
  extra tools and long prompt added LLM calls to every turn. It was replaced with a lean
  `create_agent` plus custom middleware ([decision 005](docs/decisions/005-chat-latency.md)).

**Handling untrusted documents**
- **Isolated `doctools` container.** Tesseract OCR and LibreOffice conversion run in a container
  with **no network**, a read-only filesystem, all capabilities dropped and a non-root user. It is
  reachable only over a unix socket ([decision 003](docs/decisions/003-deployable-doctools-container.md)).
- **Parser sandbox.** Parsing runs in a subprocess with time and memory limits, plus caps on ZIP
  entry count, nesting depth and compression ratio.
- **Prompt-injection defence.** Filing text is wrapped and labelled as untrusted source text, and
  the agent has no tools that write, browse or run shell commands.

**Fetching responsibly**
- **Well-behaved client.** The client allows only `*.crtc.gc.ca` hosts, enforces HTTPS, obeys
  robots.txt, rate-limits its requests and caps download sizes. It never tries to get around a
  Cloudflare challenge. A 403 or 429 is recorded and reported, not retried in a loop
  ([client.py](backend/app/crtc/client.py)).

**Security and operations**
- **Auth.** Google Sign-In ID tokens are verified on the server, which then issues an HttpOnly
  session cookie. Mutating routes check the Origin header. Every query is filtered by the current
  user, and requests are rate-limited per user.
- **Observability.** Every chat turn is one LangSmith trace, with nested spans for tools,
  retrieval and ingestion. Traces carry hashed user ids, never email addresses, and record thumbs
  up/down and citation-validity feedback ([docs/langsmith.md](docs/langsmith.md)).
- **CI.** Each push to `main` and each pull request builds every image, runs the backend tests
  (700+) and the doctools tests against real Tesseract and LibreOffice, and runs a Trivy scan.
  The build fails on any fixable HIGH or CRITICAL CVE ([ci.yml](.github/workflows/ci.yml)).
- **Written decisions.** Design choices are recorded in [docs/decisions/](docs/decisions/),
  together with security reviews and design specs.

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, Tailwind CSS 4, TypeScript |
| API | FastAPI (async), SSE streaming, SQLAlchemy 2 (async) + Alembic |
| Agent | LangChain `create_agent` on LangGraph, Postgres checkpointer (one thread per chat) |
| LLM | Google Gemini Flash (free tier) with ordered fallback models |
| Embeddings | `sentence-transformers` · `BAAI/bge-small-en-v1.5` (local, CPU) |
| Storage | Postgres 16 + pgvector (HNSW index) + full-text search (GIN index) |
| Parsing | PyMuPDF, DOCX/XLSX/PPTX/RTF/HTML parsers, Tesseract OCR, LibreOffice (sandboxed) |
| Observability | LangSmith tracing, feedback and metadata |
| Ops | Docker Compose, supercronic scheduler, GitHub Actions, Trivy |

## Running it locally

**Prerequisites:** Docker, a Google OAuth Web client ID, and a Google AI Studio API key (the free
tier works). A LangSmith key is optional.

```bash
# 1. Configuration
cp deploy/compose.env.example .env            # set POSTGRES_PASSWORD (and the NEXT_PUBLIC_* values)
cp backend/.env.example backend/.env          # set GOOGLE_API_KEY, GOOGLE_CLIENT_ID, SESSION_SECRET

# 2. Start the stack: postgres, migrations, doctools, backend, scheduler, frontend
docker compose up -d --build

# 3. Open http://localhost:3000 and sign in with Google
```

**Development without containers.** The backend uses [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d postgres
cd backend && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

**Command-line tools:**

```bash
uv run python -m app.cli sync <notice-number>     # sync one case's knowledge base
uv run python -m app.cli report --case <notice>   # coverage report; exits 1 on an integrity problem
uv run python -m app.cli refresh-all --scope active
```

**Tests:**

```bash
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm run typecheck && npm run build
docker compose --profile test run --rm doctools-test uv run pytest tests/doctools   # real OCR/LibreOffice
```

## Repository layout

```
backend/
  app/
    agent/      agent factory, prompts, tools, hybrid retrieval, citation validator, model breaker
    crtc/       hardened CRTC client, robots.txt, case listing, record discovery
    ingest/     file-type detection, parsers, sandboxed worker, chunking, embeddings, pipeline
    doctools/   OCR/LibreOffice service run in the no-network container
    routes/     auth, cases, chats, messages (SSE), sync, documents
    jobs/       scheduled refresh and alerting
  alembic/      database migrations
  tests/        pytest suite (unit, integration and acceptance tests, plus doctools canaries)
frontend/       Next.js app: login, case picker, chat, citation and coverage panels
deploy/         compose and doctools environment templates
docs/           decision records, engineering plans, security reviews, design specs
```

## Status and limitations

- Built and run locally. It is not hosted publicly.
- Gemini's free tier allows about 20 requests per model per day, and one chat turn uses 4 to 12
  calls. That quota, not the code, sets the current latency and throughput
  ([decision 005](docs/decisions/005-chat-latency.md)).
- English records only. CRTC filings that exist only in French are ingested (OCR covers
  `eng+fra`), but the prompts and evaluation are written for English.
- Offline evaluation datasets in LangSmith (phase 6 of [PLAN.md](PLAN.md)) are planned and not
  built yet.

CRTC proceedings and filings are public records. This project is not affiliated with or endorsed
by the CRTC.
