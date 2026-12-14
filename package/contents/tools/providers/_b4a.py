# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Small helpers shared by the platform-billing provider modules.

Not a provider: the leading underscore keeps the loader from importing it
as one.
"""

from __future__ import annotations

from datetime import datetime, timezone


def month_start(now: datetime) -> datetime:
    """Midnight UTC on the first day of now's calendar month."""
    now = now.astimezone(timezone.utc)
    return datetime(now.year, now.month, 1, tzinfo=timezone.utc)


def next_month_start(now: datetime) -> datetime:
    """Midnight UTC on the first day of the following calendar month."""
    start = month_start(now)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def epoch(moment: datetime) -> int:
    return int(moment.timestamp())


def usd(amount: float) -> str:
    """A dollar amount as the popup shows spend: $12.30."""
    sign = "-" if amount < 0 else ""
    return f"{sign}${abs(amount):,.2f}"
