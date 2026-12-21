<div align="center">

# CRTC Proceeding Analysis Copilot

**An AI research assistant for Canadian telecom and broadcasting regulation.<br/>
It answers questions about a proceeding's public record, and every answer cites the exact
paragraph it came from.**

![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?logo=langchain&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![LangSmith](https://img.shields.io/badge/LangSmith-1C3C3C?logo=langchain&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Postgres_+_pgvector-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

[Overview](#overview) · [How the AI works](#how-the-ai-works) · [Architecture](#architecture) ·
[Security and reliability](#security-and-reliability) · [Running locally](#running-locally) ·
[Status](#status-and-next-steps)

</div>

---

## Overview

The CRTC, Canada's telecom and broadcasting regulator, publishes thousands of public proceedings.
A single proceeding can hold dozens of filings: PDFs, scanned pages, Word and Excel files, and ZIP
archives of more files. To learn what each party argued, or what the Commission decided, an analyst
has to read all of them.

This app reads a proceeding's whole public record and lets you ask questions about it in plain
English.

| | |
|---|---|
| **Cited answers** | Every paragraph of an answer cites its source. Clicking a citation opens the original paragraph, with its document, filer and page. |
| **Grounded in the record** | The AI answers only from the documents it found. It keeps what a party *argued* separate from what the CRTC *decided*, and says so when the record has no answer. |
| **Honest about coverage** | The chat always shows how much of the record is readable (for example, *41 of 43 documents searchable*) and lists anything missing with the reason. Users can upload a missing file, and the app matches it to the right gap. |
| **Always current** | Opening a case checks the CRTC for new filings, and active cases are refreshed every six hours. |
| **Saved conversations** | Each chat is about one case. Chats can be reopened and searched later. |

---

## How the AI works

The AI is built on three open-source tools from LangChain:

| Tool | Its role in this project |
|---|---|
| **LangChain** | Connects the AI model (Google Gemini) to the tools it uses to search the case documents. |
| **LangGraph** | Runs the AI one step at a time and saves every conversation, so a chat can be reopened days later. |
| **LangSmith** | Records every step the AI takes: what it searched, what it read, how long each step took, and how good the answer was. |

### Answering a question

```mermaid
flowchart TD
    Q["Question from the user"] --> N["App adds a coverage note<br/><i>what the AI can and can't read</i>"]
    N --> A["AI model plans what to look up"]
    A -- "search" --> S["Hybrid search<br/><i>this case's documents only</i>"]
    S -- "passages labelled c1, c2, c3" --> A
    A -- "draft answer with citations" --> C{"Citation<br/>check"}
    C -- "pass" --> U["Answer shown<br/>with clickable sources"]
    C -- "fail: one retry" --> A
    C -- "fail after retry" --> W["Answer shown<br/>with a warning"]

    classDef step fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    classDef ai fill:#EEF2FF,stroke:#6366F1,color:#1E1B4B
    classDef check fill:#ECFDF5,stroke:#10B981,color:#064E3B
    classDef warn fill:#FFFBEB,stroke:#F59E0B,color:#78350F
    class Q,N,U step
    class A,S ai
    class C check
    class W warn
```

1. **Coverage note.** Before the question reaches the AI, the app adds a line such as *43
   documents on record, 41 searchable*. This tells the AI when its answer may be incomplete.
2. **Search, not memory.** The AI never answers from what it already knows. It searches the case's
   documents, often several times with different wording.
3. **Hybrid search.** Two searches run together. One finds passages with the same *meaning*, even
   in different words. The other finds *exact* terms, such as a company name or a section number.
   Their results are merged into one ranked list.
4. **Labelled passages.** Each passage returned is tagged `c1`, `c2`, `c3`, and so on. The AI must
   end every paragraph of its answer with the labels it relied on.
5. **Citation check.** Before an answer is shown, the app checks that every paragraph has a
   citation and that each label came from a real search result. If the check fails, the AI gets
   one chance to fix the answer.

### Challenges and how they were solved

| Challenge | Approach |
|---|---|
| **AI models can make things up** | Answers may only use passages that were found, every paragraph must cite one, and an automatic check enforces both rules. |
| **Looking at the wrong case** | The app, not the AI, decides which case a chat is about. The AI's searches can only reach that case. |
| **Hidden instructions in filings** ("prompt injection") | Document text is marked as untrusted material, never as commands. The AI also has no tools that can change data, browse the web or run programs. |
| **An overloaded AI service** | If a model fails, or is slow to start answering, the app switches to a backup model. The failing model is then skipped for three minutes. |
| **Long conversations get slow** | Search results from earlier questions are trimmed from what the AI re-reads. The full history is still saved. |
| **Interrupted answers** | If an answer is stopped or crashes partway through, the app repairs the conversation before the next question. If the browser tab closes, the answer still finishes and is saved. |

### Measuring and improving with LangSmith

LangSmith logs every question as one trace. A trace shows each search, the passages the AI was
shown, each model call and how long it took. Users are identified only by an anonymous code. Each
answer also gets quality scores: whether its citations passed the check, how many sources it used,
and the user's thumbs up or down.

Those traces drove the biggest design change. Answers were slow. The traces showed that about 80% of
the time went to waiting on an overloaded AI service, and that the AI made about 12 model calls per
question. Four changes followed:

- strict time limits on each model call, replacing slow hidden retries;
- automatic switching to a backup model;
- trimming earlier search results from what the AI re-reads;
- replacing LangChain's *Deep Agents* framework with a leaner agent. The traces showed that Deep
  Agents' unused features added model calls to every question.

| Measure | Before | After |
|---|---|---|
| AI model calls per question | 11.9 | **4.0**¹ |
| Typical time to a full answer | 39 s (slowest 5%: 95 s) | Not yet re-measured² |

<sub>¹ Small follow-up sample of 6 answered questions.
² The AI service's free daily quota ran out during testing. See
[latency-baseline.md](docs/engineering/latency-baseline.md).</sub>

<details>
<summary><b>Technical details for engineers</b></summary>
<br/>

**Agent.** LangChain `create_agent` on the LangGraph runtime, with four tools and
`context_schema=CaseContext` ([build.py](backend/app/agent/build.py)). Tools read `case_id` from
`ToolRuntime[CaseContext]`, never from model arguments, and register each passage in a per-turn
citation registry ([context.py](backend/app/agent/context.py),
[search.py](backend/app/agent/tools/search.py)). Passages are wrapped in
`<source_text id="cN" …>` delimiters. Any closing tag inside a filing is stripped first.

**Retrieval.** pgvector cosine search and Postgres full-text search are fused with reciprocal rank
fusion (k = 60) and always filtered by case ([retrieval.py](backend/app/agent/retrieval.py)).
Embeddings use `bge-small-en-v1.5`, run locally.

**Middleware.**
- `CooldownFallbackMiddleware` is a circuit breaker with a time-to-first-chunk watchdog. Unlike
  `ModelFallbackMiddleware`, it doesn't retry an overloaded primary model first
  ([breaker.py](backend/app/agent/breaker.py)).
- `BoundedHistoryMiddleware` replaces tool results from earlier turns with a stub
  ([history.py](backend/app/agent/history.py)).
- `PatchToolCallsMiddleware` repairs tool calls left without a result after an interrupted turn
  ([patch_tool_calls.py](backend/app/agent/patch_tool_calls.py)).

**Memory.** A LangGraph Postgres checkpointer, with one `thread_id` per chat. It wraps the
synchronous `PostgresSaver` in worker threads, because psycopg's async API is fragile on the
Windows event loop ([checkpointer.py](backend/app/agent/checkpointer.py)).

**Citations.** A pure validation function ([citations.py](backend/app/agent/citations.py)) plus
one repair turn that feeds the validator's warnings back to the agent.

**Streaming.** `agent.astream(stream_mode=["messages", "updates"])` runs in its own task and feeds
a server-sent-events queue. It supports a real cancel endpoint, saves that can't be cancelled, and
per-turn deadlines ([messages.py](backend/app/routes/messages.py)).

**Tracing.**
- Each turn is a root `crtc_chat_turn` run, with metadata `thread_id`, `user_hash`, `case_id`,
  `model` and `app_version`.
- `hybrid_search` is a `@traceable` retriever.
- Root outputs include every retrieved passage, ready for online groundedness evaluators.
- Feedback keys: `citation_valid`, `n_citations` and `user_score`.
- Each ingested document gets an `ingest_document` span, tagged by status and failure reason.

See [docs/langsmith.md](docs/langsmith.md).

**Latency work.** The probe and trace-export scripts are in [backend/scripts/](backend/scripts/).
The decision is recorded in [decision 005](docs/decisions/005-chat-latency.md).

</details>

---

## Architecture

```mermaid
flowchart TB
    subgraph browser["Browser"]
        UI["Next.js web app<br/><i>chat · citations · coverage</i>"]
    end

    subgraph backend["Backend · FastAPI"]
        direction LR
        API["REST + streaming API"]
        AGENT["AI agent<br/><i>LangChain · LangGraph</i>"]
        ING["Ingestion pipeline"]
        SCHED["Scheduler<br/><i>refresh every 6 h</i>"]
        API --> AGENT
        API --> ING
        SCHED --> ING
    end

    subgraph services[" "]
        direction LR
        GEMINI["Google Gemini<br/><i>AI model</i>"]
        DB[("Postgres + pgvector<br/><i>documents · vectors · chats</i>")]
        DOC["OCR + file conversion<br/><i>isolated · no network</i>"]
        CRTC["CRTC public records"]
    end

    LS["LangSmith<br/><i>traces · quality scores</i>"]

    UI <--> API
    AGENT --> GEMINI
    AGENT --> DB
    ING --> DB
    ING --> DOC
    ING --> CRTC
    backend -.-> LS

    classDef core fill:#EEF2FF,stroke:#6366F1,color:#1E1B4B
    classDef ext fill:#F8FAFC,stroke:#94A3B8,color:#0F172A
    classDef data fill:#ECFDF5,stroke:#10B981,color:#064E3B
    classDef iso fill:#FFFBEB,stroke:#F59E0B,color:#78350F
    class UI,API,AGENT,ING,SCHED core
    class GEMINI,CRTC,LS ext
    class DB data
    class DOC iso
    style browser fill:none,stroke:#CBD5E1,color:#64748B
    style backend fill:none,stroke:#CBD5E1,color:#64748B
    style services fill:none,stroke:none
```

### How documents are ingested

```mermaid
flowchart LR
    F["Fetch<br/><i>polite, rate-limited</i>"] --> T["Detect file type<br/><i>from the bytes</i>"]
    T --> P["Parse<br/><i>sandboxed · OCR if scanned</i>"]
    P --> CH["Chunk<br/><i>whole paragraphs</i>"]
    CH --> E["Embed<br/><i>local model</i>"]
    E --> ST[("Store")]

    classDef step fill:#EEF2FF,stroke:#6366F1,color:#1E1B4B
    classDef data fill:#ECFDF5,stroke:#10B981,color:#064E3B
    class F,T,P,CH,E step
    class ST data
```

Each filing is downloaded and its real file type is checked. It is then parsed in a sandbox, with
OCR for scanned pages, and split into chunks of whole paragraphs. Chunks keep the document's own
paragraph numbers, which is what makes paragraph-level citations possible. Supported formats are
PDF, Word, Excel, PowerPoint, RTF, HTML, plain text, images and ZIP archives.

---

## Security and reliability

- **Isolated document processing.** OCR and file conversion run in a container with no network
  access, a read-only filesystem, no Linux capabilities and a non-root user
  ([decision 003](docs/decisions/003-deployable-doctools-container.md)).
- **Sandboxed parsing.** Every parse has time and memory limits. ZIP archives are capped on entry
  count, nesting depth and compression ratio.
- **Responsible fetching.** The HTTP client only contacts CRTC hosts and only uses HTTPS. It obeys
  robots.txt, rate-limits its requests and caps download sizes. It never bypasses bot protection
  ([client.py](backend/app/crtc/client.py)).
- **Authentication.** Google Sign-In tokens are verified on the server, sessions use HttpOnly
  cookies, and changes are protected against cross-site requests. Every query is limited to the
  signed-in user's data, and each user is rate-limited.
- **Continuous integration.** Every push to `main` and every pull request builds all images and runs 700+ backend tests. It also
  runs the OCR tests against real Tesseract and LibreOffice, and scans the images for known
  vulnerabilities with Trivy ([ci.yml](.github/workflows/ci.yml)).
- **Documented decisions.** Design choices, security reviews and specs are recorded in
  [docs/](docs/decisions/).

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4 |
| API | FastAPI (async), server-sent events, SQLAlchemy 2, Alembic |
| AI agent | LangChain `create_agent`, LangGraph with a Postgres checkpointer |
| Model | Google Gemini Flash, with ordered fallback models |
| Search | Postgres 16, pgvector (HNSW), full-text search (GIN), `bge-small-en-v1.5` embeddings |
| Documents | PyMuPDF, Office/RTF/HTML parsers, Tesseract OCR, LibreOffice |
| Observability | LangSmith traces, metadata and feedback |
| Operations | Docker Compose, supercronic, GitHub Actions, Trivy |

---

## Running locally

**You need:** Docker, a Google OAuth client ID, and a Google AI Studio API key (the free tier
works). A LangSmith API key is optional.

```bash
# 1. Configure
cp deploy/compose.env.example .env          # set POSTGRES_PASSWORD
cp backend/.env.example backend/.env        # set GOOGLE_API_KEY, GOOGLE_CLIENT_ID, SESSION_SECRET

# 2. Start everything
docker compose up -d --build

# 3. Open http://localhost:3000 and sign in with Google
```

<details>
<summary><b>Development setup, CLI and tests</b></summary>
<br/>

**Without containers** (the backend uses [uv](https://docs.astral.sh/uv/)):

```bash
docker compose up -d postgres
cd backend  && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload
cd frontend && cp .env.example .env.local && npm install && npm run dev
```

**Command-line tools:**

```bash
uv run python -m app.cli sync <notice-number>        # sync one case
uv run python -m app.cli report --case <notice>      # coverage report
uv run python -m app.cli refresh-all --scope active  # refresh all active cases
```

**Tests:**

```bash
cd backend  && uv run pytest && uv run ruff check .
cd frontend && npm run typecheck && npm run build
docker compose --profile test run --rm doctools-test uv run pytest tests/doctools
```

</details>

### Repository layout

```
backend/app/
  agent/      AI agent: prompt, tools, hybrid search, citation check, model fallback
  crtc/       CRTC client, robots.txt handling, case listing
  ingest/     file detection, parsers, sandbox, chunking, embeddings
  doctools/   OCR and conversion service (isolated container)
  routes/     API endpoints: auth, cases, chats, streaming messages, sync
  jobs/       scheduled refresh
frontend/     Next.js app
docs/         decision records, engineering plans, security reviews
```

---

## Status and next steps

- **Runs locally.** It is not hosted publicly.
- **Speed is limited by the free AI tier.** Gemini's free tier allows about 20 requests per model
  per day, and a question takes 4 to 12 model calls.
- **English only.** French filings are processed, but the prompts are written for English.
- **Next step: offline evaluation.** A LangSmith test set will score answer accuracy and citation
  quality across model and search settings ([PLAN.md](PLAN.md), phase 6).

<sub>CRTC proceedings and filings are public records. This project is not affiliated with or
endorsed by the CRTC.</sub>
