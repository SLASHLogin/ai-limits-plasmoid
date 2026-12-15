# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared by the gateway providers."""


def usd(amount: float) -> str:
    return f"${amount:,.2f}"
