"""Speech to text for voice input, when the browser cannot transcribe.

Browsers transcribe speech themselves where they can (Chrome sends the audio
to Google's speech service, Safari to Apple's). That fails on networks that
block those services ("Voice input needs an internet connection" while the
app itself works), in browsers built without a speech service (Brave, Opera,
Vivaldi) and in Firefox. Then the browser records a short clip and this
module transcribes it with a model the organization can already use.

The organization's chain is tried in order, so a tenant's own audio-capable
model is used before the platform's (platform models are in the chain only
when the tenant allows platform fallback). Audio is never stored or logged.
"""
from __future__ import annotations

import base64
from dataclasses import replace
from typing import Any, Optional

import httpx
from loguru import logger

from . import http
from .chat import (
    _THINKING_RESERVE,
    GEMINI_DEFAULT_BASE,
    OPENAI_DEFAULT_BASE,
    ChatClient,
    _base,
    gemini_model_id,
    gemini_thinking_budget,
    gemini_thinking_level,
)
from .types import ProviderError

MAX_AUDIO_BYTES = 3_000_000  # ~90 s of 16 kHz mono WAV
AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4"}
OPENAI_TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"

_INSTRUCTION = (
    "Transcribe this recording of someone dictating a question to a workplace assistant. "
    "Return only the words spoken, with normal capitalisation and punctuation. "
    "Do not answer, translate, summarise or add anything. "
    "If nothing intelligible is said, return an empty string."
)


class TranscriptionUnavailable(Exception):
    """No model in the organization's chain can transcribe audio."""


def _can_transcribe(client: ChatClient) -> bool:
    if client.protocol == "gemini":
        return True
    # Only OpenAI itself serves /audio/transcriptions; most compatible gateways do not.
    return client.protocol == "openai" and client.spec.provider == "openai" and not client.spec.option("azure")


async def _gemini(client: ChatClient, audio: bytes, mime: str, language: Optional[str], timeout: float) -> str:
    spec = client.spec
    instruction = _INSTRUCTION + (f" The speaker's language is probably {language}." if language else "")
    config: dict = {"temperature": 0.0, "maxOutputTokens": 400}
    budget = gemini_thinking_budget(spec)
    if budget is not None:
        config["thinkingConfig"] = {"thinkingBudget": 0 if "pro" not in spec.model.lower() else budget}
        config["maxOutputTokens"] += config["thinkingConfig"]["thinkingBudget"]
    # Gemini 3+: transcription needs no reasoning, so the lowest level the model accepts.
    lowest = gemini_thinking_level(replace(spec, extra=(("thinking_level", "minimal"),)))
    if lowest is not None:
        config["thinkingConfig"] = {"thinkingLevel": lowest}
        config["maxOutputTokens"] += _THINKING_RESERVE[lowest]
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": instruction},
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio).decode()}},
            ],
        }],
        "generationConfig": config,
    }
    url = f"{_base(spec, GEMINI_DEFAULT_BASE)}/models/{gemini_model_id(spec.model)}:generateContent"
    data = await http.post_json(
        client.label, url, json=payload,
        headers={"Content-Type": "application/json", "x-goog-api-key": spec.api_key or ""},
        timeout=timeout,
    )
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


async def _openai(client: ChatClient, audio: bytes, mime: str, language: Optional[str], timeout: float) -> str:
    spec = client.spec
    extension = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a"}.get(mime, "wav")
    form = {"model": OPENAI_TRANSCRIBE_MODEL, "response_format": "json"}
    if language:
        form["language"] = language.split("-")[0]
    try:
        response = await http.client().post(
            f"{_base(spec, OPENAI_DEFAULT_BASE)}/audio/transcriptions",
            data=form,
            files={"file": (f"question.{extension}", audio, mime)},
            headers={"Authorization": f"Bearer {spec.api_key or ''}"},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise ProviderError(f"{client.label} request failed: {type(exc).__name__}",
                            provider=client.label, retryable=True) from exc
    if response.status_code >= 400:
        raise http.classify(client.label, response)
    return str(response.json().get("text") or "")


async def transcribe(audio: bytes, mime: str, clients: list[ChatClient], *,
                     language: Optional[str] = None, timeout: float = 30.0,
                     organization_id: Any = None) -> str:
    """Text spoken in ``audio``; raises TranscriptionUnavailable when no model can.

    A successful call is metered to ``organization_id`` when given.
    """
    capable = [c for c in clients if _can_transcribe(c)]
    if not capable:
        raise TranscriptionUnavailable()
    last: Optional[Exception] = None
    for client in capable:
        try:
            call = _gemini if client.protocol == "gemini" else _openai
            text = await call(client, audio, mime, language, timeout)
            from app.services.tenancy import metering

            metering.record_model_call(organization_id, metering.VOICE, client.label,
                                       billed_to=metering.payer_of(client))
            return " ".join(text.split()).strip().strip('"')
        except ProviderError as exc:
            logger.warning(f"Transcription failed on {client.label}: {type(exc).__name__}")
            last = exc
    raise TranscriptionUnavailable() from last


__all__ = ["MAX_AUDIO_BYTES", "AUDIO_TYPES", "TranscriptionUnavailable", "transcribe"]
