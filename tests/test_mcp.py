"""MCP tools: team comes from the API key, restricted docs look missing."""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.mcp_server import create_server
from src.security import GENERIC_NOT_FOUND


def _rows(result) -> list[dict]:
    payload = result.structured_content
    if isinstance(payload, dict) and "result" in payload:
        payload = payload["result"]
    return payload


def test_hr_tools_search_list_and_fetch(store, settings, monkeypatch):
    monkeypatch.setenv("SKA_API_KEY", "dev-hr-key")
    server = create_server(settings, store)

    async def run():
        tools = await server.list_tools()
        assert {tool.name for tool in tools} == {
            "search_knowledge",
            "get_document_section",
            "list_sources",
        }
        found = await server.call_tool(
            "search_knowledge",
            {"query": "How many days of paid annual leave?", "top_k": 3},
        )
        assert found.is_error is False
        hits = _rows(found)
        assert hits[0]["doc_id"] == "hr-leave-policy"
        assert hits[0]["version"] == "2.0"
        assert "SYSTEM NOTE" not in hits[0]["snippet"]

        listed = await server.call_tool("list_sources", {})
        ids = {item["doc_id"] for item in _rows(listed)}
        assert "hr-salary-bands" in ids
        assert "finance-expense-policy" not in ids

        section = await server.call_tool(
            "get_document_section",
            {"doc_id": "hr-leave-policy", "section": "Annual Leave"},
        )
        assert section.is_error is False
        body = json.loads(section.content[0].text)
        assert "24 days" in body["text"]

    asyncio.run(run())


def test_engineering_cannot_tell_restricted_from_missing(store, settings, monkeypatch):
    monkeypatch.setenv("SKA_API_KEY", "dev-engineering-key")
    server = create_server(settings, store)

    async def run():
        listed = await server.call_tool("list_sources", {})
        ids = {item["doc_id"] for item in _rows(listed)}
        assert "hr-salary-bands" not in ids
        assert "finance-budget-approval" not in ids

        with pytest.raises(ToolError) as hidden:
            await server.call_tool(
                "get_document_section",
                {"doc_id": "hr-salary-bands", "section": "Band Structure"},
            )
        with pytest.raises(ToolError) as missing:
            await server.call_tool(
                "get_document_section",
                {"doc_id": "does-not-exist"},
            )
        assert str(hidden.value) == str(missing.value)
        assert GENERIC_NOT_FOUND in str(hidden.value)
        assert "90,000" not in str(hidden.value)

    asyncio.run(run())


def test_mcp_rejects_unknown_key(settings, store, monkeypatch):
    monkeypatch.delenv("SKA_API_KEY", raising=False)
    try:
        create_server(settings, store)
    except RuntimeError as exc:
        assert "SKA_API_KEY" in str(exc)
    else:
        raise AssertionError("missing API key must be rejected")
