"""LLM providers for the agent.

``GeminiLLM`` calls the Gemini API (key from GEMINI_API_KEY / SKA_GEMINI_API_KEY
environment variables). ``StubLLM`` is a deterministic offline replacement used
by tests and for smoke-running the pipeline without an API key.
"""

from __future__ import annotations

import re
from typing import Protocol

from ..config import Settings, get_settings


class LLM(Protocol):
    def generate(self, prompt: str) -> str: ...


class GeminiLLM:
    def __init__(self, settings: Settings | None = None):
        settings = settings or get_settings()
        if not settings.gemini_api_key:
            raise RuntimeError(
                "Gemini API key missing. Set GEMINI_API_KEY in the environment "
                "or .env (never hardcode it)."
            )
        from google import genai

        self._client = genai.Client(api_key=settings.gemini_api_key)
        self._model = settings.gemini_model

    def generate(self, prompt: str) -> str:
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config={"temperature": 0.0},
        )
        return response.text or ""


class StubLLM:
    """Deterministic LLM for offline development and tests.

    Behaviour is driven by the ``TASK: <name>`` marker that every prompt in
    this project starts with:

    * route    -> always "knowledge"
    * grade    -> sufficient when sources were provided
    * rewrite  -> echoes the question with a clarifying suffix
    * answer   -> extractive summary of source [1] with a citation marker,
                  or INSUFFICIENT when no sources were provided
    """

    def generate(self, prompt: str) -> str:
        task_match = re.search(r"^TASK:\s*(\w+)", prompt, re.MULTILINE)
        task = task_match.group(1) if task_match else ""

        if task == "route":
            return '{"route": "knowledge"}'
        if task == "grade":
            return (
                '{"sufficient": false}'
                if "SOURCES_COUNT: 0" in prompt
                else '{"sufficient": true}'
            )
        if task == "rewrite":
            question = self._extract(prompt, "QUESTION:")
            return f"{question} (policy details)"
        if task == "answer":
            if "SOURCES_COUNT: 0" in prompt:
                return "INSUFFICIENT"
            source = self._extract_source_block(prompt)
            if source is None:
                return "INSUFFICIENT"
            excerpt = " ".join(source.split())[:300]
            return f"Based on the retrieved documents: {excerpt} [1]"
        return "INSUFFICIENT"

    @staticmethod
    def _extract(prompt: str, marker: str) -> str:
        for line in prompt.splitlines():
            if line.startswith(marker):
                return line[len(marker) :].strip()
        return ""

    @staticmethod
    def _extract_source_block(prompt: str) -> str | None:
        # Match the formatted source header, not incidental "[1]" markers in
        # the prompt instructions.
        match = re.search(
            r"\[1\] doc_id=[^\n]*\n(.*?)(?=\n\[\d+\] doc_id=|\Z)",
            prompt,
            re.DOTALL,
        )
        return match.group(1).strip() if match else None


def get_llm(settings: Settings | None = None) -> LLM:
    settings = settings or get_settings()
    if settings.llm_provider == "stub":
        return StubLLM()
    return GeminiLLM(settings)
