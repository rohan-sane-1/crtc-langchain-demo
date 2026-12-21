# CRTC Proceeding Analysis Copilot

A web app that uses AI to answer questions about Canadian telecom and broadcasting regulatory
proceedings. Every answer points to the exact paragraph of the filing it came from.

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

## How the AI works

The AI side is built with three tools from LangChain, a company that makes open-source software for
AI apps:

- **LangChain** connects an AI model to the tools and data it needs. Here, the model is Google
  Gemini and the tools search the case documents.
- **LangGraph** runs the AI one step at a time and saves each conversation. That is what lets a
  user close a chat and pick it up again days later.
- **LangSmith** is a monitoring service. It records every step the AI takes: each question, each
  search, each answer, how long each one took, and whether the answer was good.

### What happens when you ask a question

```mermaid
flowchart TD
    Q["💬 You ask a question"] --> N["The app adds a coverage note<br/><i>41 of 43 documents searchable</i>"]
    N --> A["🤖 AI model: Google Gemini<br/>decides what to look up<br/><i>switches to a backup model if busy</i>"]
    A -- "searches, often several times" --> S["🔎 Search tool<br/>meaning-based + exact-word search<br/><i>only this case's documents</i>"]
    S -- "passages labelled c1, c2, c3 …" --> A
    A -- "writes an answer citing [c1] [c3]" --> C(["✅ Citation check<br/>every paragraph cites a real passage?"])
    C -- "yes" --> U["📄 Answer appears on screen<br/>clicking a citation opens the source paragraph"]
    C -- "no: asked to fix it, once" --> A
    C -- "still failing after the fix" --> W["⚠️ Answer shown with a warning"]

    L["📊 LangSmith records every step<br/>timings, searches, passages, quality scores"]
    A -.-> L
    S -.-> L
    C -.-> L

    classDef ai fill:#e8f0fe,stroke:#4a6fd1,color:#1a2b5c
    classDef check fill:#e7f6ec,stroke:#3a9a5b,color:#173d24
    classDef monitor fill:#f3f3f3,stroke:#999,color:#333,stroke-dasharray: 4 3
    class A,S ai
    class C check
    class L monitor
```

1. **The app tells the AI what it can read.** Before the question, the app adds a short note such
   as "43 documents on record, 41 searchable", so the AI knows when its answer may be incomplete.
2. **The AI decides what to look up.** It doesn't answer from memory. It searches the case's
   documents, often several times with different wording.
3. **The search combines two methods.** One finds passages that *mean* the same thing even when
   the words differ. The other finds *exact* words, such as a company name or a section number.
   The results of both are merged into one ranked list.
4. **Every passage gets a label.** Each paragraph the search returns is tagged `c1`, `c2`, `c3`,
   and so on. The AI must end every paragraph of its answer with the labels it relied on.
5. **The app checks the answer before showing it.** If a paragraph has no citation, or cites a
   label that the search never returned, the AI is asked to fix the answer once. Answers that
   still fail are shown with a warning.
6. **The answer appears as it's written.** Clicking a citation opens the original paragraph next
   to the chat.

### Problems this solves

| Problem | What was built |
|---|---|
| AI models can make things up. | The AI may only use passages it found, every paragraph must cite one, and an automatic checker rejects answers that break that rule. |
| The AI could be steered toward another case's documents. | The app sets which case a chat is about. The AI has no way to change it, so its searches can only reach that case. |
| A filing could hide instructions meant to trick the AI ("prompt injection"). | Document text is marked as untrusted material, not commands. The AI also has no tools that change data, browse the web or run programs. |
| The free AI service is often overloaded or out of quota. | If a model errors, or hasn't started answering within a few seconds, the app switches to a backup model. The failing model is skipped for 3 minutes instead of being retried on every question. |
| Long conversations get slower and cost more. | Search results from earlier questions are trimmed from what the AI re-reads. The full conversation is still saved. |
| An answer cut off by Stop or a crash would break the chat. | Before the next question, the app repairs the half-finished step automatically. |
| A user closes the tab mid-answer. | The answer finishes in the background, is saved, and is there when the chat is reopened. |

### Measuring and improving it with LangSmith

- **Every question is recorded.** LangSmith logs each search, model call and answer, how long each
  one took, and which document passages the AI was shown. To protect privacy, a user is recorded
  only by an anonymous code, never by name or email address.
- **Quality is scored automatically.** Each answer is scored on whether all its citations passed
  the check and how many sources it used. Users' thumbs up/down ratings are added as well.
- **Document problems are visible.** Each document the app tries to read is logged with its
  outcome and, if it failed, the reason, for example "scanned page with no readable text".
- **The records changed the design.** Answers used to take about 40 seconds on a typical
  question, and up to 95 seconds. The records showed that about 80% of that time went to waiting
  on the overloaded AI service. They also showed the AI was making about 12 model calls per
  question. The fixes were:
  - Strict time limits on each call, instead of the AI library's slow hidden retries.
  - Automatic switching to a backup model, described above.
  - Trimming earlier search results from what the AI re-reads.
  - Replacing the first agent framework, LangChain's Deep Agents, with a simpler setup. Deep Agents
    gave the AI features it never used, and the records showed those features added model calls to
    every question.

  In a small follow-up test (6 answered questions), the AI made about 4 model calls per question
  instead of 12. The speed hasn't been re-measured properly yet, because the AI service's free
  daily quota ran out during testing.

<details>
<summary><b>Technical details for engineers</b></summary>

- **Agent:** LangChain `create_agent` on the LangGraph runtime, with four tools and
  `context_schema=CaseContext` ([build.py](backend/app/agent/build.py)). Tools read
  `case_id` from `ToolRuntime[CaseContext]`, never from model arguments, and register each passage
  in a per-turn citation registry ([context.py](backend/app/agent/context.py),
  [tools/search.py](backend/app/agent/tools/search.py)). Passages are wrapped in
  `<source_text id="cN" …>` delimiters, and any closing tag inside a filing is stripped.
- **Retrieval:** pgvector cosine top-N plus Postgres full-text search, fused with reciprocal rank
  fusion (k=60), always filtered by case ([retrieval.py](backend/app/agent/retrieval.py)).
  Embeddings use a local `bge-small-en-v1.5`.
- **Middleware:**
  - `CooldownFallbackMiddleware` is a circuit breaker with a time-to-first-chunk watchdog. Unlike
    LangChain's `ModelFallbackMiddleware`, it doesn't retry the overloaded primary model first
    ([breaker.py](backend/app/agent/breaker.py)).
  - `BoundedHistoryMiddleware` replaces tool results from earlier turns with a stub
    ([history.py](backend/app/agent/history.py)).
  - `PatchToolCallsMiddleware` answers tool calls left without a result after an interrupted turn,
    which Gemini would otherwise reject ([patch_tool_calls.py](backend/app/agent/patch_tool_calls.py)).
- **Memory:** a LangGraph Postgres checkpointer, with one `thread_id` per chat. It wraps the sync
  `PostgresSaver` in threads, because psycopg's async API is fragile on Windows' event loop
  ([checkpointer.py](backend/app/agent/checkpointer.py)).
- **Citation check:** a pure function ([citations.py](backend/app/agent/citations.py)) and one
  repair turn that feeds the validator's warnings back to the agent.
- **Streaming:** `agent.astream(stream_mode=["messages","updates"])` runs in its own task, which
  feeds an SSE queue. The route supports a real cancel endpoint, saves that can't be cancelled,
  and per-turn deadlines ([messages.py](backend/app/routes/messages.py)).
- **LangSmith tracing:**
  - Each turn has a root `crtc_chat_turn` trace. Metadata `thread_id` groups the turns of a chat
    into one thread. Other metadata: `user_hash`, `case_id`, `model` and `app_version`.
  - `hybrid_search` is `@traceable(run_type="retriever")`.
  - Root outputs include every retrieved passage (`sources`), so online evaluators can grade
    groundedness.
  - Feedback keys: `citation_valid`, `n_citations` and `user_score`.
  - Each ingested document gets an `ingest_document` span tagged `doc_status:*`, `reason:*` and
    `changed`.

  See [docs/langsmith.md](docs/langsmith.md).
- **Latency work:** the probe and LangSmith export scripts are in [backend/scripts/](backend/scripts/).
  Results are in [latency-baseline.md](docs/engineering/latency-baseline.md) and
  [decision 005](docs/decisions/005-chat-latency.md).

</details>

## Engineering highlights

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
