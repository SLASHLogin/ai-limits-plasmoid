# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's ProviderEndpointOverrideValidator.swift (https://github.com/steipete/CodexBar, MIT).
"""Shared by the gateway providers: where a configured base URL may point.

A gateway key is sent to whatever base URL the user configured, so the URL is
checked the way CodexBar checks it: HTTPS anywhere; plain HTTP only for
loopback hosts, or (for self-hosted gateways) private-network and .local
hosts; never a URL carrying user info, a query, or a fragment.
"""

from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit

PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")
)


def _address(host: str) -> Any:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    address = _address(host)
    return bool(address and address.is_loopback)


def is_private_network(host: str) -> bool:
    if is_loopback(host):
        return True
    name = host[:-1] if host.endswith(".") else host
    if name.endswith(".local") and len(name) > len(".local"):
        return True
    address = _address(host)
    return bool(address and any(address in network for network in PRIVATE_NETWORKS))


def endpoint_url(raw: Any, http: str | None = None) -> str | None:
    """`raw` without trailing slashes when it is a safe place for a key, else None.

    `http` names where plain HTTP is accepted: None (nowhere), "loopback", or
    "private" (loopback, RFC 1918, link-local, IPv6 unique-local, .local).
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if "://" not in text:
        return None
    try:
        parts = urlsplit(text)
        parts.port  # raises ValueError on a malformed port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in ("https", "http") or not host:
        return None
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        return None
    if any(c in host for c in "%/\\?#@ \t\r\n"):
        return None
    if scheme == "http":
        allowed = is_loopback if http == "loopback" else is_private_network if http == "private" else None
        if allowed is None or not allowed(host):
            return None
    return text.rstrip("/")


def strip_v1(base: str) -> str:
    """A service root from a base URL that may end in the OpenAI-style /v1."""
    return base[: -len("/v1")] if base.endswith("/v1") else base


def usd(amount: float) -> str:
    return f"${amount:,.2f}"
