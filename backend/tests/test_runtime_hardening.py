"""Phase 6g.1: hidden surfaces at runtime.

* caches never shared between organizations (exact LLM cache, query
  embeddings, conversation context);
* tenant model endpoints re-checked and pinned on every call;
* the detailed health check for platform staff only;
* security headers on every response;
* no email address in logs;
* queued document jobs checked against their organization.
"""
from __future__ import annotations

import base64
import hashlib
import socket
from uuid import uuid4

import pytest
from loguru import logger

from app.api import route_policy as rp
from app.services.ai import endpoint_policy, http as ai_http
from app.services.ai.types import ChatMessage, ModelSpec, ProviderError
from tests.canary import bearer
from tests.test_tenant_isolation import http, world  # noqa: F401  (fixtures)


# ── caches ──────────────────────────────────────────────────────────────────

class _Client:
    label = "test:model"


def _chain(organization_id):
    from app.services.ai.registry import ChatChain

    return ChatChain([_Client()], 0.0, 100, "platform", organization_id)


def test_the_same_prompt_is_cached_apart_for_each_organization():
    from app.services.generation.llm_service import _cache_key

    messages = [ChatMessage("user", "What is the repayment rate?")]
    a = _cache_key(_chain("org-a"), None, messages, 0.0, 100, False)
    b = _cache_key(_chain("org-b"), None, messages, 0.0, 100, False)
    assert a != b
    assert a.startswith("llm_cache:org-a:") and b.startswith("llm_cache:org-b:")


async def test_a_chain_for_no_organization_never_touches_the_cache(monkeypatch):
    from app.services.generation import llm_service as module

    touched = []

    async def _get(key):
        touched.append(("get", key))

    async def _set(key, result):
        touched.append(("set", key))

    class _Answering(_Client):
        async def complete(self, *_args, **_kwargs):
            from app.services.ai.types import ChatResult
            return ChatResult("an answer", "model", "test")

    from app.services.ai.registry import ChatChain

    monkeypatch.setattr(module, "_cache_get", _get)
    monkeypatch.setattr(module, "_cache_set", _set)
    result = await module.llm_service.complete(
        "hello", chain=ChatChain([_Answering()], 0.0, 100, "platform"), timeout=5.0)
    assert result.text == "an answer"
    assert touched == []

    await module.llm_service.complete(
        "hello", chain=ChatChain([_Answering()], 0.0, 100, "platform", "org-a"), timeout=5.0)
    assert [kind for kind, _ in touched] == ["get", "set"]


def test_an_override_chain_is_bound_to_the_asking_organization():
    chain = _chain(None).for_organization("org-a")
    assert chain.organization_id == "org-a"
    assert _chain(None).organization_id is None


def test_query_embeddings_are_cached_per_organization():
    from app.services.embedding.embedding_service import EmbeddingService

    service = EmbeddingService()
    a = service._query_cache_key("Repayment  RATE", "org-a")
    b = service._query_cache_key("repayment rate", "org-b")
    assert ":org-a:" in a and ":org-b:" in b
    assert a.rsplit(":", 1)[1] == b.rsplit(":", 1)[1]  # same normalized query
    with pytest.raises(ValueError):
        service._query_cache_key("repayment rate", None)


def test_conversation_context_keys_carry_the_organization():
    from app.services.generation.context_manager import ContextManager

    assert ContextManager._key("org-a", "c1") == "ctx:org-a:c1"
    assert ContextManager._key("org-a", "c1") != ContextManager._key("org-b", "c1")
    with pytest.raises(ValueError):
        ContextManager._key(None, "c1")


# ── tenant endpoints: checked and pinned at call time ───────────────────────

def _resolving_to(monkeypatch, *addresses: str):
    async def _getaddrinfo(host, port, type=0):  # noqa: A002 - mirrors the stdlib name
        if not addresses:
            raise socket.gaierror("no such host")
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, type, 6, "", (a, port))
                for a in addresses]

    class _Loop:
        getaddrinfo = staticmethod(_getaddrinfo)

    monkeypatch.setattr(endpoint_policy.asyncio, "get_running_loop", lambda: _Loop())
    monkeypatch.setattr(endpoint_policy.settings, "ai_allow_private_tenant_endpoints", False)


async def test_a_name_that_turns_private_after_it_was_saved_is_refused_at_call_time(monkeypatch):
    _resolving_to(monkeypatch, "93.184.216.34")
    assert await endpoint_policy.validate_tenant_endpoint("https://llm.example.com/v1")

    for internal in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "fd00::1"):
        _resolving_to(monkeypatch, "93.184.216.34", internal)
        with pytest.raises(endpoint_policy.EndpointNotAllowed):
            await endpoint_policy.pin("https://llm.example.com/v1/chat/completions")


async def test_a_pinned_call_goes_to_the_checked_address_under_the_original_name(monkeypatch):
    _resolving_to(monkeypatch, "93.184.216.34")
    target = await endpoint_policy.pin("https://llm.example.com:8443/v1/chat/completions?x=1")
    assert target.url == "https://93.184.216.34:8443/v1/chat/completions?x=1"
    assert target.host == "llm.example.com:8443"
    assert target.sni_hostname == "llm.example.com"

    _resolving_to(monkeypatch, "2606:2800:220:1:248:1893:25c8:1946")
    target = await endpoint_policy.pin("https://llm.example.com/v1")
    assert target.url == "https://[2606:2800:220:1:248:1893:25c8:1946]/v1"


async def test_plain_http_and_credentials_in_the_url_are_refused_at_call_time(monkeypatch):
    _resolving_to(monkeypatch, "93.184.216.34")
    for url in ("http://llm.example.com/v1", "https://user:pw@llm.example.com/v1"):
        with pytest.raises(endpoint_policy.EndpointNotAllowed):
            await endpoint_policy.pin(url)


async def test_the_transport_refuses_and_never_connects_for_an_internal_endpoint(monkeypatch):
    _resolving_to(monkeypatch, "10.1.2.3")
    connected = []
    monkeypatch.setattr(ai_http, "_pinned_client", lambda host: connected.append(host))
    with pytest.raises(ProviderError) as refused:
        await ai_http.post_json("tenant:model", "https://llm.example.com/v1/chat/completions",
                                json={}, headers={}, timeout=5.0, guard=True)
    assert refused.value.retryable is False
    assert connected == []


async def test_the_transport_sends_to_the_pinned_address_with_the_original_host(monkeypatch):
    _resolving_to(monkeypatch, "93.184.216.34")
    sent = {}

    class _Response:
        status_code = 200

        def json(self):
            return {"ok": True}

    class _Recorder:
        async def request(self, method, url, **kwargs):
            sent.update(method=method, url=url, **kwargs)
            return _Response()

    monkeypatch.setattr(ai_http, "_pinned_client", lambda host: _Recorder())
    await ai_http.post_json("tenant:model", "https://llm.example.com/v1/chat/completions",
                            json={"a": 1}, headers={"Authorization": "Bearer k"}, timeout=5.0, guard=True)
    assert sent["url"] == "https://93.184.216.34/v1/chat/completions"
    assert sent["headers"]["Host"] == "llm.example.com"
    assert sent["headers"]["Authorization"] == "Bearer k"
    assert sent["extensions"] == {"sni_hostname": "llm.example.com"}


def test_only_tenant_configured_models_are_pinned():
    from app.services.ai import registry

    tenant = registry.TenantAISettings.model_validate(
        {"chat": {"provider": "openai", "model": "gpt-test", "base_url": "https://llm.example.com/v1"}})
    chain = registry.build_chain(tenant, "org-a")
    assert chain.primary.spec.untrusted_endpoint is True
    assert ModelSpec("openai", "gpt-test").untrusted_endpoint is False


# ── detailed health ─────────────────────────────────────────────────────────

def test_detailed_health_is_registered_for_platform_staff():
    policy = rp.ROUTE_POLICIES[f"GET {rp.V1}/health/detailed"]
    assert policy.access == rp.Access.PLATFORM
    assert policy.findings == ()


async def test_detailed_health_refuses_tenants_and_answers_staff(world, http):
    url = f"{rp.V1}/health/detailed"
    assert (await http.get(url, headers=bearer(world.acme.owner))).status_code == 403
    staff = await http.get(url, headers=bearer(world.platform))
    assert staff.status_code == 200
    assert "checks" in staff.json()


# ── security headers ────────────────────────────────────────────────────────

def test_the_inline_theme_script_is_allowed_by_its_hash(tmp_path):
    from app.middleware.security_headers import content_security_policy, inline_script_hashes

    body = "\n  (function () { document.documentElement.dataset.x = '1'; })();\n"
    page = tmp_path / "index.html"
    page.write_bytes(("<html><head><script>" + body.replace("\n", "\r\n") + "</script>"
                      '<script type="module" src="/assets/app.js"></script></head></html>').encode())
    expected = "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"
    assert inline_script_hashes(page) == [expected]
    policy = content_security_policy([expected])
    assert f"script-src 'self' {expected}" in policy
    assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy
    assert "unsafe-eval" not in policy and "script-src 'self' 'unsafe-inline'" not in policy


def test_branding_keeps_its_sandbox_and_hsts_follows_https():
    from app.middleware.security_headers import BRANDING_POLICY, headers_for

    branding = headers_for("/uploads/branding/logo.svg", csp="app-policy", hsts=False)
    assert branding["Content-Security-Policy"] == BRANDING_POLICY
    assert "Strict-Transport-Security" not in branding
    app = headers_for("/documents", csp="app-policy", hsts=True)
    assert app["Content-Security-Policy"] == "app-policy"
    assert app["Strict-Transport-Security"].startswith("max-age=31536000")
    assert app["X-Frame-Options"] == "DENY" and app["X-Content-Type-Options"] == "nosniff"


async def test_every_response_carries_the_headers(world, http):
    for response in (await http.get(f"{rp.V1}/health"),
                     await http.get(f"{rp.V1}/auth/me"),  # a refusal too
                     await http.get(f"{rp.V1}/no-such-route")):
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "microphone=(self)" in response.headers["permissions-policy"]


# ── logs ────────────────────────────────────────────────────────────────────

def test_no_email_address_reaches_a_log_line():
    from app.core import log_redaction

    log_redaction.install()
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(str(message)),
                      format=log_redaction.formatter("{message}"), diagnose=False, backtrace=False)
    try:
        logger.info("Invitation sent to jane.doe@birch.example.co.uk")
        logger.bind(who="ops+alerts@acme.example").info("bound {}", "value")
        try:
            raise ValueError("SMTP refused recipient kwame@cobalt.example {braces} <module>")
        except ValueError:
            logger.exception("Email failed for a.b@c.io")
    finally:
        logger.remove(sink)
    text = "".join(lines)
    assert "@" not in text.replace("[email]", "")
    assert text.count("[email]") >= 3
    assert "{braces} <module>" in text  # traceback text printed verbatim, not as markup


def test_call_sites_log_ids_not_addresses():
    import pathlib
    import re

    pattern = re.compile(r"logger\.\w+\(.*\{[^}]*email[^}]*\}")
    offenders = [
        f"{path}:{number}"
        for path in pathlib.Path("app").rglob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


# ── queued document jobs ────────────────────────────────────────────────────

async def test_a_job_runs_only_for_its_own_active_organization(world):
    from app.workers.document_worker import SUSPENDED, _refusal

    acme, birch, cobalt = world.acme, world.birch, world.cobalt
    named = {"organization_id": str(acme.org.id)}
    assert await _refusal(acme.document.id, named) is None
    assert await _refusal(acme.document.id, {}) is None  # queued before jobs named one
    assert await _refusal(acme.document.id, {"organization_id": str(birch.org.id)}) is not None
    assert await _refusal(uuid4(), named) is not None
    assert await _refusal(cobalt.document.id, {"organization_id": str(cobalt.org.id)}) == SUSPENDED


async def test_a_refused_job_is_dropped_without_work(world, monkeypatch):
    from app.workers import document_worker

    calls = []

    class _Redis:
        async def xack(self, *args):
            calls.append(("xack", args[-1]))

        async def incr(self, key):
            calls.append(("incr", key.rsplit(":", 1)[1]))

    async def _never(*_args, **_kwargs):
        raise AssertionError("a refused job must not be processed")

    monkeypatch.setattr(document_worker.document_processor, "process_document", _never)
    await document_worker._process_message(_Redis(), "1-0", {
        "document_id": str(world.acme.document.id), "organization_id": str(world.birch.org.id),
        "operation": "process", "attempt": "0"})
    assert calls == [("xack", "1-0"), ("incr", "dropped")]


def test_jobs_must_name_their_organization():
    import inspect

    from app.services.document_processing.job_queue import DocumentJobQueue

    parameter = inspect.signature(DocumentJobQueue.enqueue).parameters["organization_id"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty

