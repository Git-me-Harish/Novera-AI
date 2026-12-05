"""Members' view of answers, follow-up questions, standalone rewrites,
voice transcription fallback and the admin-only document routes."""
import asyncio
from types import SimpleNamespace

import pytest

from app.services.ai.chat import AnthropicChat, GeminiChat, OpenAICompatibleChat
from app.services.ai.types import ChatResult, ModelSpec, ProviderError
from app.services.generation import follow_ups as fu
from app.services.generation import query_rewriter as qr
from app.services.generation.visibility import (
    for_viewer,
    member_message,
    member_response,
    member_stream_event,
    strip_citations,
)


def run(coro):
    return asyncio.run(coro)


# ── what members see ────────────────────────────────────────────────────────

ADMIN = SimpleNamespace(is_admin=lambda: True)
MEMBER = SimpleNamespace(is_admin=lambda: False)


def test_strip_citations_removes_markers_and_keeps_punctuation():
    text = "FOIR stands for Fixed Obligation to Income Ratio [2]. It caps loans at 50% [1, 3]."
    assert strip_citations(text) == "FOIR stands for Fixed Obligation to Income Ratio. It caps loans at 50%."
    assert strip_citations("Two lists [1][2]: a, b") == "Two lists: a, b"
    assert strip_citations("Ranges like [a] or 2[x] stay") == "Ranges like [a] or 2[x] stay"


def test_member_response_hides_documents_but_keeps_the_verdict():
    result = {
        "answer": "Limit is 50% [1].",
        "sources": [{"document": "Module_2.pdf", "excerpt": "..."}],
        "citations": [{"citation_number": 1}],
        "grounding": {"verdict": "grounded", "sources_checked": 1, "facts": 2, "doubtful": False},
        "metadata": {"finish_reason": "stop", "retrieval_metadata": {"x": 1}, "context_summary": {"primary_document": "Module_2.pdf"},
                     "grounding": {"verdict": "grounded", "sources_checked": 1}},
    }
    view = member_response(result)
    assert view["answer"] == "Limit is 50%."
    assert view["sources"] == [] and view["citations"] == []
    assert view["grounding"] == {"verdict": "grounded", "doubtful": False}
    assert "retrieval_metadata" not in view["metadata"] and "context_summary" not in view["metadata"]
    assert view["metadata"]["grounding"] == {"verdict": "grounded"}
    assert view["metadata"]["finish_reason"] == "stop"
    assert "Module_2" not in repr(view)


def test_stored_messages_and_stream_events_follow_the_viewer():
    message = {"role": "assistant", "content": "Yes [1].",
               "metadata": {"sources": [{"document": "a.pdf"}], "follow_ups": ["How is FOIR calculated?"]}}
    assert for_viewer(ADMIN, message) is message
    member = for_viewer(MEMBER, message)
    assert member["content"] == "Yes." and "sources" not in member["metadata"]
    assert member["metadata"]["follow_ups"] == ["How is FOIR calculated?"]
    question = {"role": "user", "content": "What is [1]?"}
    assert member_message(question) is question
    assert member_stream_event({"type": "metadata", "sources": [1]})["sources"] == []
    assert member_stream_event({"type": "content", "content": "A [1].", "citations": [1]}) == {
        "type": "content", "content": "A.", "citations": [], "grounding": None}


# ── follow-up questions ─────────────────────────────────────────────────────

def test_only_verified_document_answers_get_follow_ups():
    assert fu.eligible({"finish_reason": "stop", "grounding": {"verdict": "grounded"}, "searched_documents": True})
    assert fu.eligible({"finish_reason": "semantic_cache", "grounding": {"verdict": "repaired"}})
    assert fu.eligible({"finish_reason": "stop"})  # verification off
    assert not fu.eligible({"finish_reason": "insufficient_context", "grounding": {"verdict": "abstained"}})
    assert not fu.eligible({"finish_reason": "provider_unavailable"})
    assert not fu.eligible({"finish_reason": "stop", "searched_documents": False})
    assert not fu.eligible({"type": "conversational", "finish_reason": "stop"})
    assert not fu.eligible(None)


def test_select_questions_drops_generic_repeated_and_file_specific_ones():
    candidates = [
        "Can you provide more specific details?",
        "What else does Module_2_Regulatory_Framework_Compliance.pdf cover?",
        "What is FOIR?",
        "How is FOIR calculated for a household with two earners?",
        "How is FOIR calculated for households with two earners?",
        "What happens if a borrower's obligations exceed 50% of income?",
        "Is there a third one?",
    ]
    kept = fu.select_questions(candidates, asked=["What is FOIR ?"],
                               document_names=fu._name_variants(["Module_2_Regulatory_Framework_Compliance.pdf"]))
    assert kept == [
        "How is FOIR calculated for a household with two earners?",
        "What happens if a borrower's obligations exceed 50% of income?",
    ]


def test_prompt_strips_citations_and_lists_earlier_questions():
    prompt = fu.build_prompt(question="What is FOIR?", answer="FOIR is a ratio [2].",
                             passages=["FOIR caps obligations at 50% of income."],
                             earlier_questions=["What is a JLG?"])
    assert "FOIR is a ratio." in prompt and "[2]" not in prompt
    assert "[1] FOIR caps obligations" in prompt
    assert "- What is a JLG?" in prompt
    assert "Write 2 follow-up questions" in prompt


def test_generate_follow_ups_uses_the_given_chain_and_filters(monkeypatch):
    from app.services.generation import llm_service as module

    seen = {}

    async def fake_complete(prompt, *, chain, **kwargs):
        seen["chain"] = chain
        return ChatResult('{"questions": ["Tell me more?", "How is FOIR calculated for joint borrowers?", '
                          '"Which income counts towards FOIR?", "A third question about loans?"]}', "m", "p")

    monkeypatch.setattr(module.llm_service, "complete", fake_complete)
    questions = run(fu.generate_follow_ups(chain="tenant-chain", question="What is FOIR?", answer="A ratio [1].",
                                           passages=["FOIR ..."], earlier_questions=[]))
    assert seen["chain"] == "tenant-chain"
    assert questions == ["How is FOIR calculated for joint borrowers?", "Which income counts towards FOIR?"]
    assert run(fu.generate_follow_ups(chain="c", question="q", answer="a", passages=[], earlier_questions=[])) == []


# ── conversation memory for search ─────────────────────────────────────────

HISTORY = [
    {"role": "user", "content": "What is FOIR?"},
    {"role": "assistant", "content": "FOIR stands for Fixed Obligation to Income Ratio [2]."},
]


def test_rewrite_only_when_the_message_can_depend_on_the_conversation():
    assert qr.needs_context("How is it calculated?", HISTORY)
    assert qr.needs_context("and for joint borrowers", HISTORY)
    assert not qr.needs_context("How is it calculated?", [{"role": "user", "content": "hi"}])
    long_question = "What documents must a new member submit during KYC verification before the first group meeting starts?"
    assert not qr.needs_context(long_question, HISTORY)


def test_rewrite_prompt_and_reply_parsing():
    prompt = qr.build_prompt("How is it calculated?", HISTORY)
    assert "User: What is FOIR?" in prompt and "[2]" not in prompt
    assert "Latest message: How is it calculated?" in prompt
    assert qr.parse_rewrite('{"query": " How is FOIR  calculated? "}') == "How is FOIR calculated?"
    assert qr.parse_rewrite("nope") is None
    assert qr.parse_rewrite('{"query": ""}') is None


def test_standalone_query_calls_the_chain_and_survives_failure(monkeypatch):
    from app.services.generation import llm_service as module

    async def fake_complete(prompt, **kwargs):
        return ChatResult('{"query": "How is FOIR calculated?"}', "m", "p")

    monkeypatch.setattr(module.llm_service, "complete", fake_complete)
    assert run(qr.standalone_query("How is it calculated?", HISTORY, chain="c")) == "How is FOIR calculated?"
    assert run(qr.standalone_query("How is it calculated?", HISTORY, chain=None)) is None

    async def failing(prompt, **kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr(module.llm_service, "complete", failing)
    assert run(qr.standalone_query("How is it calculated?", HISTORY, chain="c")) is None


# ── voice transcription fallback ───────────────────────────────────────────

def test_transcription_uses_the_first_audio_capable_model(monkeypatch):
    from app.services.ai import transcription

    calls = []

    async def fake_post_json(label, url, *, json, headers, timeout):
        calls.append((label, json))
        if label == "gemini:broken":
            raise ProviderError("down", provider=label, retryable=True)
        return {"candidates": [{"content": {"parts": [{"text": ' "What is FOIR?" '}]}}]}

    monkeypatch.setattr(transcription.http, "post_json", fake_post_json)
    clients = [
        AnthropicChat(ModelSpec("anthropic", "claude", "k")),
        GeminiChat(ModelSpec("gemini", "broken", "k")),
        GeminiChat(ModelSpec("gemini", "gemini-3.6-flash", "k")),
    ]
    text = run(transcription.transcribe(b"x" * 2000, "audio/wav", clients, language="en-IN"))
    assert text == "What is FOIR?"
    assert [label for label, _ in calls] == ["gemini:broken", "gemini:gemini-3.6-flash"]
    parts = calls[-1][1]["contents"][0]["parts"]
    assert parts[1]["inline_data"]["mime_type"] == "audio/wav"
    assert calls[-1][1]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}


def test_transcription_unavailable_without_an_audio_model():
    from app.services.ai import transcription

    gateway = OpenAICompatibleChat(ModelSpec("groq", "llama", "k"))
    with pytest.raises(transcription.TranscriptionUnavailable):
        run(transcription.transcribe(b"x", "audio/wav", [AnthropicChat(ModelSpec("anthropic", "c", "k")), gateway]))


# ── documents are for administrators ───────────────────────────────────────

def test_document_and_search_routes_require_an_administrator():
    from app.api.dependencies.auth import get_current_admin_user
    from app.main import app

    def dependencies(route):
        stack, seen = [route.dependant], []
        while stack:
            dependant = stack.pop()
            seen.append(dependant.call)
            stack.extend(dependant.dependencies)
        return seen

    guarded = [
        route for route in app.routes
        if getattr(route, "dependant", None) is not None
        and any(part in route.path for part in ("/documents", "/chunks", "/search"))
        and "/admin/" not in route.path
    ]
    assert guarded, "expected document routes"
    open_routes = [route.path for route in guarded if get_current_admin_user not in dependencies(route)]
    assert open_routes == []
