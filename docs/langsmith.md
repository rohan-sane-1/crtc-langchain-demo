# LangSmith: how to see how the Copilot performs and where it gets its information

Tracing is on when `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` are set in `backend/.env`
(`app/main.py` exports `.env` to the process environment at startup). Traces go to the agent
`LANGSMITH_AGENT_ID` (`langchain-rag-rca`) in environment `LANGSMITH_AGENT_ENVIRONMENT` (`local`),
via `LANGSMITH_ENDPOINT` (`https://api.smith.langchain.com`). Don't also set `LANGSMITH_PROJECT`.

## What one chat turn looks like

Every message (and the automatic "check the knowledge base" turn when a chat opens) is one root
trace named **`crtc_chat_turn`**:

```
crtc_chat_turn
└─ crtc_copilot (the Deep Agent)
   ├─ model call (Gemini)
   ├─ check_kb_status ─ check_case_missing_documents ─ records.list_record_documents
   ├─ refresh_knowledge_base ─ sync_case_knowledge_base      (only when something is missing)
   ├─ search_case_documents ─ retrieval.hybrid_search          (run type: retriever)
   └─ model call (final answer)
```

**Where the answer's information came from:** open the `retrieval.hybrid_search` span. Its output
lists the exact chunks returned (`page_content`, plus `doc_title`, paragraph range, filer and URL
in metadata). The root run's outputs also hold `sources`, the full citation registry for the turn.

## Metadata and tags on every root run

| Field | Meaning |
|---|---|
| `user_hash` | first 12 hex chars of SHA-256(user id). Pseudonymous; never the email |
| `chat_id` | chat = LangGraph thread id |
| `case_id`, `notice_number` | the CRTC proceeding this chat is about |
| `app_version`, `model` | code version and Gemini model id used |
| `turn_kind` | `open` (automatic coverage check) or `question` |
| tags | `chat`, `case:<notice number>` |

## Feedback attached to each root run

| Key | Source |
|---|---|
| `citation_valid` | 1 = every body paragraph cites passages retrieved in that turn; 0 = validation failed even after one repair attempt |
| `n_citations` | number of distinct sources cited |
| `user_score` | thumbs up (1) / down (0) from the chat UI |

## Useful filters (Runs view)

* all chat turns: `has(tags, "chat")` (add `eq(is_root, true)`)
* one case: `has(tags, "case:202604032")`
* answers that failed citation checks: Feedback `citation_valid` = 0
* thumbs-down answers: Feedback `user_score` = 0
* tool failures: filter run type = Tool, status = error (or `eq(error, true)`)
* slow turns: sort root runs by Latency; compare per-span latency (retriever vs. model vs. sync)
* the scheduled job: name = `scheduled_kb_refresh`

## Scheduled refresh

`python -m app.cli refresh-all [--scope chatted|all]` (or `REFRESH_CRON_ENABLED=true` for the
in-process scheduler) checks each chatted-about case against the live CRTC record and re-syncs
only the ones with something missing. Each run is traced as `scheduled_kb_refresh`.

## Per-document outcomes (`ingest_document`)

Every document a sync works on gets one `ingest_document` span under `sync_case_knowledge_base`
(`app/ingest/trace.py`), posted once its outcome is stored. Inputs: title, filer, kind, URL,
`previous_status`. Outputs: `status`, `reason_code`, `reason`, OCR pages/confidence, segments;
for a ZIP, its members' status counts and the ones not embedded (with reason codes). No document
text is sent. Turn it off with `KB_TRACE_DOCUMENTS=false`.

| Tag | Meaning |
|---|---|
| `document` | every per-document span |
| `doc_status:<status>` | `embedded`, `failed`, `skipped`, `blocked`, `pending` |
| `reason:<code>` | why it is not embedded (`ocr_empty`, `fetch_blocked`, `unsupported_type`, ...) |
| `changed` | status differs from before this sync (metadata `status_change`, e.g. `failed->embedded`) |
| `members_incomplete` | a ZIP with at least one member not embedded |
| `case:<notice>` | the case |

`failed` documents are errored runs; blocked and skipped ones are not.

Filters:

* what the last cron run did, document by document: open a `scheduled_kb_refresh` trace
* every failure: `and(has(tags, "document"), eq(error, true))`
* one failure reason across all cases: `has(tags, "reason:ocr_empty")`
* what changed (newly embedded, newly failed): `has(tags, "changed")`, group by metadata `status_change`
* blocked by the CRTC: `has(tags, "doc_status:blocked")`

The database stays the source of truth for the current state (`python -m app.cli report --details`);
LangSmith shows what each run did and when.

## Volume

LangSmith counts traces (root runs); child spans don't add traces. A chat turn, a manual sync or a
cron run is one trace. Per-document spans make a large first sync's trace bigger (one span per
document, members listed inside their ZIP's span) but don't change the trace count. Download,
parse and OCR internals within a document are still not traced.
