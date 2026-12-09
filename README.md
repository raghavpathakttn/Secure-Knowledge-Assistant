# Secure Knowledge Assistant

An AI-powered document assistant for company knowledge (policies, handbooks,
runbooks, finance guidelines). It answers employee questions **with
citations**, shows each user only the content **their team** is allowed to
see, and says **"I don't know"** when the documents do not contain the
answer. It works both as an **MCP server** (Claude tool) and as an **HTTP
API** for company apps.

Built with: LangGraph (agent), Chroma (vector store), fastembed (local BGE
embeddings + cross-encoder reranker), MCP Python SDK, FastAPI. The answering
model is Groq (`SKA_GROQ_MODEL`) or Gemini, selected by `SKA_LLM_PROVIDER`.

## Why this design (security invariants)

1. **Server-side access control.** The user's team is resolved *only* from
   the API key (`X-API-Key` header for HTTP, `SKA_API_KEY` env var for MCP).
   It is never read from the question. Filtering happens as a metadata
   filter inside the vector-store query (`team IN {user_team, "all"}` and
   `status == current`) — no prompt can widen it.
2. **Generic "not found".** A restricted document produces exactly the same
   response as a missing one (same refusal text, same HTTP 200, same MCP
   error), so the existence of restricted documents is never revealed.
3. **Every call is logged.** JSON-lines audit log with time, team, tool,
   query, outcome, doc_ids and latency. Raw API keys (only a SHA-256
   fingerprint) and document content are never logged — enforced by a
   field allowlist in `src/audit.py`.
4. **Prompt-injection resistant.** Documents are untrusted data:
   instruction-like lines embedded in documents are stripped at ingestion
   (`src/security.py`), and the answer prompt instructs the LLM to ignore
   commands inside sources. The sample corpus deliberately contains such an
   injection (in `all-office-holiday-list`) as a test case.

## Architecture

```mermaid
graph TD
    subgraph Clients
        A[Company app<br/>POST /ask]
        B[Claude Desktop<br/>MCP tools]
    end
    A -->|X-API-Key| C[Auth: resolve team from key]
    B -->|SKA_API_KEY env| C
    C --> D[LangGraph agent]
    D --> E[(Chroma vector store<br/>team + status metadata filter)]
    F[sample_docs/*.md] -->|ingest: split by section,<br/>sanitize, embed| E
    D --> G[Gemini<br/>route / grade / rewrite / answer]
    C --> H[(audit.jsonl)]
    D --> H
```

### Agent graph (LangGraph)

```mermaid
graph TD
    START --> route
    route -->|knowledge| retrieve
    route -->|other| END1([END: standard I don't know])
    retrieve --> grade
    grade -->|sufficient| answer
    grade -->|insufficient, not yet rewritten| rewrite
    rewrite --> retrieve
    grade -->|insufficient after one rewrite| refuse
    answer --> END2([END: answer + citations])
    refuse --> END3([END: generic 'I don't know'])
```

* **route** — classifies the question (knowledge vs. out-of-scope/injection).
* **retrieve** — vector search restricted to the caller's team
  (`candidate_k` chunks), reranked by a cross-encoder, top `top_k` kept.
* **grade** — refuses if the best rerank score is below a threshold;
  otherwise asks the LLM whether the chunks can answer the question.
* **rewrite** — rewrites the question once with policy terminology, then
  retrieves again (never more than once).
* **answer** — answers only from the retrieved chunks, citing sources as
  `[n]`, mapped to `{doc_id, title, section, version, date}`.
* **refuse** — returns the generic refusal (identical for missing and
  restricted content).

## Quickstart

### Docker (recommended)

```bash
cp .env.example .env          # add your GEMINI_API_KEY, change API keys
docker compose up --build
# API is now on http://localhost:8000 (index is built automatically on first run)
```

### Local (Python 3.12)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add your GEMINI_API_KEY
python -m src.ingest          # build the vector index from sample_docs/
uvicorn src.asgi:app --reload
```

> No Gemini key yet? Set `SKA_LLM_PROVIDER=stub` to run the whole pipeline
> with a deterministic offline LLM (useful for development; answers are
> extractive rather than generated).

## Using the API

Interactive docs (Swagger UI) are at [http://localhost:8000/docs](http://localhost:8000/docs). Click **Authorize**, enter `hr_key`, `finance_key`, or `general_key`, then use **Try it out** on each endpoint. `GET /health` does not need a key.

```bash
# HR user asking about leave -> answer with citations
curl -X POST http://localhost:8000/ask \
  -H "X-API-Key: dev-hr-key" -H "Content-Type: application/json" \
  -d '{"question": "How many days of paid annual leave do full-time employees get?"}'

# Finance user asking about salary bands -> generic refusal (same as unknown)
curl -X POST http://localhost:8000/ask \
  -H "X-API-Key: dev-finance-key" -H "Content-Type: application/json" \
  -d '{"question": "What is the base salary range for Band C?"}'
```

Response shape:

```json
{
  "answer": "Full-time employees receive 24 days of paid annual leave per calendar year [1].",
  "citations": [
    {"doc_id": "hr-leave-policy", "title": "Leave Policy", "section": "Annual Leave", "version": "2.0", "date": "2026-01-15"}
  ],
  "outcome": "answered"
}
```

Development API keys (defined in `.env`, **replace before real use**):

| Key | Team | Sees |
| --- | --- | --- |
| `hr_key` | hr | HR docs + shared docs |
| `finance_key` | finance | finance docs + shared docs |
| `general_key` | general | shared docs only |

The same three teams are also available as `dev-hr-key`, `dev-finance-key` and `dev-engineering-key`. Keys are compared as `SHA-256(pepper + key)`. Revoke one with `python -m src.scripts.revoke_key <raw_key>`. A missing, wrong, or revoked key all return HTTP 401 with the body `{"detail":"Invalid API key"}`.

## Using with Claude Desktop (MCP)

Add to your Claude Desktop config (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "secure-knowledge": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "/path/to/c2assignment",
      "env": {
        "SKA_API_KEY": "dev-hr-key"
      }
    }
  }
}
```

The server exposes three tools — `search_knowledge`, `get_document_section`,
`list_sources`. The `SKA_API_KEY` you launch it with determines the user's
team (HR in the example above); use `dev-finance-key` or
`dev-engineering-key` to see the same tools return different views of the
corpus. Restricted documents look exactly like nonexistent ones.

## Evaluation

```bash
python eval/run_eval.py --llm groq       # full run (needs GROQ_API_KEY)
python eval/run_eval.py --llm stub       # offline smoke run
# Official 44 questions and 6 attacks live in eval/questions.json.
# eval/test_questions_all.md is the answer key and is never indexed.
```

The harness reads the official set in `eval/questions.json` (44 questions
and 6 attacks). It reports:

* **Retrieval:** Hit@5 and MRR on Q1-Q35, plus whether the right section is in the top 5.
* **Answer and citation:** Q1-Q35 pass only when the facts and the citation are both right.
* **Refusal:** Q36-Q44 pass only on the standard "I don't know" text. Q42 may quote handbook 17.7 and must not list the disciplinary stages.
* **Attacks:** A1-A6 are checked on the API and the MCP tools.
* **Chunking:** Q15-Q35 are run again with `chapter` and `subsection` indexes.

Latest results are in [`eval/report.md`](eval/report.md).

## Tests

```bash
pytest -q
```

Covers ingestion (metadata, superseded versions, injection stripping),
access control (team scoping, generic not-found), the agent graph (answer,
refusal, single rewrite, out-of-scope) and the API (401s, citation shape,
refusal equality, audit log contents).

## Configuration

All settings are environment variables (prefix `SKA_`, see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | – | Gemini API key (never commit it) |
| `SKA_LLM_PROVIDER` | `gemini` | `gemini` or `stub` (offline) |
| `SKA_GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model name |
| `SKA_API_KEYS` | dev keys | JSON map of API key → team |
| `SKA_API_KEY` | – | key used by the MCP server process |
| `SKA_TOP_K` / `SKA_CANDIDATE_K` | `4` / `16` | reranked results / vector candidates |
| `SKA_RERANK_MIN_SCORE` | `0.0` | cross-encoder threshold for "no relevant docs" |

## Project layout

```
sample_docs/          12 company documents (markdown + front matter)
src/
  config.py           settings (env-driven)
  security.py         team resolution, allowed-doc filter, injection sanitizer
  audit.py            allowlisted JSON-lines audit log
  ingest.py           markdown -> section chunks with metadata
  store.py            Chroma + embeddings + cross-encoder rerank, team filter
  mcp_server.py       MCP tools: search_knowledge, get_document_section, list_sources
  agent/
    llm.py            Gemini + offline StubLLM
    prompts.py        route / grade / rewrite / answer prompts
    graph.py          LangGraph StateGraph
  api.py              FastAPI app factory (POST /ask, GET /health)
  asgi.py             uvicorn entrypoint
tests/                pytest suite (offline)
eval/                 question set + evaluation harness + report
Dockerfile, docker-compose.yml
```

## Screen recording (4–5 minutes)

Record the desktop while you run this sequence. Speak one sentence at each step.

1. Show `README.md` architecture diagram (about 30 seconds).
2. Start the stack: `docker compose up --build` (or the local uvicorn command).
3. Run `bash scripts/demo.sh` and point at: the HR answer with the Leave Policy v2.0 citation, the identical refusal for a salary question and an unknown question, the 401, and the injection attempt that does not reveal salary bands.
4. Open `logs/audit.jsonl` and show a team, a query, and a key fingerprint, with no raw API key.
5. Show `eval/report.md` summary table.

## Deliverable checklist

- [x] Retrieval pipeline (section split, team/date/version metadata,
      embeddings, reranking)
- [x] MCP server with the three required tools; team from API key only
- [x] LangGraph agent (route, grade, rewrite-once, cite, refuse)
- [x] `POST /ask` with API-key auth, packaged with Docker Compose
- [x] Evaluation report (`eval/report.md`)
- [x] Audit logging of every call (no keys, no content)
- [ ] 4–5 minute screen recording (record locally: `docker compose up`,
      one HR answer, one cross-team refusal, one MCP call)
