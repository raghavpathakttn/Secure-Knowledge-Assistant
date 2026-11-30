"""Shared fixtures: a real ingested index in a temp dir, running fully offline.

Embedding/reranker models are cached in ./data/models (default cache dir) so
they are downloaded once and shared between test runs, Docker builds and the
app itself.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.agent.graph import build_graph
from src.agent.llm import StubLLM
from src.config import Settings
from src.ingest import load_corpus
from src.store import KnowledgeStore


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    base = tmp_path_factory.mktemp("ska")
    return Settings(
        docs_dir=Path("sample_docs"),
        chroma_dir=base / "chroma",
        model_cache_dir=Path("data/models"),
        audit_log_path=base / "logs" / "audit.jsonl",
        llm_provider="stub",
    )


@pytest.fixture(scope="session")
def store(settings) -> KnowledgeStore:
    store = KnowledgeStore(settings)
    if store.count() == 0:
        _, chunks, _ = load_corpus(settings)
        store.add_chunks(chunks)
    return store


@pytest.fixture(scope="session")
def graph(store, settings):
    return build_graph(store, StubLLM(), settings)


@pytest.fixture(scope="session")
def api_client(settings, store):
    from fastapi.testclient import TestClient

    from src.api import create_app

    with TestClient(create_app(settings)) as client:
        yield client
