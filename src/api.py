"""FastAPI application exposing POST /ask, POST /search and GET /sources.

Authentication: clients send their API key in the ``X-API-Key`` header or as
``Authorization: Bearer``. The server resolves the key to a team. The team is
never accepted from the request body.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .agent.graph import ask as run_agent
from .agent.graph import build_graph
from .agent.llm import get_llm
from .audit import get_audit_logger
from .config import Settings, get_settings
from .ingest import load_corpus
from .security import GENERIC_NOT_FOUND, key_fingerprint, resolve_team
from .store import KnowledgeStore

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
UNAUTHORIZED = {"detail": "Invalid API key"}


class AskRequest(BaseModel):
    question: str = Field(
        min_length=1,
        max_length=2000,
        examples=["How many days of annual leave do employees get?"],
    )


class AskResponse(BaseModel):
    answer: str
    citations: list[dict]
    outcome: str
    refused: bool


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000, examples=["salary bands"])
    top_k: int = Field(default=5, ge=1, le=10)


class SectionRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=200, examples=["hr-leave-policy"])
    section: str | None = Field(default=None, examples=["Annual Leave"])


# Shown as the Authorize button in Swagger UI. Either header is enough.
api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    scheme_name="ApiKey",
    description="Team key. Use hr_key, finance_key, or general_key.",
)
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerKey",
    description="The same team key, sent as Authorization: Bearer.",
)


class Caller(BaseModel):
    team: str
    key_id: str


logger = logging.getLogger(__name__)


def clean_question(value: str) -> str:
    return _CONTROL_CHARS.sub("", value).strip()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if settings.llm_provider == "gemini" and not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY is not set; answering with the offline stub model")
        settings = settings.model_copy(update={"llm_provider": "stub"})
    if settings.llm_provider == "groq" and not settings.groq_api_key:
        logger.warning("GROQ_API_KEY is not set; answering with the offline stub model")
        settings = settings.model_copy(update={"llm_provider": "stub"})
    store = KnowledgeStore(settings)
    llm = get_llm(settings)
    graph = build_graph(store, llm, settings)
    audit = get_audit_logger(settings.audit_log_path)
    hits: dict[str, deque[float]] = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if store.count() == 0:
            _, chunks, _ = load_corpus(settings)
            store.add_chunks(chunks)
        yield

    app = FastAPI(
        title="Secure Knowledge Assistant",
        version="1.0.0",
        lifespan=lifespan,
        description=(
            "Ask questions over company documents. Open this page, click Authorize, "
            "and enter a team key (hr_key, finance_key, or general_key). "
            "GET /health does not need a key."
        ),
    )

    def raw_key(
        x_api_key: str | None = Security(api_key_header),
        authorization: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    ) -> str | None:
        if x_api_key:
            return x_api_key
        if authorization is not None:
            return authorization.credentials
        return None

    def too_many(key_id: str) -> bool:
        now = time.monotonic()
        window = hits[key_id]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= settings.rate_limit_per_minute:
            return True
        window.append(now)
        return False

    def require_caller(
        request: Request,
        presented: str | None = Depends(raw_key),
    ) -> Caller:
        team = resolve_team(presented, settings)
        key_id = key_fingerprint(presented) if presented else ""
        if team is None:
            audit.log(
                event="auth",
                team="unauthenticated",
                tool=f"{request.method} {request.url.path}",
                query="",
                outcome="unauthorized",
                channel="api",
                key_id=key_id,
                key_fingerprint=key_id,
                latency_ms=0,
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=UNAUTHORIZED["detail"])
        if too_many(key_id):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded")
        return Caller(team=team, key_id=key_id)

    @app.get("/health", tags=["system"], summary="Health check")
    def health() -> dict:
        return {
            "status": "ok",
            "indexed_chunks": store.count(),
            "llm": settings.llm_provider,
        }

    @app.post("/ask", response_model=AskResponse, tags=["assistant"], summary="Answer a question")
    def ask_endpoint(request: AskRequest, caller: Caller = Depends(require_caller)) -> AskResponse:
        started = time.perf_counter()
        question = clean_question(request.question)
        result = run_agent(graph, question, caller.team)
        audit.log(
            event="ask",
            team=caller.team,
            channel="api",
            tool="POST /ask",
            query=question[:500],
            outcome=result["outcome"],
            doc_ids=sorted({c["doc_id"] for c in result["citations"]}),
            num_results=len(result["citations"]),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_id=caller.key_id,
            key_fingerprint=caller.key_id,
        )
        return AskResponse(**result)

    @app.post("/search", tags=["assistant"], summary="Search allowed documents")
    def search_endpoint(request: SearchRequest, caller: Caller = Depends(require_caller)) -> dict:
        started = time.perf_counter()
        query = clean_question(request.query)
        results = store.search(query, caller.team, top_k=request.top_k)
        audit.log(
            event="search",
            team=caller.team,
            channel="api",
            tool="POST /search",
            query=query[:500],
            outcome="ok" if results else "not_found",
            doc_ids=sorted({item.doc_id for item in results}),
            num_results=len(results),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_id=caller.key_id,
            key_fingerprint=caller.key_id,
        )
        if not results:
            return {"results": [], "message": GENERIC_NOT_FOUND}
        return {
            "results": [
                {**item.citation(), "score": round(item.rerank_score, 3), "snippet": item.snippet()}
                for item in results
            ]
        }

    @app.post("/section", tags=["assistant"], summary="Fetch one document section")
    def section_endpoint(request: SectionRequest, caller: Caller = Depends(require_caller)) -> dict:
        started = time.perf_counter()
        document = store.get_document(request.doc_id, caller.team)
        match = None
        if document is not None and request.section is None:
            match = document
        elif document is not None and request.section is not None:
            wanted = request.section.strip().lower()
            match = next(
                (item for item in document["sections"] if item["section"].lower() == wanted),
                None,
            )
        audit.log(
            event="section",
            team=caller.team,
            channel="api",
            tool="POST /section",
            query=f"{request.doc_id}::{request.section or '*'}"[:500],
            outcome="ok" if match else "not_found",
            doc_ids=[request.doc_id] if match else [],
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_id=caller.key_id,
            key_fingerprint=caller.key_id,
        )
        if not match:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GENERIC_NOT_FOUND)
        return match

    @app.get("/sources", tags=["assistant"], summary="List documents the caller may see")
    def sources_endpoint(caller: Caller = Depends(require_caller)) -> dict:
        started = time.perf_counter()
        docs = store.list_sources(caller.team)
        audit.log(
            event="sources",
            team=caller.team,
            channel="api",
            tool="GET /sources",
            outcome="ok",
            doc_ids=[doc["doc_id"] for doc in docs],
            num_results=len(docs),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_id=caller.key_id,
            key_fingerprint=caller.key_id,
        )
        return {"sources": docs}

    return app
