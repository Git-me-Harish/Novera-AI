"""Golden sets: drafting rules, checks, review API, freeze/export, runner support."""
import json
import re
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text

from tests.auth_override import authorize_as
from app.evaluation.runner import category_breakdown, example_category
from app.evaluation.schemas import EvaluationCaseResult, GoldenExample
from app.services.evaluation import drafting, service
from app.services.evaluation.drafting import Draft, Passage
from tests.knowledge_rows import general_base_row

P1 = Passage("c1", "d1", "Lending_Policy_Handbook.pdf",
             "FOIR is the Fixed Obligation to Income Ratio.\nThe FOIR of a household must not exceed 50% of "
             "its monthly income. Loans above this are declined.", (4,), 3)
P2 = Passage("c2", "d2", "Field_Playbook.pdf",
             "Field officers verify income on a home visit before any loan is approved. The visit is recorded "
             "within 2 days.", (9,), 1)


# ── planning ────────────────────────────────────────────────────────────────

def test_mix_scales_to_any_target_and_keeps_the_total():
    assert sum(drafting.DEFAULT_MIX.values()) == 150
    for target in (10, 37, 150, 400):
        mix = service.scaled_mix(target)
        assert sum(mix.values()) == target and set(mix) == set(drafting.DEFAULT_MIX)


def test_drafts_needed_counts_approved_and_pending_but_not_rejected():
    mix = {"fact": 10, "conversation": 4}
    counts = {"fact": {"approved": 6, "draft": 2, "rejected": 9}, "conversation": {"approved": 4}}
    # fact: 4 still missing -> ceil(4 * 1.35) = 6 drafts, 2 already waiting -> 4 more.
    assert drafting.drafts_needed(mix, counts) == {"fact": 4, "conversation": 0}


def test_work_order_interleaves_categories_and_rotates_variants():
    order = drafting.work_order({"fact": 2, "unanswerable": 3, "messy": 1})
    assert [c for c, _ in order[:3]] == ["fact", "unanswerable", "messy"]
    assert [v for c, v in order if c == "unanswerable"] == ["out_of_scope", "false_premise", "out_of_scope"]


# ── checks ──────────────────────────────────────────────────────────────────

def test_locate_quote_returns_the_passages_own_text():
    exact = drafting.locate_quote("the foir of a household must not exceed 50% of its monthly income",
                                  P1.content)
    assert exact == "The FOIR of a household must not exceed 50% of its monthly income"
    assert drafting.locate_quote("FOIR must not exceed 60%", P1.content) is None


def _draft(**overrides):
    base = dict(category="fact", variant="", question="What is the maximum FOIR for a household?",
                answer="It must not exceed 50% of monthly income.", answer_type="numeric", should_abstain=False,
                evidence=[{"chunk_id": "c1", "document_id": "d1", "document": P1.document, "pages": [4],
                           "quote": "The FOIR of a household must not exceed 50% of its monthly income."}],
                source_chunk_ids=["c1"])
    base.update(overrides)
    return Draft(**base)


def test_a_good_draft_is_kept_with_the_exact_quote():
    draft = _draft()
    checks, keep = drafting.run_checks(draft, [P1], existing_questions=["How do I register a group?"])
    assert keep
    assert draft.evidence[0]["quote"] == "The FOIR of a household must not exceed 50% of its monthly income"
    assert {c["name"]: c["ok"] for c in checks} == {"evidence_found": True, "numbers_supported": True}


@pytest.mark.parametrize("overrides, failed", [
    ({"evidence": [{"chunk_id": "c1", "document_id": "d1", "document": "x", "quote": "Loans need a guarantor."}]},
     "evidence_found"),
    ({"answer": "It must not exceed 60% of monthly income."}, "numbers_supported"),
    ({"question": "According to the passage, what is the FOIR limit?"}, "self_contained"),
    ({"question": "What does Lending_Policy_Handbook say about FOIR?"}, "self_contained"),
    ({"question": "Where can I find the FOIR rules in the playbook?"}, "self_contained"),
    ({"question": "Which section explains the household income limit, Part C?"}, "self_contained"),
    ({"question": "What is the highest FOIR allowed for a household?"}, "duplicate"),
    ({"category": "multi_passage"}, "uses_both_passages"),
])
def test_useless_drafts_are_discarded(overrides, failed):
    draft = _draft(**overrides)
    checks, keep = drafting.run_checks(draft, [P1, P2], existing_questions=["What is the maximum FOIR allowed for a household?"]
                                       if failed == "duplicate" else [], document_names=[P1.document])
    assert not keep
    assert any(c["name"] == failed and c["ok"] is False for c in checks)


def test_cross_document_draft_needs_evidence_from_both_documents():
    reply = {"question": "Who checks income before a loan is approved, and what is the FOIR limit?",
             "answer": "A field officer verifies income on a home visit; FOIR must not exceed 50%.",
             "evidence": [{"passage": 1, "quote": "must not exceed 50% of its monthly income"},
                          {"passage": 2, "quote": "Field officers verify income on a home visit"}]}
    draft = drafting.draft_from_reply("cross_document", "", reply, [P1, P2])
    checks, keep = drafting.run_checks(draft, [P1, P2], [])
    assert keep and {e["document_id"] for e in draft.evidence} == {"d1", "d2"}


def test_conversation_and_unanswerable_replies():
    conv = drafting.draft_from_reply("conversation", "", {
        "first_question": "What is FOIR?", "first_answer": "The Fixed Obligation to Income Ratio.",
        "question": "What is the limit for it?", "answer": "50% of monthly income.",
        "evidence": [{"passage": 1, "quote": "must not exceed 50% of its monthly income"}]}, [P1])
    assert conv.turns[0] == {"role": "user", "content": "What is FOIR?"} and conv.answer_type == "numeric"
    out = drafting.draft_from_reply("unanswerable", "out_of_scope",
                                    {"question": "What is the penalty for late FOIR reports?", "why": "no penalty stated"}, [P1])
    assert out.should_abstain and out.answer_type == "abstention" and out.checks[0]["ok"] is None
    assert drafting.draft_from_reply("fact", "", {"question": "Q?"}, [P1]) is None
    assert drafting.parse_reply("not json") is None


def test_prompts_name_the_task_and_label_documents():
    prompt = drafting.build_prompt("cross_document", "", [P1, P2])
    assert "[Passage 1] (document A)" in prompt and "[Passage 2] (document B)" in prompt
    assert "Hinglish" in drafting.build_prompt("messy", "hinglish", [P1])
    assert "wrongly assumes" in drafting.build_prompt("unanswerable", "false_premise", [P1])


# ── export / runner ─────────────────────────────────────────────────────────

def test_export_produces_valid_golden_examples_and_skips_unapproved():
    eval_set = SimpleNamespace(organization_id=uuid4(), version=2, status="frozen")
    case = lambda **kw: SimpleNamespace(**{  # noqa: E731
        "key": "fact-001", "category": "fact", "question": "Q?", "turns": [], "expected_answer": "A.",
        "acceptable_answers": [], "evidence": [{"document_id": "d1", "document": "a.pdf", "quote": "A is so.",
                                                "pages": [1], "chunk_id": "c1"}],
        "must_cite": True, "answer_type": "factual", "should_abstain": False, "status": "approved",
        "variant": "", "origin": "generated", "reviewed_at": None, **kw})
    examples = service.export_examples(eval_set, [
        case(), case(key="conversation-001", category="conversation",
                     turns=[{"role": "user", "content": "What is FOIR?"}, {"role": "assistant", "content": "A ratio."}]),
        case(key="fact-002", status="draft"),
    ])
    assert [e["id"] for e in examples] == ["fact-001", "conversation-001"]
    parsed = [GoldenExample.model_validate(e) for e in examples]
    assert parsed[1].turns[1].role == "assistant" and parsed[1].category == "conversation"
    assert "chunk_id" not in examples[0]["evidence"][0], "chunk ids change on re-chunking; evidence is text"


def test_runner_reports_per_category():
    legacy = GoldenExample(id="x", tenant="t", question="Q?", should_abstain=True, answer_type="abstention")
    assert example_category(legacy) == "unanswerable"
    cases = [EvaluationCaseResult(example_id="a", category="fact", answer_correctness=1.0),
             EvaluationCaseResult(example_id="b", category="fact", answer_correctness=0.0),
             EvaluationCaseResult(example_id="c", category="conversation", answer_correctness=1.0)]
    breakdown = category_breakdown(cases)
    assert breakdown["fact"]["answer_correctness"] == 0.5 and breakdown["fact"]["count"] == 2.0
    assert breakdown["conversation"]["answer_correctness"] == 1.0


async def test_live_runner_replays_earlier_turns():
    from app.evaluation.live_runner import _replay_turns
    from app.services.generation.conversation_manager import InMemoryConversationStore

    store = InMemoryConversationStore()
    example = GoldenExample(id="conversation-001", tenant=str(uuid4()), question="What is the limit for it?",
                            expected_answer="50%", evidence=[{"document": "a.pdf", "quote": "50%"}],
                            turns=[{"role": "user", "content": "What is FOIR?"},
                                   {"role": "assistant", "content": "A ratio."}])
    conversation_id = await _replay_turns(None, store, example, uuid4())
    conv = await store.get_owned(None, conversation_id, organization_id=None, user_id="evaluation:conversation-001")
    assert [m["role"] for m in await store.recent_history(None, conv, 3)] == ["user", "assistant"]
    assert await _replay_turns(None, store, example.model_copy(update={"turns": []}), uuid4()) is None


# ── database: drafting run and review API ───────────────────────────────────

SENTENCES = [
    "Every member attends the weekly centre meeting before any loan is disbursed to the group.",
    "The group leader collects repayments and deposits them at the branch within one working day.",
    "A household may hold loans from at most two microfinance lenders at the same time.",
    "Credit bureau checks are run for every applicant before the loan proposal goes to the branch manager.",
    "Grievances are acknowledged within 3 days and resolved within 30 days of receipt.",
    "Interest is charged on a reducing balance and the annual rate is disclosed in the loan card.",
]


def _passage_text(i: int, doc: int) -> str:
    filler = (" Staff explain this rule to members in the local language during the training session, and the "
              "branch keeps a signed record of that explanation together with the loan file for later audits.")
    return f"Section {doc}.{i}. " + SENTENCES[(i + doc) % len(SENTENCES)] + filler


def _fake_complete(prompt: str) -> str:
    passages = re.findall(r"\[Passage (\d)\][^\n]*\n(.*?)(?=\n\n\[Passage|\n\nTask)", prompt, re.DOTALL)
    first = {n: re.split(r"(?<=\.)\s", body.strip())[1] for n, body in passages}
    tag = " ".join(uuid4().hex[i:i + 4] for i in (0, 4, 8))  # distinct words: never near-duplicates
    if "do NOT answer" in prompt:
        return json.dumps({"question": f"What bonus does a branch get for zero arrears {tag}?", "why": "not stated"})
    if "two-turn" in prompt:
        return json.dumps({"first_question": f"What happens at the centre meeting {tag}?", "first_answer": "Members meet.",
                           "question": f"And who leads it {tag}?", "answer": first["1"],
                           "evidence": [{"passage": 1, "quote": first["1"]}]})
    evidence = [{"passage": int(n), "quote": q} for n, q in first.items()]
    return json.dumps({"question": f"What is the rule on {tag} for members?",
                       "answer": " ".join(first.values()), "evidence": evidence})


@pytest.fixture
async def org_with_documents():
    from app.core.config import settings
    from app.db.session import engine
    from tests.direct_db import direct_session
    from app.models.document import Chunk, Document
    from app.models.organization import Organization
    from app.models.tenancy import AuditEvent
    from app.models.user import User

    await engine.dispose()
    try:
        async with direct_session() as db:
            await db.execute(text("SELECT 1 FROM eval_sets LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")

    tag = uuid4().hex[:10]
    orgs = [Organization(id=uuid4(), name=f"e-{tag}-{i}", slug=f"e-{tag}-{i}", display_name="E") for i in range(2)]
    admins = [User(id=uuid4(), email=f"e{i}-{tag}@example.invalid", username=f"e{i}-{tag}", hashed_password="x",
                   organization_id=orgs[i].id, role="admin") for i in range(2)]
    bases = [general_base_row(org.id) for org in orgs]
    docs = [Document(id=uuid4(), organization_id=orgs[0].id, knowledge_base_id=bases[0].id, filename=f"Manual-{d}.pdf",
                     original_filename=f"Manual-{d}.pdf", file_path="/dev/null", file_size_bytes=1,
                     file_hash=f"{tag}{d}", doc_type="policy", status="completed") for d in range(2)]
    dims = settings.embedding_dimensions
    chunks = [Chunk(id=uuid4(), document_id=docs[d].id, organization_id=docs[d].organization_id, chunk_index=i, page_numbers=[i + 1],
                    content=_passage_text(i, d),
                    embedding=[0.01 * (i + 1 + d)] + [0.1] * (dims - 1))
              for d in range(2) for i in range(6)]
    async with direct_session() as db:
        db.add_all(orgs)
        await db.flush()
        db.add_all(bases)
        await db.flush()
        db.add_all(admins + docs)
        await db.flush()
        db.add_all(chunks)
        await db.commit()
    yield SimpleNamespace(org=orgs[0].id, other_org=orgs[1].id, admin=admins[0], other_admin=admins[1], docs=docs)
    async with direct_session() as db:
        await db.execute(delete(AuditEvent).where(AuditEvent.organization_id.in_([o.id for o in orgs])))
        await db.execute(delete(Document).where(Document.id.in_([d.id for d in docs])))
        await db.execute(delete(User).where(User.id.in_([u.id for u in admins])))
        await db.execute(delete(Organization).where(Organization.id.in_([o.id for o in orgs])))
        await db.commit()
    await engine.dispose()


def _client(user):
    from app.api.dependencies.auth import get_current_admin_user
    from app.main import app

    app.dependency_overrides[get_current_admin_user] = lambda: user
    authorize_as(app, user)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_draft_review_freeze_export_end_to_end(org_with_documents):
    from tests.direct_db import direct_session
    from app.main import app
    from app.models.evaluation import EvalCase

    t = org_with_documents
    try:
        async with _client(t.admin) as client:
            created = (await client.post("/api/v1/evaluation/sets", json={"name": "Lending v1", "target_size": 14})).json()
            assert created["version"] == 1 and sum(c["target"] for c in created["categories"]) == 14

            async with direct_session() as db:
                progress = await service.generate_drafts(db, __import__("uuid").UUID(created["id"]), t.org,
                                                         complete=_complete_async, seed=7)
            assert progress["written"] >= 14 and progress["calls"] <= progress["wanted"] * drafting.MAX_CALLS_FACTOR + 5

            detail = (await client.get(f"/api/v1/evaluation/sets/{created['id']}")).json()
            assert detail["generation"]["state"] == "done"
            assert {d["document"] for d in detail["documents"] if d["draft"]} == {"Manual-0.pdf", "Manual-1.pdf"}
            drafted = {c["category"]: c["draft"] for c in detail["categories"]}
            assert drafted["cross_document"] >= 1 and drafted["conversation"] >= 1 and drafted["unanswerable"] >= 1

            listing = (await client.get(f"/api/v1/evaluation/sets/{created['id']}/cases",
                                        params={"status": "draft", "limit": 200})).json()
            assert listing["total"] == progress["written"]

            # Review: evidence is highlighted in its passage; a made-up quote is refused.
            fact = next(c for c in listing["cases"] if c["category"] == "fact")
            case = (await client.get(f"/api/v1/evaluation/cases/{fact['id']}")).json()
            assert case["passages"] and case["passages"][0]["highlights"]
            bad = await client.patch(f"/api/v1/evaluation/cases/{fact['id']}",
                                     json={"evidence": [{"chunk_id": case["passages"][0]["chunk_id"],
                                                         "quote": "Loans are free of interest."}]})
            assert bad.status_code == 422
            edited = (await client.patch(f"/api/v1/evaluation/cases/{fact['id']}", json={
                "question": "  Who collects   repayments? ", "status": "approved"})).json()
            assert edited["question"] == "Who collects repayments?" and edited["status"] == "approved"

            # Approving without evidence is refused.
            no_evidence = await client.patch(f"/api/v1/evaluation/cases/{fact['id']}", json={"evidence": [], "status": "approved"})
            assert no_evidence.status_code == 422

            # Another organization's admin sees nothing.
            async with _client(t.other_admin) as other:
                assert (await other.get(f"/api/v1/evaluation/cases/{fact['id']}")).status_code == 404
                assert (await other.get(f"/api/v1/evaluation/sets/{created['id']}")).status_code == 404

            app.dependency_overrides.clear()
            async with _client(t.admin) as client2:
                blocked = await client2.post(f"/api/v1/evaluation/sets/{created['id']}/freeze")
                assert blocked.status_code == 409 and "review decision" in blocked.json()["detail"]
                for item in listing["cases"]:
                    decision = "approved" if item["category"] != "messy" else "rejected"
                    r = await client2.patch(f"/api/v1/evaluation/cases/{item['id']}", json={"status": decision})
                    assert r.status_code == 200, r.text
                frozen = (await client2.post(f"/api/v1/evaluation/sets/{created['id']}/freeze")).json()
                assert frozen["status"] == "frozen"
                locked = await client2.patch(f"/api/v1/evaluation/cases/{fact['id']}", json={"status": "rejected"})
                assert locked.status_code == 409

                export = await client2.get(f"/api/v1/evaluation/sets/{created['id']}/export")
                assert export.status_code == 200 and "golden-set-v1-" in export.headers["content-disposition"]
                examples = [GoldenExample.model_validate_json(line) for line in export.text.splitlines()]
                assert len(examples) == frozen["totals"]["approved"]
                assert all(e.tenant == str(t.org) for e in examples)
                assert any(e.turns for e in examples) and any(e.should_abstain for e in examples)

                # A new version starts from the approved cases of the frozen one.
                v2 = (await client2.post("/api/v1/evaluation/sets", json={"copy_from": created["id"]})).json()
                assert v2["version"] == 2 and v2["totals"]["approved"] == frozen["totals"]["approved"]

        async with direct_session() as db:
            origins = set((await db.execute(select(EvalCase.origin).where(EvalCase.organization_id == t.org))).scalars())
            assert origins == {"generated", "imported"}
    finally:
        app.dependency_overrides.clear()


async def _complete_async(prompt: str) -> str:
    return _fake_complete(prompt)


async def test_import_marks_reviewed_examples_approved(org_with_documents):
    from tests.direct_db import direct_session

    t = org_with_documents
    async with direct_session() as db:
        eval_set = await service.create_set(db, organization_id=t.org, user_id=t.admin.id, name="v1")
        added = await service.import_examples(db, eval_set, [
            {"id": "DRAFT-001", "question": "Q one?", "expected_answer": "A.", "answer_type": "list",
             "evidence": [{"document": "Manual-0.pdf", "quote": SENTENCES[0]}]},
            {"id": "DRAFT-002", "question": "Q two?", "should_abstain": True, "answer_type": "abstention"},
            {"id": "DRAFT-001", "question": "duplicate id"},
        ], t.admin.id)
        assert added == 2
        summary = await service.summary(db, eval_set)
        by = {c["category"]: c["approved"] for c in summary["categories"]}
        assert by["list"] == 1 and by["unanswerable"] == 1
