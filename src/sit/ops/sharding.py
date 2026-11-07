"""Stream-to-shard assignment with jump consistent hashing (Lamping and Veach, 2014).

Each stream is owned by exactly one shard, so per-stream state never has two writers and needs no
coordination; producers compute the shard themselves and send to it. When the shard count grows
from ``n`` to ``n + 1`` only about ``1/(n + 1)`` of the streams move (their state restarts on the
new owner: resharding is an operation, documented in ``docs/operations/CAPACITY.md``).
"""

from __future__ import annotations

import hashlib

__all__ = ["jump_hash", "shard_of"]


def jump_hash(key: int, buckets: int) -> int:
    if buckets < 1:
        raise ValueError("buckets must be positive")
    b, j = -1, 0
    key &= 0xFFFFFFFFFFFFFFFF
    while j < buckets:
        b = j
        key = (key * 2862933555777941757 + 1) & 0xFFFFFFFFFFFFFFFF
        j = int((b + 1) * (float(1 << 31) / float((key >> 33) + 1)))
    return b


def shard_of(stream: str, shards: int) -> int:
    """The shard (0 .. shards-1) that owns ``stream``; stable across processes and versions."""
    h = int.from_bytes(hashlib.blake2b(stream.encode(), digest_size=8).digest(), "big")
    return jump_hash(h, shards)
