"""Central configuration.

All settings come from environment variables (prefix ``SKA_``) with safe
defaults for local development. Secrets (API keys for clients, the Gemini
API key) are only ever read from the environment - never hardcoded.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Development placeholder keys. These are NOT credentials - they exist so a
# fresh clone works out of the box. Real deployments must override SKA_API_KEYS.
DEFAULT_API_KEYS = {
    "hr_key": "hr",
    "finance_key": "finance",
    "general_key": "general",
    # Older demo names, kept so existing tests and notes still work.
    "dev-hr-key": "hr",
    "dev-finance-key": "finance",
    "dev-engineering-key": "engineering",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SKA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths
    docs_dir: Path = Path("sample_docs")
    data_dir: Path = Path("data")
    chroma_dir: Path = Path("data/chroma")
    model_cache_dir: Path = Path("data/models")
    audit_log_path: Path = Path("logs/audit.jsonl")
    revoked_keys_path: Path = Path("data/revoked_keys.json")
    key_pepper: str = "ska-dev-pepper-change-me"

    # Retrieval
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"
    candidate_k: int = 16  # vectors fetched before reranking
    top_k: int = 5  # chunks kept after reranking
    chunk_max_chars: int = 1600
    # chapter: handbook ## sections. subsection: handbook ### sections.
    chunk_mode: str = "subsection"
    rate_limit_per_minute: int = 60
    # Cross-encoder logit threshold: a top result below this is treated as
    # "nothing relevant" by the grading node.
    rerank_min_score: float = 0.0

    # LLM
    llm_provider: str = "gemini"  # "gemini", "groq", or "stub"
    gemini_model: str = "gemini-2.5-flash"
    gemini_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SKA_GEMINI_API_KEY", "GEMINI_API_KEY"),
    )
    groq_model: str = "openai/gpt-oss-20b"
    groq_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SKA_GROQ_API_KEY", "GROQ_API_KEY"),
    )

    # Client authentication: JSON object mapping API key -> team.
    api_keys: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_API_KEYS))

    @field_validator("api_keys", mode="before")
    @classmethod
    def _parse_api_keys(cls, value: Any) -> Any:
        if isinstance(value, str):
            return json.loads(value)
        return value

    @field_validator("llm_provider")
    @classmethod
    def _check_llm_provider(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"gemini", "groq", "stub"}:
            raise ValueError("SKA_LLM_PROVIDER must be 'gemini', 'groq', or 'stub'")
        return value

    @field_validator("chunk_mode")
    @classmethod
    def _check_chunk_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"chapter", "subsection"}:
            raise ValueError("SKA_CHUNK_MODE must be 'chapter' or 'subsection'")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
