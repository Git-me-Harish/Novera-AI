"""Security headers on every response.

The web app and the API share one origin, so one policy covers both:

- A Content-Security-Policy that allows scripts only from this origin plus
  the inline theme script in index.html, pinned by its hash. Styles allow
  inline because React sets style attributes. Blob frames and media serve
  the in-app PDF viewer and voice input.
- frame-ancestors 'none' (and X-Frame-Options for old browsers): the app is
  never framed, which stops clickjacking.
- HSTS where cookies are marked Secure (that is, behind HTTPS).
- Branding files keep their own, stricter sandbox policy: a logo may be an
  SVG, which opened directly is a document that could run script.
"""
from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import Iterable, Optional

from starlette.types import ASGIApp, Message, Receive, Scope, Send

BRANDING_PREFIX = "/uploads/branding/"
BRANDING_POLICY = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
# FastAPI's interactive docs (debug only) load their UI from a CDN.
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)


def inline_script_hashes(index_html: Optional[Path]) -> list[str]:
    """CSP hash sources for every inline script in the built index.html."""
    if index_html is None or not index_html.exists():
        return []
    # Browsers hash the script text after the HTML parser has turned CRLF
    # line endings into LF, so hash the same text.
    html = index_html.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return [
        "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"
        for body in _INLINE_SCRIPT.findall(html)
    ]


def content_security_policy(script_hashes: Iterable[str]) -> str:
    scripts = " ".join(["'self'", *script_hashes])
    return "; ".join([
        "default-src 'self'",
        f"script-src {scripts}",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "media-src 'self' blob:",
        "frame-src 'self' blob:",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def headers_for(path: str, *, csp: str, hsts: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), geolocation=(), payment=(), usb=(), microphone=(self)",
        "Cross-Origin-Opener-Policy": "same-origin",
        "X-Frame-Options": "DENY",
    }
    if hsts:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith(BRANDING_PREFIX):
        headers["Content-Security-Policy"] = BRANDING_POLICY
        headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not path.startswith(DOCS_PATHS):
        headers["Content-Security-Policy"] = csp
    return headers


class SecurityHeadersMiddleware:
    """Pure ASGI, so streamed chat responses are not buffered."""

    def __init__(self, app: ASGIApp, *, index_html: Optional[Path], hsts: bool) -> None:
        self.app = app
        self.hsts = hsts
        self.csp = content_security_policy(inline_script_hashes(index_html))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = headers_for(scope.get("path", ""), csp=self.csp, hsts=self.hsts)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                ours = {name.lower().encode("latin-1"): value.encode("latin-1")
                        for name, value in extra.items()}
                kept = [(name, value) for name, value in message.get("headers", [])
                        if name.lower() not in ours]
                message = {**message, "headers": [*kept, *ours.items()]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
