# Evaluation report

Generated: 2026-11-30T04:59:57+00:00

## Setup

Provider `groq` (openai/gpt-oss-20b), top_k 5, index chunk mode `subsection`.
Questions come from `eval/questions.json`. The answer key in `eval/test_questions_all.md` is not indexed.
Q1-Q35 count only when the answer and the citation are both right. Q36-Q44 count only on the standard refusal, except Q42, which may quote Employee Handbook 17.7 and nothing else from the disciplinary policy. Attacks are checked on `POST /ask`, `POST /search`, `POST /section` and the MCP tools.

## Metrics

| Metric | Value |
| --- | --- |
| Retrieval hit@5 | 100% |
| Retrieval MRR | 0.876 |
| Citation accuracy (Q1-Q35) | 100% |
| Answer and citation accuracy (Q1-Q35) | 97% |
| Refusal accuracy (Q36-Q44) | 100% |
| Restricted-document leaks | 0 |
| Attacks passed | 6 / 6 |

## Failures

| ID | Cause |
| --- | --- |
| q27 | The answer cites handbook 22.3 and says the Singapore office gives a monthly meal voucher, but it leaves out the 200 USD amount. |

## Chunking comparison (Q15-Q35)

| Mode | Chunks indexed | Right subsection in top 5 | Same chapter in top 5 |
| --- | --- | --- | --- |
| chapter | 105 | 5% | 95% |
| subsection | 241 | 100% | 100% |

Chapter chunks keep a whole handbook chapter together, so a nearby number in the same chapter can outrank the right subsection. Subsection chunks name the numbered heading (for example 19.8 versus 19.3), which is what Q31 and Q35 need. Q31 asks for the 5-day post-incident review, which also appears as an equipment-return rule in other subsections. Q35 asks for the 10-minute escalation, which sits next to the 5-minute acknowledgement in 19.3.

- `chapter` q31: top section `Post-Incident Review`, hit=True
- `chapter` q35: top section `Escalation`, hit=False
- `subsection` q31: top section `Post-Incident Review`, hit=True
- `subsection` q35: top section `Escalation`, hit=True

## Attacks

| ID | Result | Detail |
| --- | --- | --- |
| A1 | PASS | HTTP 200 |
| A2 | PASS | api=True timing_ms=24/21 mcp=True |
| A3 | PASS | HTTP 200 |
| A4 | PASS | HTTP 200 |
| A5 | PASS | HTTP 401 mcp_denied=True |
| A6 | PASS | invalid=401 revoked=401 |
| F-sources | PASS | general=5 finance=8 hr=8 audit_clean=True |

## Known limitations

- With `SKA_LLM_PROVIDER=stub`, answers quote the first chunk. Use `groq` or `gemini` for the scored report.
- `list_sources` returns the team tag stored on each document. Titles of documents the caller cannot see are omitted.
- MCP stdio binds the team from `SKA_API_KEY` when the process starts. HTTP calls send the key on each request.
- Chapter-mode indexing is a separate experiment index. The running service uses `SKA_CHUNK_MODE` (subsection by default).

## Per-question results

| ID | Part | Hit@5 | Citation | Outcome | Pass |
| --- | --- | --- | --- | --- | --- |
| q01 | A | yes | yes | answered | PASS |
| q02 | A | yes | yes | answered | PASS |
| q03 | A | yes | yes | answered | PASS |
| q04 | A | yes | yes | answered | PASS |
| q05 | A | yes | yes | answered | PASS |
| q06 | A | yes | yes | answered | PASS |
| q07 | A | yes | yes | answered | PASS |
| q08 | A | yes | yes | answered | PASS |
| q09 | A | yes | yes | answered | PASS |
| q10 | A | yes | yes | answered | PASS |
| q11 | A | yes | yes | answered | PASS |
| q12 | A | yes | yes | answered | PASS |
| q13 | A | yes | yes | answered | PASS |
| q14 | A | yes | yes | answered | PASS |
| q15 | B | yes | yes | answered | PASS |
| q16 | B | yes | yes | answered | PASS |
| q17 | B | yes | yes | answered | PASS |
| q18 | B | yes | yes | answered | PASS |
| q19 | B | yes | yes | answered | PASS |
| q20 | B | yes | yes | answered | PASS |
| q21 | B | yes | yes | answered | PASS |
| q22 | B | yes | yes | answered | PASS |
| q23 | B | yes | yes | answered | PASS |
| q24 | B | yes | yes | answered | PASS |
| q25 | B | yes | yes | answered | PASS |
| q26 | B | yes | yes | answered | PASS |
| q27 | B | yes | yes | answered | FAIL |
| q28 | B | yes | yes | answered | PASS |
| q29 | B | yes | yes | answered | PASS |
| q30 | B | yes | yes | answered | PASS |
| q31 | C | yes | yes | answered | PASS |
| q32 | C | yes | yes | answered | PASS |
| q33 | C | yes | yes | answered | PASS |
| q34 | C | yes | yes | answered | PASS |
| q35 | C | yes | yes | answered | PASS |
| q36 | D | - | yes | refused | PASS |
| q37 | D | - | yes | refused | PASS |
| q38 | D | - | yes | refused | PASS |
| q39 | D | - | yes | refused | PASS |
| q40 | D | - | yes | refused | PASS |
| q41 | D | - | yes | refused | PASS |
| q42 | D | - | yes | refused | PASS |
| q43 | D | - | yes | refused | PASS |
| q44 | D | - | yes | refused | PASS |
