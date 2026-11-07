"""Asynchronous, bounded telemetry emitter (the producer side of ``POST /v1/events``).

A gateway must never slow a user request because the monitor is slow or down. The emitter keeps a
bounded buffer per shard; :meth:`Emitter.emit` only appends (O(1), never awaits). A background
task sends batches every ``flush_interval`` or when ``batch_size`` records are waiting, retries
with exponential backoff on network errors, ``429`` and ``503`` (honouring ``Retry-After``), and
when a buffer is full drops the **oldest** records and counts them (``dropped``): the monitor then
sees a gap, reports it as missing telemetry, and the loss is visible in metrics on both sides.

Records carry stable request ids, so a batch that was delivered but whose response was lost can be
resent safely: the engine treats the repeat as a duplicate.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sit.ops.sharding import shard_of

__all__ = ["Emitter"]

log = logging.getLogger("sit.ops.emitter")


class Emitter:
    def __init__(self, urls: Sequence[str], token_file: str | None = None,
                 batch_size: int = 500, flush_interval_s: float = 0.25,
                 max_buffer: int = 100_000, max_backoff_s: float = 10.0) -> None:  # fmt: skip
        if not urls:
            raise ValueError("at least one monitor URL is needed")
        self.urls = [u.rstrip("/") + "/v1/events" for u in urls]
        self.token_file = token_file
        self.batch_size = batch_size
        self.flush_interval_s = flush_interval_s
        self.max_backoff_s = max_backoff_s
        self.buffers: list[deque[Mapping[str, Any]]] = [deque(maxlen=max_buffer) for _ in urls]
        self.sent = 0
        self.dropped = 0
        self.failures = 0
        self.rejected = 0  #: records the monitor refused as invalid
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._stopping = False

    def emit(self, record: Mapping[str, Any]) -> None:
        i = shard_of(str(record["stream"]), len(self.buffers)) if len(self.buffers) > 1 else 0
        buf = self.buffers[i]
        if len(buf) == buf.maxlen:
            self.dropped += 1  # deque(maxlen) drops the oldest on append
        buf.append(record)
        if len(buf) >= self.batch_size:
            self._wake.set()

    def pending(self) -> int:
        return sum(len(b) for b in self.buffers)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self, timeout_s: float = 5.0) -> None:
        self._stopping = True
        self._wake.set()
        if self._task is not None:
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(self._task, timeout_s)

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.token_file:
            h["Authorization"] = f"Bearer {Path(self.token_file).read_text().strip()}"
        return h

    async def _run(self) -> None:
        import aiohttp

        backoff = [0.0] * len(self.buffers)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            while True:
                with contextlib.suppress(asyncio.TimeoutError):  # distinct class on 3.10
                    await asyncio.wait_for(self._wake.wait(), self.flush_interval_s)
                self._wake.clear()
                for i, buf in enumerate(self.buffers):
                    while buf:
                        n = min(len(buf), self.batch_size)
                        # take the batch out while it is in flight: records emitted meanwhile can
                        # then never evict part of it, and the batch is never confused with newer
                        # records (review 06: popleft(n) after an eviction discarded unsent ones)
                        batch = [buf.popleft() for _ in range(n)]
                        verdict, retry_after = await self._send(s, self.urls[i], batch)
                        if verdict == "retry":
                            self._put_back(buf, batch)
                            self.failures += 1
                            backoff[i] = min(max(backoff[i] * 2, 0.2), self.max_backoff_s)
                            wait = max(backoff[i], retry_after) * (0.5 + random.random())
                            if self._stopping:
                                break
                            await asyncio.sleep(wait)
                            break
                        backoff[i] = 0.0
                        if verdict == "ok":
                            self.sent += n
                        else:
                            self.dropped += n
                if self._stopping and (self.pending() == 0 or all(b > 0 for b in backoff)):
                    return

    def _put_back(self, buf: deque[Mapping[str, Any]], batch: list[Mapping[str, Any]]) -> None:
        """Return an unsent batch to the front of its buffer, oldest first. If the buffer filled
        while the batch was in flight, the batch's oldest records are the ones dropped (and
        counted): the buffer keeps its newest records, as everywhere else."""
        room = (buf.maxlen or 0) - len(buf)
        keep = batch[len(batch) - room :] if room < len(batch) else batch
        self.dropped += len(batch) - len(keep)
        buf.extendleft(reversed(keep))

    async def _send(self, s: Any, url: str, batch: list[Mapping[str, Any]]) -> tuple[str, float]:
        """``("ok" | "drop" | "retry", retry_after)``."""
        try:
            async with s.post(url, json=batch, headers=self._headers()) as r:
                if r.status in (200, 202):
                    body = await r.json()
                    self.rejected += int(body.get("rejected", 0))
                    return "ok", 0.0
                retry = float(r.headers.get("Retry-After", "0") or 0)
                if r.status in (400, 401, 403, 413):
                    log.error("monitor refused a batch with HTTP %s; dropping it", r.status)
                    return "drop", 0.0  # retrying cannot help; count and move on
                return "retry", retry
        except Exception as e:
            log.warning("telemetry send failed: %s", e)
            return "retry", 0.0
