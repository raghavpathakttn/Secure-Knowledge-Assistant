"""Access control: team filtering, superseded filtering, generic not-found."""

from __future__ import annotations

HR_ONLY_DOCS = {"hr-salary-bands", "hr-disciplinary-process", "hr-leave-policy"}
FINANCE_ONLY_DOCS = {
    "finance-expense-policy",
    "finance-budget-approval",
    "finance-audit-checklist",
}


def test_hr_user_sees_hr_and_all_docs(store):
    results = store.search("How many days of annual leave do employees get?", "hr")
    assert results
    assert results[0].doc_id == "hr-leave-policy"
    assert {r.doc_id for r in results} <= HR_ONLY_DOCS | {"all-employee-handbook", "all-office-holiday-list", "all-incident-runbook", "all-code-of-conduct", "all-it-security-handbook"}


def test_finance_user_never_sees_hr_docs(store):
    results = store.search("What are the salary bands for senior staff?", "finance")
    assert all(r.team != "hr" for r in results)
    assert "hr-salary-bands" not in {r.doc_id for r in results}


def test_hr_user_never_sees_finance_docs(store):
    results = store.search("What is the daily meal allowance for domestic travel?", "hr")
    assert all(r.team != "finance" for r in results)


def test_engineering_user_sees_only_all_docs(store):
    results = store.search("leave salary expense disciplinary budget", "engineering")
    assert results
    assert all(r.team == "all" for r in results)


def test_superseded_version_not_returned(store):
    results = store.search("annual leave days carry over", "hr", top_k=10)
    assert results
    assert not any(r.doc_id == "hr-leave-policy" and r.version == "1.0" for r in results)


def test_restricted_document_indistinguishable_from_missing(store):
    restricted = store.get_document("hr-salary-bands", "finance")
    missing = store.get_document("does-not-exist", "finance")
    assert restricted is None and missing is None


def test_list_sources_scoped_by_team(store):
    hr_docs = {doc["doc_id"] for doc in store.list_sources("hr")}
    finance_docs = {doc["doc_id"] for doc in store.list_sources("finance")}
    engineering_docs = {doc["doc_id"] for doc in store.list_sources("engineering")}

    assert HR_ONLY_DOCS - {"hr-leave-policy"} | {"hr-leave-policy"} <= hr_docs
    assert not (HR_ONLY_DOCS & finance_docs)
    assert not (FINANCE_ONLY_DOCS & hr_docs)
    assert engineering_docs and all(doc_id.startswith("all-") for doc_id in engineering_docs)
    # Superseded versions are hidden from listings (v1 shares the doc_id of v2,
    # so check we only ever list it once, from the current version).
    hr_listing = [doc for doc in store.list_sources("hr") if doc["doc_id"] == "hr-leave-policy"]
    assert len(hr_listing) == 1 and hr_listing[0]["version"] == "2.0"
