# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Small helpers shared by the API-key balance and quota providers.

The leading underscore keeps the provider loader from treating this file as a
provider of its own.
"""

from __future__ import annotations

from typing import Any

from ._sdk import num


def money(amount: float, currency: str = "USD") -> str:
    symbol = {"USD": "$", "CNY": "¥", "EUR": "€"}.get(currency.upper())
    if symbol:
        sign = "-" if amount < 0 else ""
        return f"{sign}{symbol}{abs(amount):,.2f}"
    return f"{amount:,.2f} {currency.upper()}"


def amount(value: Any) -> float | int | None:
    """A finite number, negatives allowed (balances can be overdrawn)."""
    return num(value, allow_negative=True)


def title_case(text: str) -> str:
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.replace("_", " ").split())
