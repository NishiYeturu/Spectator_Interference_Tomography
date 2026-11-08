"""Outbound URLs of the operator tools: only http and https.

``urllib.request.urlopen`` also opens ``file:`` and other schemes; the tools take URLs from the
command line and from configuration, so a mistyped or hostile value could read a local file.
Every outbound request of ``sit`` goes through :func:`http_url` first (bandit B310).
"""

from __future__ import annotations

from urllib.parse import urlsplit

__all__ = ["http_url"]


def http_url(url: str) -> str:
    """Return ``url`` if it is an http or https URL with a host, raise ``ValueError`` otherwise."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"only http and https URLs are allowed, got {url!r}")
    return url
