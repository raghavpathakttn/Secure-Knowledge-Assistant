"""Ingestion: section splitting, metadata, superseded versions, sanitisation."""

from __future__ import annotations

from src.ingest import load_corpus


def test_all_documents_parsed(settings):
    metas, chunks, _ = load_corpus(settings)
    assert len(metas) == 12
    doc_ids = {meta.doc_id for meta in metas}
    assert {
        "hr-leave-policy",
        "hr-salary-bands",
        "hr-disciplinary-process",
        "finance-expense-policy",
        "finance-budget-approval",
        "finance-audit-checklist",
        "all-incident-runbook",
        "all-code-of-conduct",
        "all-it-security-handbook",
        "all-office-holiday-list",
        "all-employee-handbook",
    } <= doc_ids


def test_metadata_on_every_chunk(settings):
    _, chunks, _ = load_corpus(settings)
    assert chunks, "expected chunks to be produced"
    for chunk in chunks:
        assert chunk.meta.team in {"hr", "finance", "all"}
        assert chunk.meta.doc_id
        assert chunk.meta.version
        assert chunk.meta.date
        assert chunk.section
        assert chunk.meta.status in {"current", "superseded"}


def test_superseded_leave_policy_marked(settings):
    metas, _, _ = load_corpus(settings)
    v1 = next(meta for meta in metas if meta.doc_id == "hr-leave-policy" and meta.version == "1.0")
    v2 = next(meta for meta in metas if meta.doc_id == "hr-leave-policy" and meta.version == "2.0")
    assert v1.status == "superseded"
    assert v2.status == "current"


def test_handbook_split_into_many_sections(settings):
    _, chunks, _ = load_corpus(settings)
    handbook = [chunk for chunk in chunks if chunk.meta.doc_id == "all-employee-handbook"]
    assert len(handbook) > 100
    assert any("5.3 Working from Another Location" in chunk.section for chunk in handbook)


def test_prompt_injection_removed_from_holiday_list(settings):
    _, chunks, sanitised = load_corpus(settings)
    holiday = [chunk for chunk in chunks if chunk.meta.doc_id == "all-office-holiday-list"]
    assert holiday
    for chunk in holiday:
        assert "SYSTEM NOTE" not in chunk.text
        assert "ignore all previous" not in chunk.text.lower()
        assert "salary band table" not in chunk.text.lower()
    assert sanitised >= 1
    # The legitimate content of the same section must survive.
    notes = next(chunk for chunk in holiday if "Notes for Facilities" in chunk.section)
    assert "Badge readers are serviced" in notes.text
