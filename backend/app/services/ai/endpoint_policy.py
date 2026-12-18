"""SSRF guard for model endpoints supplied by tenants.

Checked twice: when the URL is saved (``validate_tenant_endpoint``) and on
every call (``pin``). The call-time check resolves the name again, rejects
it if any address is private, and returns a URL that connects to the
checked address, so a name re-pointed at an internal host after it was
saved (DNS rebinding) is never reached.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Optional
from urllib.parse import urlparse

from app.core.config import settings


class EndpointNotAllowed(ValueError):
    pass


def _is_private(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def _check_shape(url: str):
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise EndpointNotAllowed("Endpoint must be an http(s) URL with a host")
    if parsed.username or parsed.password:
        raise EndpointNotAllowed("Put credentials in the API key field, not the URL")
    return parsed


async def _public_addresses(hostname: str, port: int) -> list[str]:
    """Every address the name resolves to, or EndpointNotAllowed if any is internal."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise EndpointNotAllowed("Endpoint host does not resolve") from exc
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or any(_is_private(address) for address in addresses):
        raise EndpointNotAllowed("Endpoint resolves to a private or internal address")
    return addresses


async def validate_tenant_endpoint(url: str) -> str:
    """Return the normalized URL, or raise EndpointNotAllowed.

    Every address the host resolves to is checked, so a public name that
    points at 169.254.169.254 or 10.x is rejected too.
    """
    parsed = _check_shape(url)
    if settings.ai_allow_private_tenant_endpoints:
        return url.strip().rstrip("/")
    if parsed.scheme != "https":
        raise EndpointNotAllowed("Endpoint must use https")
    await _public_addresses(parsed.hostname, parsed.port or 443)
    return url.strip().rstrip("/")


class Pinned:
    """A request target resolved and checked just now."""

    def __init__(self, url: str, host: Optional[str], sni_hostname: Optional[str]) -> None:
        self.url = url
        self.host = host  # Host header to send, or None to keep the URL's
        self.sni_hostname = sni_hostname  # TLS name to verify, or None


async def pin(url: str) -> Pinned:
    """Re-check a tenant endpoint at call time and fix the address it connects to.

    The returned URL names the checked IP; the Host header and the TLS name
    stay the original host, so virtual hosting and certificate checks work.
    """
    parsed = _check_shape(url)
    if settings.ai_allow_private_tenant_endpoints:
        return Pinned(url, None, None)
    if parsed.scheme != "https":
        raise EndpointNotAllowed("Endpoint must use https")
    hostname = parsed.hostname
    address = (await _public_addresses(hostname, parsed.port or 443))[0]
    try:
        ipaddress.ip_address(hostname)
        literal = True
    except ValueError:
        literal = False
    if literal:
        return Pinned(url, None, None)
    port = f":{parsed.port}" if parsed.port else ""
    netloc = (f"[{address}]" if ":" in address else address) + port
    return Pinned(parsed._replace(netloc=netloc).geturl(), f"{hostname}{port}", hostname)
