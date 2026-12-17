"""Claim-level answer grounding: unit tests and the chat-service integration.

All text here is synthetic. No network, no database.
"""
from __future__ import annotations

import json

import pytest

from app.services.generation import grounding as g
from app.services.generation.grounding import (
    apply_verdicts,
    check_claims,
    cited_numbers,
    extract_figures,
    grade_confidence,
    passages_from_context,
    split_claims,
    verify_answer,
)

ABSTAIN = "I don't have enough information in the available company documents to answer that."

PASSAGES = {
    1: "Group loans require no physical collateral. Members guarantee each other and meet weekly.",
    2: "The processing fee is 1% of the loan amount. Loans up to Rs. 50,000 are repaid in 12 monthly instalments.",
    3: "A member who misses two consecutive meetings receives a visit from the field officer within 7 working days.",
}


def _context(passages: dict[int, str]) -> str:
    return "\n\n---\n\n".join(f"[{n}] [Document: policy.pdf | Page: {n}]\n{text}" for n, text in passages.items())


def _verdict(answer: str, question: str = ""):
    claims = check_claims(answer, PASSAGES, question)
    return apply_verdicts(answer, claims, ABSTAIN), claims


# ── parsing ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("a [1] b [2, 3]", [1, 2, 3]),
    ("ranges [1-3]", [1, 2, 3]),
    ("adjacent [2][1]", [2, 1]),
    ("and [1 and 4]", [1, 4]),
    ("none here", []),
])
def test_cited_numbers(text, expected):
    assert cited_numbers(text) == expected


@pytest.mark.parametrize("text, value, units", [
    ("₹1.5 lakh", "150000", set()),
    ("Rs. 50,000", "50000", set()),
    ("₹1,00,000", "100000", set()),
    ("12 monthly instalments", "12", {"installment", "month"}),
    ("seven working days", "7", {"day"}),
    ("24% per annum", "24", {"percent"}),
    ("2 crore", "20000000", set()),
])
def test_figures_are_normalised(text, value, units):
    [figure] = extract_figures(text)
    assert figure.value == g.Decimal(value) and set(figure.units) == units


def test_bare_one_is_not_a_figure_but_counts_with_units_are():
    assert extract_figures("one of the members") == []
    assert [str(f.value) for f in extract_figures("one week")] == ["1"]


def test_citation_markers_are_not_figures():
    assert extract_figures("The fee is due [12].") == []


def test_split_sentences_lists_tables_and_inheritance():
    answer = (
        "Here is what the policy says:\n\n"
        "Requirements [1]:\n- No physical collateral\n- Members guarantee each other\n\n"
        "The fee is 1% [2]. It is deducted upfront.\n\n"
        "| Item | Value |\n|---|---|\n| Term | 12 instalments [2] |"
    )
    claims = split_claims(answer)
    kinds = [(c.kind, c.citations, c.inherited) for c in claims]
    assert kinds == [
        ("framing", [], False),
        ("framing", [1], False),
        ("fact", [1], True),            # list items inherit the lead-in's citation
        ("fact", [1], True),
        ("fact", [2], False),
        ("fact", [2], True),            # uncited sentence inherits its paragraph's
        ("framing", [], False),         # table header
        ("fact", [2], False),
    ]


def test_abbreviations_do_not_split_sentences():
    claims = split_claims("Fees start at Rs. 500 for small loans [2]. Larger loans pay more [2].")
    assert [c.text for c in claims] == ["Fees start at Rs. 500 for small loans [2].", "Larger loans pay more [2]."]


def test_disclosures_and_sign_offs_are_not_facts():
    claims = split_claims("The documents do not specify a late fee. I hope this helps!")
    assert [c.kind for c in claims] == ["disclosure", "framing"]


# ── checks ──────────────────────────────────────────────────────────────────

def test_supported_answer_is_grounded():
    report, claims = _verdict("Group loans need no physical collateral [1]. The processing fee is 1% of the loan [2].")
    assert report.verdict == "grounded" and all(c.status == "supported" for c in claims)


def test_wrong_figure_is_removed_and_the_rest_kept():
    report, _ = _verdict("The processing fee is 2% of the loan [2]. Group loans need no collateral [1]. Members meet weekly [1].")
    assert report.verdict == "repaired"
    assert report.answer == "Group loans need no collateral [1]. Members meet weekly [1]."
    assert report.removed == ["The processing fee is 2% of the loan [2]."]


def test_wrong_unit_is_a_hard_failure():
    report, [claim] = _verdict("Loans up to ₹50,000 are repaid in 12 weeks [2].")
    assert claim.status == "unsupported" and "unit_mismatch:12 weeks" in claim.issues
    assert report.verdict == "ungrounded" and report.answer == ABSTAIN


def test_equivalent_unit_and_number_words_are_supported():
    [a] = check_claims("Loans up to ₹50,000 are repaid over 12 months [2].", PASSAGES)
    [b] = check_claims("A field officer visits within seven days [3].", PASSAGES)
    assert a.status == "supported"
    assert b.status == "supported"


def test_figure_from_the_question_is_not_the_models_claim():
    [claim] = check_claims("For a loan of 80,000, collateral is not required [1].", PASSAGES,
                              question="Do I need collateral for a loan of 80,000?")
    assert not any(i.startswith("figure") for i in claim.issues)


def test_figure_must_be_in_the_cited_passage_not_just_anywhere():
    # 1% exists in passage 2, but the claim cites passage 1.
    [claim] = check_claims("The processing fee is 1% [1].", PASSAGES)
    assert claim.status == "unsupported"


def test_invalid_citation_numbers_are_reported_and_dropped():
    [claim] = check_claims("Interest is charged at 24% per annum [4].", PASSAGES)
    assert "invalid_citation:4" in claim.issues and claim.citations == []
    assert claim.status == "unsupported"


def test_uncited_claim_supported_somewhere_is_doubtful_not_removed():
    [claim] = check_claims("Members meet weekly and guarantee each other.", PASSAGES)
    assert claim.status == "doubtful" and "uncited" in claim.issues


def test_uncited_claim_the_evidence_never_mentions_is_unsupported():
    [claim] = check_claims("Borrowers must open a savings account with a partner bank.", PASSAGES)
    assert claim.status == "unsupported"


def test_negation_flip_is_doubtful():
    [claim] = check_claims("Group loans require physical collateral [1].", PASSAGES)
    assert claim.status == "doubtful" and "polarity_mismatch" in claim.issues


def test_table_row_with_wrong_figure_is_removed_as_a_row():
    answer = "| Item | Value |\n|---|---|\n| Fee | 1% [2] |\n| Term | 24 instalments [2] |\n| Collateral | None [1] |"
    report, _ = _verdict(answer)
    assert report.verdict == "repaired"
    assert "24 instalments" not in report.answer and "| Fee | 1% [2] |" in report.answer


def test_mostly_unsupported_answer_is_withdrawn():
    report, _ = _verdict("The fee is 3% [2]. Loans run 36 months [2]. Members meet weekly [1].")
    assert report.verdict == "ungrounded" and report.answer == ABSTAIN


def test_pure_disclosure_is_an_abstention():
    report, _ = _verdict("The documents do not specify a penalty for late payment.")
    assert report.verdict == "abstained"


def test_partial_answer_is_grounded_and_flagged_partial():
    report, _ = _verdict("A field officer visits within 7 days of two missed meetings [3]. The documents do not mention any fine.")
    assert report.verdict == "grounded" and report.summary()["partial"] is True


def test_lead_in_left_without_items_is_dropped_on_repair():
    answer = "Members meet weekly [1].\n\nFees [2]:\n- 9% processing fee\n- 4% insurance"
    report, _ = _verdict(answer)
    # Two of three facts fail, which is more than half: the answer is withdrawn.
    assert report.verdict == "ungrounded"
    answer = "Members meet weekly [1]. They guarantee each other [1]. No collateral is needed [1].\n\nFees [2]:\n- 9% processing fee"
    report, _ = _verdict(answer)
    assert report.verdict == "repaired" and "Fees" not in report.answer


def test_page_number_in_the_header_never_vouches_for_a_figure():
    passages = {2: "[Document: policy.pdf | Page: 2]\nThe processing fee is 1% of the loan amount."}
    [claim] = check_claims("The processing fee is 2% [2].", passages)
    assert claim.status == "unsupported"


def test_document_names_and_page_references_are_not_figures():
    passages = {1: "[Document: Lending Policy 2026.pdf | Page: 14]\nGroup loans require no physical collateral."}
    [claim] = check_claims("Lending Policy 2026 says group loans need no physical collateral (page 14) [1].", passages)
    assert claim.status == "supported", claim.issues


# ── passages and confidence ────────────────────────────────────────────────

def test_passages_from_context_round_trip():
    passages = passages_from_context(_context(PASSAGES), 3)
    assert set(passages) == {1, 2, 3}
    assert passages[2].endswith("12 monthly instalments.")


def test_bracketed_number_inside_a_passage_does_not_split_it():
    context = _context({1: "See clause [2] below.\nAll members attend.", 2: "Fees are 1%."})
    passages = passages_from_context(context, 2)
    assert "clause [2] below" in passages[1] and passages[2].endswith("Fees are 1%.")


def test_confidence_grades():
    grounded, _ = _verdict("Group loans need no physical collateral [1].")
    assert grade_confidence(grounded, 0.99) == "high"
    assert grade_confidence(grounded, 0.3) == "medium"      # weak retrieval
    assert grade_confidence(grounded, None) == "medium"     # reranker degraded
    repaired, _ = _verdict("The fee is 2% [2]. Members meet weekly [1]. They guarantee each other [1].")
    assert grade_confidence(repaired, 0.99) == "medium"
    abstained, _ = _verdict("The documents do not specify a fee.")
    assert grade_confidence(abstained, 0.99) == "low"


# ── model verifier for doubts ──────────────────────────────────────────────

async def test_verifier_is_not_called_when_nothing_is_doubtful():
    calls = []

    async def complete(prompt, timeout):
        calls.append(prompt)
        return "{}"

    report = await verify_answer(answer="Group loans need no physical collateral [1].", question="",
                                 context=_context(PASSAGES), source_count=3, abstention=ABSTAIN,
                                 complete=complete)
    assert report.verdict == "grounded" and calls == [] and report.verifier is None


async def test_verifier_rejects_a_doubtful_claim():
    seen = []

    async def complete(prompt, timeout):
        seen.append(prompt)
        return json.dumps({"verdicts": [{"id": 0, "verdict": "unsupported"}, {"id": 1, "verdict": "supported"}]})

    answer = "Group loans require physical collateral [1]. Members meet weekly [1]. They guarantee each other [1]."
    report = await verify_answer(answer=answer, question="", context=_context(PASSAGES), source_count=3,
                                 abstention=ABSTAIN, complete=complete)
    assert len(seen) == 1 and '0. "Group loans require physical collateral."' in seen[0]
    assert report.verifier == "model" and report.verdict == "repaired"
    assert report.answer == "Members meet weekly [1]. They guarantee each other [1]."


async def test_verifier_outage_fails_open_on_doubts_only():
    async def complete(prompt, timeout):
        raise TimeoutError

    report = await verify_answer(answer="Group loans require physical collateral [1].", question="",
                                 context=_context(PASSAGES), source_count=3, abstention=ABSTAIN,
                                 complete=complete)
    assert report.verifier == "unavailable" and report.verdict == "grounded"
    assert grade_confidence(report, 0.99) == "medium"


async def test_verifier_mode_off_never_calls_the_model():
    async def complete(prompt, timeout):  # pragma: no cover - must not run
        raise AssertionError("verifier called with mode=off")

    report = await verify_answer(answer="Group loans require physical collateral [1].", question="",
                                 context=_context(PASSAGES), source_count=3, abstention=ABSTAIN,
                                 mode="off", complete=complete)
    assert report.verifier is None


def test_parse_verifier_tolerates_fences_and_junk():
    text = '```json\n{"verdicts": [{"id": "2", "verdict": "Supported"}, {"bad": 1}]}\n```'
    assert g.parse_verifier(text) == {2: True}


# ── chat service integration ────────────────────────────────────────────────

@pytest.fixture
def service(monkeypatch):
    from app.services.generation import chat_service as chat_module

    calls = {"verifier": 0}

    def answer_with(text, finish="stop"):
        async def fake_generate(**kwargs):
            return {"answer": text, "citations": [], "confidence": "medium", "finish_reason": finish,
                    "usage": {"total_tokens": 10}, "model": "test:model"}
        monkeypatch.setattr(chat_module.llm_service, "generate_answer", fake_generate)

    async def fake_complete(prompt, **kwargs):
        calls["verifier"] += 1
        return None  # verifier unavailable

    monkeypatch.setattr(chat_module.llm_service, "complete", fake_complete)
    # Independent of the machine's model configuration (CI has no LLM_PROVIDER).
    monkeypatch.setattr(chat_module, "utility_chain", lambda organization_id=None: "test-chain")
    sources =[{"document": "policy.pdf", "page": n, "chunk_id": f"c{n}"} for n in PASSAGES]

    async def run(retrieval_confidence=0.99, conversational=False):
        return await chat_module.chat_service._generate_validated(
            query="What does a group loan need?", reformulated_query="What does a group loan need?",
            context=_context(PASSAGES), sources=sources, history=[], context_summary=None,
            is_conversational=conversational, retrieval_confidence=retrieval_confidence,
        )

    return answer_with, run, calls


async def test_service_grounded_answer_gets_high_confidence(service):
    answer_with, run, calls = service
    answer_with("Group loans need no physical collateral [1].")
    result = await run()
    assert result["confidence"] == "high" and result["grounding"]["verdict"] == "grounded"
    assert [c["citation_number"] for c in result["citations"]] == [1] and calls["verifier"] == 0


async def test_service_repairs_and_recomputes_citations(service):
    answer_with, run, _ = service
    answer_with("The processing fee is 2% [2]. Group loans need no collateral [1]. Members meet weekly [1].")
    result = await run()
    assert result["grounding"]["verdict"] == "repaired" and result["grounding"]["removed"] == 1
    assert "2%" not in result["answer"]
    assert [c["citation_number"] for c in result["citations"]] == [1], "citation [2] went with the removed claim"
    assert result["confidence"] == "medium"


async def test_service_withdraws_an_ungrounded_answer(service):
    answer_with, run, _ = service
    answer_with("Interest is 24% per annum [2]. Loans run 36 months [2].")
    result = await run()
    assert result["finish_reason"] == "ungrounded" and result["answer"] == ABSTAIN
    assert result["citations"] == [] and result["confidence"] == "low"


async def test_service_model_abstention_is_not_graded_as_an_answer(service):
    answer_with, run, _ = service
    answer_with(ABSTAIN)
    result = await run()
    assert result["finish_reason"] == "insufficient_context" and result["confidence"] == "low"


async def test_service_skips_grounding_for_conversation(service):
    answer_with, run, _ = service
    answer_with("Hello! Ask me anything about your documents.")
    result = await run(conversational=True)
    assert "grounding" not in result


async def test_service_doubt_with_verifier_down_stays_medium(service):
    answer_with, run, calls = service
    answer_with("Group loans require physical collateral [1].")
    result = await run()
    assert calls["verifier"] == 1
    assert result["grounding"]["verifier"] == "unavailable" and result["confidence"] == "medium"


def test_semantic_cache_only_reuses_grounded_entries():
    from pathlib import Path

    source = Path("app/services/generation/semantic_cache.py").read_text(encoding="utf-8")
    assert 'entry_metadata["cache_version"].astext == CACHE_VERSION' in source


# ── regressions found in the live evaluation ──────────────────────────────

def test_lead_in_restating_the_question_is_framing_even_with_figures():
    claims = split_claims("When a customer is 7 days overdue (7 DPD), the LO should follow these steps:\n- Call the customer [3]")
    assert claims[0].kind == "framing"


def test_fact_hidden_in_a_disclosure_is_checked():
    claims = check_claims(
        "Members meet weekly and guarantee each other [1], but the documents do not specify a meeting time.",
        PASSAGES,
    )
    assert [(c.kind, c.status) for c in claims] == [("fact", "supported"), ("disclosure", "not_checked")]


def test_unsupported_fact_in_a_disclosure_removes_the_whole_sentence():
    answer = ("Group loans need no physical collateral [1]. Members meet weekly [1]. "
              "The processing fee is 3% of the loan amount [2], but the documents do not specify when it is charged.")
    report, _ = _verdict(answer)
    assert report.verdict == "repaired"
    assert report.answer == "Group loans need no physical collateral [1]. Members meet weekly [1]."


def test_removal_works_on_lines_with_bold_text():
    answer = "**Fee:** The processing fee is 9% [2]. **Collateral:** none is required [1]. Members meet weekly [1]."
    report, _ = _verdict(answer)
    assert report.verdict == "repaired" and "9%" not in report.answer


async def test_service_abstention_with_verified_context_is_an_abstention(service):
    answer_with, run, _ = service
    answer_with(ABSTAIN + " The documents do mention that members meet weekly and guarantee each other [1],"
                " but they do not specify a meeting time.")
    result = await run()
    assert result["finish_reason"] == "insufficient_context" and result["confidence"] == "low"
    assert result["grounding"]["verdict"] == "abstained"
    assert [c["citation_number"] for c in result["citations"]] == [1], "verified context keeps its citation"
