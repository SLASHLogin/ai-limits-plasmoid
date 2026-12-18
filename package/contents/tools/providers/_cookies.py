# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in import of session cookies from local browser profiles.

Only consulted when providers.json carries {"browserCookies": {"enabled":
true}}; a pasted Cookie header always wins over it. Not implemented yet:
every lookup answers None, the same as a browser with no session.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def read_cookie_header(domains: Sequence[str], required: Sequence[str], settings: Mapping[str, Any]) -> str | None:
    """A Cookie header for `domains`, from the first browser holding a session."""
    return None
