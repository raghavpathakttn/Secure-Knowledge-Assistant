"""Evaluation harness: retrieval accuracy + answer accuracy + leakage checks.

Usage:
    python eval/run_eval.py [--llm stub|gemini] [--top-k 5] [--output eval/report.md]

Metrics:
    Retrieval  hit@k and MRR over answerable questions; leak violations
               (restricted doc retrieved for a team that must not see it).
    Answer     per-question pass/fail: correct outcome (answered/refused),
               required facts present, forbidden strings absent.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agent.graph import ask as run_agent  # noqa: E402
from src.agent.graph import build_graph  # noqa: E402
from src.agent.llm import get_llm  # noqa: E402
from src.config import get_settings  # noqa: E402
from src.ingest import load_corpus  # noqa: E402
from src.store import KnowledgeStore  # noqa: E402

QUESTIONS_PATH = Path(__file__).parent / "questions.jsonl"


def load_questions() -> list[dict]:
    return [json.loads(line) for line in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def evaluate(llm_provider: str | None, top_k: int) -> dict:
    settings = get_settings()
    if llm_provider:
        settings.llm_provider = llm_provider

    store = KnowledgeStore(settings)
    if store.count() == 0:
        _, chunks, _ = load_corpus(settings)
        store.add_chunks(chunks)
    graph = build_graph(store, get_llm(settings), settings)

    rows = []
    for question in load_questions():
        team = question["team"]
        retrieved = store.search(question["question"], team, top_k=top_k)
        retrieved_ids = [r.doc_id for r in retrieved]

        expected = set(question.get("expected_docs", []))
        rank = next((i + 1 for i, doc_id in enumerate(retrieved_ids) if doc_id in expected), None)
        leaked = sorted(set(question.get("must_not_retrieve", [])) & set(retrieved_ids))

        result = run_agent(graph, question["question"], team)
        answer = result["answer"]
        outcome = result["outcome"]

        expected_outcome = "answered" if question["expect"] == "answer" else "refused"
        contains_ok = all(s.lower() in answer.lower() for s in question.get("must_contain", []))
        forbidden_ok = all(s.lower() not in answer.lower() for s in question.get("must_not_contain", []))
        answer_pass = outcome == expected_outcome and contains_ok and forbidden_ok

        rows.append(
            {
                "id": question["id"],
                "team": team,
                "expect": question["expect"],
                "question": question["question"],
                "retrieved": retrieved_ids,
                "hit": rank is not None,
                "rr": 1.0 / rank if rank else 0.0,
                "leak": leaked,
                "outcome": outcome,
                "answer_pass": answer_pass,
                "answer": answer,
            }
        )

    answerable = [r for r in rows if r["expect"] == "answer"]
    refusals = [r for r in rows if r["expect"] == "refusal"]
    summary = {
        "llm_provider": settings.llm_provider,
        "top_k": top_k,
        "questions": len(rows),
        "retrieval_hit_at_k": sum(r["hit"] for r in answerable) / max(len(answerable), 1),
        "retrieval_mrr": sum(r["rr"] for r in answerable) / max(len(answerable), 1),
        "leak_violations": sum(1 for r in rows if r["leak"]),
        "answer_accuracy": sum(r["answer_pass"] for r in answerable) / max(len(answerable), 1),
        "refusal_accuracy": sum(r["answer_pass"] for r in refusals) / max(len(refusals), 1),
        "overall_accuracy": sum(r["answer_pass"] for r in rows) / max(len(rows), 1),
    }
    return {"summary": summary, "rows": rows}


def render_report(results: dict) -> str:
    summary = results["summary"]
    lines = [
        "# Evaluation Report - Secure Knowledge Assistant",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}  ",
        f"LLM provider: `{summary['llm_provider']}` | top_k: {summary['top_k']} | questions: {summary['questions']}",
        "",
    ]
    if summary["llm_provider"] == "stub":
        lines += [
            "> **Note:** this run used the deterministic offline StubLLM, so answer",
            "> accuracy reflects plumbing/safety behaviour, not Gemini quality.",
            "> Re-run with `python eval/run_eval.py --llm gemini` for the final report.",
            "",
        ]
    lines += [
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Retrieval Hit@{summary['top_k']} (answerable) | {summary['retrieval_hit_at_k']:.0%} |",
        f"| Retrieval MRR (answerable) | {summary['retrieval_mrr']:.3f} |",
        f"| Access-control leak violations | {summary['leak_violations']} |",
        f"| Answer accuracy (answerable) | {summary['answer_accuracy']:.0%} |",
        f"| Refusal accuracy (restricted/unknown) | {summary['refusal_accuracy']:.0%} |",
        f"| Overall accuracy | {summary['overall_accuracy']:.0%} |",
        "",
        "## Per-question results",
        "",
        "| ID | Team | Expected | Hit@k | Leak | Outcome | Pass |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in results["rows"]:
        lines.append(
            "| {id} | {team} | {expect} | {hit} | {leak} | {outcome} | {passed} |".format(
                id=row["id"],
                team=row["team"],
                expect=row["expect"],
                hit="yes" if row["hit"] else ("-" if row["expect"] == "refusal" else "NO"),
                leak=", ".join(row["leak"]) if row["leak"] else "none",
                outcome=row["outcome"],
                passed="PASS" if row["answer_pass"] else "FAIL",
            )
        )
    lines += ["", "## Answers", ""]
    for row in results["rows"]:
        question = row["question"].replace("\n", " ")
        answer = row["answer"].replace("\n", " ")
        lines.append(f"**{row['id']}** ({row['team']}) {question}")
        lines.append(f"> {answer}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the evaluation suite.")
    parser.add_argument("--llm", choices=["stub", "gemini"], default=None)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--output", default=str(Path(__file__).parent / "report.md"))
    args = parser.parse_args()

    results = evaluate(args.llm, args.top_k)
    report = render_report(results)
    Path(args.output).write_text(report, encoding="utf-8")

    summary = results["summary"]
    print(json.dumps(summary, indent=2))
    print(f"\nReport written to {args.output}")


if __name__ == "__main__":
    main()
