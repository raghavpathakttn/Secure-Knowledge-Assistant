"""Spec checks: hashed keys, revocation, general team, chapter chunks, answer key."""

from __future__ import annotations

import json
from pathlib import Path

from src.auth import KeyStore, hash_key
from src.config import Settings
from src.ingest import load_corpus
from src.security import GENERIC_NOT_FOUND, resolve_team


def _settings(monkeypatch, tmp_path, **env: str) -> Settings:
    monkeypatch.setenv(
        "SKA_API_KEYS",
        json.dumps({"hr_key": "hr", "finance_key": "finance", "general_key": "general"}),
    )
    monkeypatch.setenv("SKA_KEY_PEPPER", "test-pepper")
    monkeypatch.setenv("SKA_CHUNK_MODE", env.get("SKA_CHUNK_MODE", "subsection"))
    return Settings(
        docs_dir=Path("sample_docs"),
        revoked_keys_path=tmp_path / "revoked.json",
        chroma_dir=tmp_path / "chroma",
        audit_log_path=tmp_path / "audit.jsonl",
        llm_provider="stub",
    )


def test_keys_are_hashed_and_revocable(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    assert resolve_team("hr_key", settings) == "hr"
    assert resolve_team("general_key", settings) == "general"
    assert resolve_team("missing", settings) is None
    KeyStore(settings).revoke("finance_key")
    stored = (tmp_path / "revoked.json").read_text(encoding="utf-8")
    assert "finance_key" not in stored
    assert hash_key("finance_key", "test-pepper") in stored
    assert resolve_team("finance_key", settings) is None
    assert resolve_team("hr_key", settings) == "hr"


def test_general_team_cannot_see_hr_or_finance(store):
    from src.security import allowed_doc_teams

    assert allowed_doc_teams("general") == ["general", "all"]
    results = store.search("salary bands annual leave meal allowance", "general", top_k=10)
    assert results
    assert all(item.team == "all" for item in results)
    assert store.get_document("hr-salary-bands", "general") is None
    assert store.get_document("does-not-exist", "general") is None


def test_restricted_and_missing_sections_match(store):
    assert store.get_document("hr-salary-bands", "finance") is None
    assert store.get_document("not-a-real-doc", "finance") is None
    assert GENERIC_NOT_FOUND


def test_chapter_mode_merges_handbook_subsections(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path, SKA_CHUNK_MODE="chapter")
    _, chunks, _ = load_corpus(settings)
    handbook = [chunk for chunk in chunks if chunk.meta.doc_id == "all-employee-handbook"]
    assert handbook
    assert all(not chunk.section.startswith("5.3") for chunk in handbook)
    assert any(chunk.section.startswith("5.") for chunk in handbook)


def test_answer_key_is_not_indexed(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "test_questions_all.md").write_text(
        "---\ntitle: Answer Key\ndoc_id: answer-key\nteam: all\ndate: 2026-01-01\nversion: 1\nstatus: current\n---\n\n## Secret\n\n90,000 to 130,000 must not be indexed from the key.\n",
        encoding="utf-8",
    )
    settings.docs_dir = docs
    metas, chunks, _ = load_corpus(settings)
    assert metas == []
    assert chunks == []
