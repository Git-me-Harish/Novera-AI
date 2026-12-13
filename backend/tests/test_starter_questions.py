"""Starter questions: parsing the model reply and the heading fallback."""
from app.services.generation.starter_questions import (
    _corpus_key,
    fallback_question,
    parse_questions,
)


def test_parses_json_and_normalises_questions():
    reply = '```json\n{"questions": ["who approves a group loan above the limit", "What KYC documents are required?"]}\n```'
    assert parse_questions(reply) == [
        "Who approves a group loan above the limit?",
        "What KYC documents are required?",
    ]


def test_rejects_bad_replies_and_duplicates():
    assert parse_questions(None) == []
    assert parse_questions("not json") == []
    assert parse_questions('{"questions": "one"}') == []
    assert parse_questions('{"questions": ["Short?", 7, "What is the grace period?", "what is the grace period?"]}') == [
        "What is the grace period?",
    ]


def test_heading_fallback_skips_front_matter_and_keeps_acronyms():
    assert fallback_question("4. Client Onboarding and KYC Collection") == (
        "What do our documents say about client onboarding and KYC collection?"
    )
    assert fallback_question("GROUP FORMATION") == "What do our documents say about group formation?"
    assert fallback_question("TABLE OF CONTENTS") is None
    assert fallback_question("END OF MODULE 3") is None
    assert fallback_question(None) is None
    assert fallback_question("ab") is None


def test_cache_key_changes_with_the_corpus():
    from uuid import uuid4

    from app.services.knowledge import KnowledgeScope

    org, other = uuid4(), uuid4()
    everything = KnowledgeScope.everything(org)
    base = [("doc-a", "2026-12-01"), ("doc-b", "2026-12-02")]
    assert _corpus_key(everything, base) == _corpus_key(everything, list(reversed(base)))
    assert _corpus_key(everything, base) != _corpus_key(everything, base + [("doc-c", "2026-12-03")])
    assert _corpus_key(everything, base) != _corpus_key(everything, [("doc-a", "2026-12-05"), ("doc-b", "2026-12-02")])
    assert _corpus_key(everything, base) != _corpus_key(KnowledgeScope.everything(other), base)
    # Readers with different knowledge bases never share suggestions.
    assert _corpus_key(everything, base) != _corpus_key(KnowledgeScope.only(org, {uuid4()}), base)
