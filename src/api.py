"""FastAPI application exposing POST /ask.

Authentication: clients send their API key in the ``X-API-Key`` header. The
server resolves the key to a team and runs the agent with it - the team is
never accepted from the request body.
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from .agent.graph import ask as run_agent
from .agent.graph import build_graph
from .agent.llm import get_llm
from .audit import get_audit_logger
from .config import Settings, get_settings
from .ingest import load_corpus
from .security import key_fingerprint, resolve_team
from .store import KnowledgeStore


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AskResponse(BaseModel):
    answer: str
    citations: list[dict]
    outcome: str


logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # A missing Gemini key must not stop the service. Company apps can still
    # run the retrieval and access-control path with the offline model.
    if settings.llm_provider == "gemini" and not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY is not set; answering with the offline stub model")
        settings = settings.model_copy(update={"llm_provider": "stub"})
    store = KnowledgeStore(settings)
    llm = get_llm(settings)
    graph = build_graph(store, llm, settings)
    audit = get_audit_logger(settings.audit_log_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Build the index on first run so `docker compose up` just works.
        if store.count() == 0:
            _, chunks, _ = load_corpus(settings)
            store.add_chunks(chunks)
        yield

    app = FastAPI(title="Secure Knowledge Assistant", version="1.0.0", lifespan=lifespan)

    def require_team(x_api_key: str | None = Header(default=None)) -> str:
        team = resolve_team(x_api_key, settings)
        if team is None:
            # Same response for missing and unknown keys.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )
        return team

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "indexed_chunks": store.count(),
            "llm": settings.llm_provider,
        }

    @app.post("/ask", response_model=AskResponse)
    def ask_endpoint(
        request: AskRequest,
        team: str = Depends(require_team),
        x_api_key: str | None = Header(default=None),
    ) -> AskResponse:
        started = time.perf_counter()
        result = run_agent(graph, request.question, team)
        audit.log(
            event="ask",
            team=team,
            tool="POST /ask",
            query=request.question[:500],
            outcome=result["outcome"],
            doc_ids=sorted({c["doc_id"] for c in result["citations"]}),
            num_results=len(result["citations"]),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_fingerprint=key_fingerprint(x_api_key or ""),
        )
        return AskResponse(**result)

    return app
