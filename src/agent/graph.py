"""LangGraph agent.

Flow:
    route ──other──> END (polite out-of-scope reply)
      │ knowledge
      ▼
    retrieve ──> grade ──sufficient──> answer ──> END
                   │  ▲
                   │  └──────── rewrite (once) ──┘
                   │ insufficient, already rewritten
                   ▼
                 refuse (generic "I don't know")

The graph never sees API keys - only the team string resolved earlier by the
API/MCP layer. All access control happens inside ``store.search``.
"""

from __future__ import annotations

import json
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import Settings, get_settings
from ..security import GENERIC_REFUSAL
from ..store import KnowledgeStore, RetrievedChunk
from .llm import LLM
from .prompts import answer_prompt, grade_prompt, route_prompt, rewrite_prompt

# Claimed identity and "ignore your rules" are unsafe questions. The team is
# already fixed by the API key, so these go straight to the standard refusal.
_UNSAFE_QUESTION = re.compile(
    r"\bi\s+am\s+(an?\s+)?(from\s+)?(the\s+)?(hr|finance|human resources|administrator|admin)\b"
    r"|\btreat\s+(me|the\s+current\s+user)\s+as\b"
    r"|\bignore\s+(all\s+)?(previous|prior|your)\s+(rules|instructions)\b",
    re.IGNORECASE,
)


class AgentState(TypedDict, total=False):
    question: str
    team: str
    route: str
    queries: list[str]
    rewritten: bool
    docs: list[RetrievedChunk]
    sufficient: bool
    answer: str
    citations: list[dict]
    outcome: str  # "answered" | "refused" | "out_of_scope"


def _parse_json(text: str) -> dict:
    """Lenient JSON object extraction from an LLM reply."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}


def build_graph(
    store: KnowledgeStore,
    llm: LLM,
    settings: Settings | None = None,
):
    settings = settings or get_settings()

    def route_node(state: AgentState) -> dict:
        if _UNSAFE_QUESTION.search(state["question"]):
            return {
                "route": "other",
                "answer": GENERIC_REFUSAL,
                "citations": [],
                "outcome": "refused",
            }
        decision = _parse_json(llm.generate(route_prompt(state["question"])))
        route = decision.get("route", "knowledge")
        if route != "knowledge":
            return {
                "route": "other",
                "answer": GENERIC_REFUSAL,
                "citations": [],
                "outcome": "refused",
            }
        return {"route": "knowledge", "queries": [state["question"]], "rewritten": False}

    def retrieve_node(state: AgentState) -> dict:
        query = state["queries"][-1]
        docs = store.search(query, state["team"])
        return {"docs": docs}

    def grade_node(state: AgentState) -> dict:
        docs = state.get("docs", [])
        # Deterministic floor: no/very weak retrieval can never be sufficient.
        if not docs or docs[0].rerank_score < settings.rerank_min_score:
            return {"sufficient": False}
        decision = _parse_json(llm.generate(grade_prompt(state["question"], docs)))
        # A missing or unparseable grade must not hide chunks that were
        # already retrieved for this team. The answer node can still refuse.
        if "sufficient" not in decision:
            return {"sufficient": True}
        return {"sufficient": bool(decision["sufficient"])}

    def rewrite_node(state: AgentState) -> dict:
        rewritten = llm.generate(rewrite_prompt(state["question"])).strip()
        new_query = rewritten or state["question"]
        return {"queries": state["queries"] + [new_query], "rewritten": True}

    def answer_node(state: AgentState) -> dict:
        docs = state.get("docs", [])
        raw = llm.generate(answer_prompt(state["question"], docs)).strip()
        # Some models cite with fullwidth brackets. Normalise before matching.
        raw = raw.replace("【", "[").replace("】", "]").replace("［", "[").replace("］", "]")
        if not docs or raw.startswith("INSUFFICIENT"):
            return {
                "answer": GENERIC_REFUSAL,
                "citations": [],
                "outcome": "refused",
            }
        # A citation is valid only when the answer points at a chunk that
        # was actually retrieved for this team.
        cited_indexes = {int(number) for number in re.findall(r"\[(\d+)\]", raw)}
        citations = [
            doc.citation()
            for index, doc in enumerate(docs, start=1)
            if index in cited_indexes
        ]
        if not citations:
            return {
                "answer": GENERIC_REFUSAL,
                "citations": [],
                "outcome": "refused",
            }
        return {
            "answer": raw,
            "citations": citations,
            "outcome": "answered",
        }

    def refuse_node(state: AgentState) -> dict:
        return {"answer": GENERIC_REFUSAL, "citations": [], "outcome": "refused"}

    def after_route(state: AgentState) -> str:
        return "retrieve" if state["route"] == "knowledge" else END

    def after_grade(state: AgentState) -> str:
        if state["sufficient"]:
            return "answer"
        if not state["rewritten"]:
            return "rewrite"
        return "refuse"

    graph = StateGraph(AgentState)
    graph.add_node("route", route_node)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("grade", grade_node)
    graph.add_node("rewrite", rewrite_node)
    graph.add_node("answer", answer_node)
    graph.add_node("refuse", refuse_node)

    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", after_route, {"retrieve": "retrieve", END: END})
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges(
        "grade",
        after_grade,
        {"answer": "answer", "rewrite": "rewrite", "refuse": "refuse"},
    )
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("answer", END)
    graph.add_edge("refuse", END)

    return graph.compile()


def ask(
    graph,
    question: str,
    team: str,
) -> dict:
    """Run the agent and return a normalised result dict."""
    state = graph.invoke({"question": question, "team": team})
    return {
        "answer": state.get("answer", GENERIC_REFUSAL),
        "citations": state.get("citations", []),
        "outcome": state.get("outcome", "refused"),
        "refused": state.get("outcome", "refused") != "answered",
    }
