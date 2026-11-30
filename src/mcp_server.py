"""MCP server exposing the knowledge base to Claude and other MCP clients.

Tools:
    search_knowledge      - semantic search over sections the caller may see
    get_document_section  - fetch one section (or the section list) of a document
    list_sources          - list documents visible to the caller

The caller's team is resolved from the API key in the ``SKA_API_KEY``
environment variable at server start (Claude Desktop launches one server
process per user, so the key identifies the user). The team is never taken
from tool arguments or from the question text.
"""

from __future__ import annotations

import os
import time

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .audit import get_audit_logger
from .config import Settings, get_settings
from .security import GENERIC_NOT_FOUND, key_fingerprint, resolve_team
from .store import KnowledgeStore


def create_server(
    settings: Settings | None = None,
    store: KnowledgeStore | None = None,
) -> MCPServer:
    settings = settings or get_settings()
    audit = get_audit_logger(settings.audit_log_path)

    api_key = os.environ.get("SKA_API_KEY", "")
    team = resolve_team(api_key, settings)
    if team is None:
        raise RuntimeError(
            "MCP server requires a valid SKA_API_KEY environment variable "
            "(the key determines the caller's team)."
        )
    fingerprint = key_fingerprint(api_key)
    store = store or KnowledgeStore(settings)

    mcp = MCPServer("secure-knowledge-assistant")

    @mcp.tool()
    def search_knowledge(query: str, top_k: int = 5) -> list[dict]:
        """Search company knowledge base sections visible to your team.

        Returns matching sections with citations (doc_id, title, section,
        version, date) and a snippet. Empty list means nothing relevant was
        found in documents you are allowed to see.
        """
        started = time.perf_counter()
        top_k = max(1, min(int(top_k), 10))
        results = store.search(query, team, top_k=top_k)
        audit.log(
            event="mcp_tool",
            team=team,
            tool="search_knowledge",
            query=query[:500],
            outcome="ok" if results else "no_results",
            doc_ids=sorted({r.doc_id for r in results}),
            num_results=len(results),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_fingerprint=fingerprint,
        )
        return [
            {
                **r.citation(),
                "rerank_score": round(r.rerank_score, 3),
                "snippet": r.snippet(),
            }
            for r in results
        ]

    @mcp.tool()
    def get_document_section(doc_id: str, section: str | None = None) -> dict:
        """Fetch one section of a document (or its section list if omitted).

        Raises a generic "not found" error both when the document does not
        exist and when your team is not allowed to see it, so the existence
        of restricted documents is never revealed.
        """
        started = time.perf_counter()
        document = store.get_document(doc_id, team)
        outcome = "ok"
        payload: dict
        if document is None:
            outcome = "not_found"
            payload = {"error": GENERIC_NOT_FOUND}
        elif section is None:
            payload = {
                "doc_id": document["doc_id"],
                "title": document["title"],
                "date": document["date"],
                "version": document["version"],
                "sections": [item["section"] for item in document["sections"]],
            }
        else:
            wanted = section.strip().lower()
            match = next(
                (item for item in document["sections"] if item["section"].lower() == wanted),
                None,
            )
            if match is None:
                outcome = "not_found"
                payload = {"error": GENERIC_NOT_FOUND}
            else:
                payload = {
                    "doc_id": document["doc_id"],
                    "title": document["title"],
                    "date": document["date"],
                    "version": document["version"],
                    "section": match["section"],
                    "text": match["text"],
                }
        audit.log(
            event="mcp_tool",
            team=team,
            tool="get_document_section",
            query=f"{doc_id}::{section or '*'}",
            outcome=outcome,
            doc_ids=[doc_id] if outcome == "ok" else [],
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_fingerprint=fingerprint,
        )
        if outcome == "not_found":
            # ToolError text is what the client sees. The same message is used
            # for a missing document and a document this team cannot read.
            raise ToolError(GENERIC_NOT_FOUND)
        return payload

    @mcp.tool()
    def list_sources() -> list[dict]:
        """List the documents (metadata only) your team is allowed to see."""
        started = time.perf_counter()
        docs = store.list_sources(team)
        audit.log(
            event="mcp_tool",
            team=team,
            tool="list_sources",
            outcome="ok",
            doc_ids=[doc["doc_id"] for doc in docs],
            num_results=len(docs),
            latency_ms=int((time.perf_counter() - started) * 1000),
            key_fingerprint=fingerprint,
        )
        return docs

    return mcp


def main() -> None:
    create_server().run()  # stdio transport (Claude Desktop default)


if __name__ == "__main__":
    main()
