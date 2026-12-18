"""Keeping one busy organization from slowing down the others.

Two mechanisms:

* ``OrganizationSlots``: how many answers one organization may have in
  preparation at the same moment, across every server. Each answer holds a
  lease in a Redis sorted set; a lease that is never released (a crashed
  process) expires on its own, so slots cannot leak.
* ``FairGate``: the model calls one process makes at a time are limited
  (``LLM_MAX_CONCURRENCY``). When calls are waiting, a freed slot goes to the
  next organization in turn, not to whoever queued first, so a tenant that
  sends fifty questions at once delays another tenant's question by at most
  one call instead of fifty.
"""
from __future__ import annotations

import asyncio
import secrets
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

from app.core.redis_manager import redis_manager


class LimiterUnavailable(RuntimeError):
    """The shared limiter could not be consulted (Redis unreachable)."""


# ── answers in preparation, per organization ─────────────────────────────────

_ACQUIRE = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[4]) then
  return 0
end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[3])
redis.call('EXPIRE', KEYS[1], ARGV[5])
return 1
"""

# Longer than any answer takes; a lease outliving its answer only means the
# slot comes back a little late.
LEASE_SECONDS = 180


class OrganizationSlots:
    def key(self, organization_id: Any, kind: str = "chat") -> str:
        return f"inflight:{organization_id}:{kind}"

    async def acquire(self, organization_id: Any, limit: int, kind: str = "chat") -> Optional[str]:
        """A lease token, or None when the organization is at its limit.

        Raises LimiterUnavailable when Redis cannot be used. Without Redis
        (development) the in-process fallback counts this process only.
        """
        token = f"{time.time():.6f}:{secrets.token_hex(6)}"
        now = time.time()
        if not redis_manager.is_redis_active:
            return await self._acquire_fallback(organization_id, limit, kind, token)
        try:
            granted = await redis_manager._client.eval(
                _ACQUIRE, 1, self.key(organization_id, kind),
                now, now + LEASE_SECONDS, token, int(limit), LEASE_SECONDS + 5,
            )
        except Exception as exc:
            raise LimiterUnavailable(type(exc).__name__) from exc
        return token if int(granted) == 1 else None

    async def release(self, organization_id: Any, token: str, kind: str = "chat") -> None:
        """Never raises: an unreleased lease expires on its own."""
        if not redis_manager.is_redis_active:
            leases = _fallback_leases.get(self.key(organization_id, kind))
            if leases is not None:
                leases.pop(token, None)
            return
        try:
            await redis_manager._client.zrem(self.key(organization_id, kind), token)
        except Exception:
            pass

    async def in_use(self, organization_id: Any, kind: str = "chat") -> int:
        if not redis_manager.is_redis_active:
            return len(self._live(self.key(organization_id, kind)))
        key = self.key(organization_id, kind)
        try:
            await redis_manager._client.zremrangebyscore(key, "-inf", time.time())
            return int(await redis_manager._client.zcard(key))
        except Exception:
            return 0

    async def _acquire_fallback(self, organization_id: Any, limit: int, kind: str,
                                token: str) -> Optional[str]:
        leases = self._live(self.key(organization_id, kind))
        if len(leases) >= limit:
            return None
        leases[token] = time.time() + LEASE_SECONDS
        return token

    @staticmethod
    def _live(key: str) -> dict[str, float]:
        leases = _fallback_leases.setdefault(key, {})
        now = time.time()
        for token in [t for t, expires in leases.items() if expires <= now]:
            del leases[token]
        return leases


_fallback_leases: dict[str, dict[str, float]] = {}
organization_slots = OrganizationSlots()


# ── model calls in this process, taken in turn ───────────────────────────────

class FairGate:
    """A semaphore that serves waiting organizations round-robin."""

    def __init__(self, capacity: int) -> None:
        self.capacity = max(1, int(capacity))
        self._busy = 0
        # organization -> its waiting callers, in the order organizations
        # will be served; an organization moves to the back once served.
        self._waiting: OrderedDict[str, deque[asyncio.Future]] = OrderedDict()

    @property
    def busy(self) -> int:
        return self._busy

    def waiting(self, key: Optional[str] = None) -> int:
        if key is not None:
            return len(self._waiting.get(key, ()))
        return sum(len(queue) for queue in self._waiting.values())

    async def acquire(self, key: str) -> None:
        if self._busy < self.capacity and not self._waiting:
            self._busy += 1
            return
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting.setdefault(key, deque()).append(future)
        try:
            await future
        except asyncio.CancelledError:
            if future.done() and not future.cancelled():
                # Granted at the moment we were cancelled: pass the slot on.
                self.release()
            else:
                queue = self._waiting.get(key)
                if queue is not None and future in queue:
                    queue.remove(future)
                    if not queue:
                        del self._waiting[key]
            raise

    def release(self) -> None:
        while self._waiting:
            key, queue = next(iter(self._waiting.items()))
            future = queue.popleft()
            if queue:
                self._waiting.move_to_end(key)
            else:
                del self._waiting[key]
            if not future.done():
                future.set_result(None)  # the slot changes hands; busy is unchanged
                return
        self._busy = max(0, self._busy - 1)

    @asynccontextmanager
    async def slot(self, key: Optional[Any]) -> AsyncIterator[None]:
        await self.acquire(str(key or ""))
        try:
            yield
        finally:
            self.release()
