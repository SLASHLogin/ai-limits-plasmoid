# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's KiroUsageLimitsAPI.swift and KiroStatusProbe.swift (https://github.com/steipete/CodexBar, MIT).
"""Kiro: the monthly plan credits, bonus credits, and overage.

kiro-cli owns the sign-in. Its state database (~/.local/share/kiro-cli/
data.sqlite3, opened read-only) holds the access token and the profile ARN,
which picks the regional endpoint for GetUsageLimits. When that answer has
no separable plan figures (bonus grants folded into usage) or fails,
`kiro-cli chat --no-interactive /usage --v2` is parsed instead, as in
CodexBar. That fallback starts a CLI chat session, which the CLI may save.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from typing import Any

from ._sdk import Context, dig, error, num, ok, unauthenticated, window

SPEC = {
    "id": "kiro",
    "name": "Kiro",
    "shortName": "K",
    "symbol": "kiro-symbolic.svg",
    "url": "https://app.kiro.dev/account/usage",
    "defaultDetail": "Sign in with kiro-cli login to read usage",
    "auth": "cli",
    "setup": "`kiro-cli login` (reads ~/.local/share/kiro-cli/data.sqlite3, or KIRO_DATA_DIR); "
             "cliReport: true allows the /usage chat report as a fallback",
    "source": "POST GetUsageLimits on codewhisperer.us-east-1.amazonaws.com (or q.eu-central-1), "
              "else, opted in, `kiro-cli chat --no-interactive /usage --v2`",
    "values": "Monthly plan credits, overage credits against the overage cap, bonus credits, plan",
    "icon": {"from": "Lobe Icons kiro.svg", "license": "MIT", "mark": "Kiro logo", "owner": "Amazon.com, Inc."},
}

ENDPOINTS = {
    "us-east-1": "https://codewhisperer.us-east-1.amazonaws.com/",
    "eu-central-1": "https://q.eu-central-1.amazonaws.com/",
}
RESET_RANGE = (1_000_000_000, 4_102_444_800)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\].*?\x07")
UNSUPPORTED_V2 = re.compile(r"(?m)^error: (?:unexpected argument|unrecognized option|unknown option) "
                            r"['\"]?--v2(?:['\"\s]|$)")


class Unusable(Exception):
    pass


# --- the CLI's own state ---------------------------------------------------------


def state_database(ctx: Context):
    override = ctx.env.get("KIRO_DATA_DIR", "").strip()
    if override:
        return ctx.path(override) / "data.sqlite3"
    return ctx.data_home / "kiro-cli" / "data.sqlite3"


def identity(ctx: Context) -> tuple[str, str | None] | None:
    """(access token, profile ARN) from kiro-cli's database, read-only."""
    path = state_database(ctx)
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25)
        try:
            row = None
            for key in ("kirocli:odic:token", "kirocli:social:token"):
                row = connection.execute("SELECT value FROM auth_kv WHERE key = ?", (key,)).fetchone()
                if row:
                    break
            profile = connection.execute(
                "SELECT value FROM state WHERE key = 'api.codewhisperer.profile'").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None

    def field(value: Any, key: str) -> str | None:
        try:
            parsed = json.loads(value) if isinstance(value, (str, bytes)) else None
        except ValueError:
            return None
        found = parsed.get(key) if isinstance(parsed, dict) else None
        return found if isinstance(found, str) and found else None

    token = field(row[0], "access_token") if row else None
    if not token:
        return None
    if profile is None:
        return token, None
    arn = field(profile[0], "arn")
    if arn is None:
        raise Unusable("the Kiro CLI profile has no ARN")
    return token, arn


def endpoint(arn: str | None) -> str:
    """The profile's regional endpoint. A present but unsupported profile
    never falls back to another region."""
    if arn is None:
        return ENDPOINTS["us-east-1"]
    parts = arn.split(":", 5)
    if (len(parts) == 6 and parts[:3] == ["arn", "aws", "codewhisperer"] and parts[5].startswith("profile/")
            and len(parts[5]) > len("profile/") and not re.search(r"\s", arn) and parts[3] in ENDPOINTS):
        return ENDPOINTS[parts[3]]
    raise Unusable("unsupported Kiro profile ARN")


def reset_iso(value: Any) -> str | None:
    number = num(value)
    if number is None or not RESET_RANGE[0] <= number <= RESET_RANGE[1]:
        return None
    return datetime.fromtimestamp(float(number)).astimezone().isoformat()


def plan_label(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = " ".join(ANSI.sub("", raw).split())
    if "kiro" not in cleaned.lower():
        return cleaned
    return " ".join("Kiro" if word.lower() == "kiro" else word[:1].upper() + word[1:].lower()
                    for word in cleaned.split())


def parse_limits(data: Any) -> dict[str, Any]:
    """The plan and overage from GetUsageLimits; Unusable when no plan
    figures can be separated."""
    if not isinstance(data, dict) or not isinstance(data.get("usageBreakdownList"), list):
        raise Unusable("unexpected GetUsageLimits answer")
    credits = [item for item in data["usageBreakdownList"]
               if isinstance(item, dict) and item.get("resourceType") == "CREDIT"]
    if len(credits) != 1:
        raise Unusable("no single credit balance")
    credit = credits[0]
    limit = num(credit.get("usageLimitWithPrecision"))
    total = num(credit.get("currentUsageWithPrecision"))
    overage = num(credit.get("currentOveragesWithPrecision") or 0)
    if limit is None or total is None or overage is None or total < overage:
        raise Unusable("unusable credit figures")
    plan_used = total - overage
    if credit.get("bonuses") or limit <= 0 or plan_used > limit:
        # Bonus spend is folded into currentUsage, so the plan cannot be separated.
        raise Unusable("plan usage cannot be separated from bonus credits")
    reset = reset_iso(credit.get("nextDateReset") or data.get("nextDateReset"))
    if reset is None:
        raise Unusable("no plausible reset date")

    windows = [window("plan", "Month", used=plan_used, limit=limit, reset_at=reset)]
    status = str(dig(data, "overageConfiguration", "overageStatus") or "").upper()
    cap = num(credit.get("overageCapWithPrecision"))
    if status == "ENABLED" and cap:
        windows.append(window("overage", "Overage", used=min(overage, cap), limit=cap, reset_at=reset))
    parts = [plan_label(dig(data, "subscriptionInfo", "subscriptionTitle")) or "Kiro"]
    charges = num(credit.get("overageCharges"))
    if charges:
        currency = credit.get("currency") if isinstance(credit.get("currency"), str) else "USD"
        parts.append(f"${charges:.2f} overage" if currency == "USD" else f"{charges:.2f} {currency} overage")
    return ok(windows, detail=" · ".join(parts))


def from_api(ctx: Context) -> tuple[dict[str, Any] | None, int | None]:
    """(the API's record or None when it cannot answer, the HTTP status)."""
    try:
        found = identity(ctx)
        if found is None:
            return None, None
        token, arn = found
        url = endpoint(arn)
    except Unusable:
        return None, None
    response = ctx.post(url, bearer=token, timeout=10, data=json.dumps({"profileArn": arn} if arn else {}).encode(),
                        headers={"Content-Type": "application/x-amz-json-1.0",
                                 "X-Amz-Target": "AmazonCodeWhispererService.GetUsageLimits"})
    if not response.ok:
        return None, response.status
    try:
        return parse_limits(response.data), response.status
    except Unusable:
        return None, response.status


# --- the CLI report --------------------------------------------------------------


def login_required(lowered: str) -> bool:
    return any(phrase in lowered for phrase in (
        "not logged in", "login required", "failed to initialize auth portal", "kiro-cli login", "oauth error"))


def reset_from_text(text: str, now: datetime) -> str | None:
    match = re.search(r"resets on (\d{4}-\d{2}-\d{2}|\d{2}/\d{2})", text)
    if not match:
        return None
    value = match.group(1)
    try:
        if "-" in value:
            return datetime.strptime(value, "%Y-%m-%d").astimezone().isoformat()
        month, day = int(value[:2]), int(value[3:])
        local_now = now.astimezone()
        candidate = datetime(local_now.year, month, day).astimezone()
        if candidate <= local_now:
            candidate = datetime(local_now.year + 1, month, day).astimezone()
        return candidate.isoformat()
    except ValueError:
        return None


def bonus_credits(text: str) -> tuple[float, float] | None:
    header = re.compile(r"(?i)^(?:🎁\s*)?Bonus credits:?$")
    grant = re.compile(r"^(?:(?:🎁\s*)?(.+?):\s*)?(\d+(?:,\d{3})*(?:\.\d*)?)/(\d+(?:,\d{3})*(?:\.\d*)?)"
                       r"(\s+credits\s+used)?(?:,?\s+expires\s+in\s+(\d+)\s+days?)?$")
    lines = [line.strip(" \t┃│|") for line in text.splitlines()]
    joined = re.sub(r"[ \t]*\n[ \t]*(expires in \d+ days?)[ \t]*(?=\n|$)", r" \1", "\n".join(lines))
    used = total = 0.0
    found = False
    in_section = False
    for raw in joined.splitlines():
        line = raw.strip()
        if not line:
            continue
        if header.match(line):
            in_section = True
            continue
        match = grant.match(line)
        if not match or not ((match.group(1) or "").lower().endswith("bonus credits")
                             or (in_section and match.group(4))):
            in_section = False
            continue
        found = True
        used += float(match.group(2).replace(",", ""))
        total += float(match.group(3).replace(",", ""))
    return (used, total) if found and total > 0 else None


def parse_report(output: str, now: datetime) -> dict[str, Any]:
    text = ANSI.sub("", output)
    lowered = text.lower()
    if not text.strip() or "could not retrieve usage information" in lowered:
        return error("Kiro CLI could not retrieve usage information")
    if login_required(lowered):
        return unauthenticated("Kiro CLI is not signed in; run kiro-cli login")

    summary = re.search(r"(?m)^[ \t]*Plan:[ \t]*([^|\r\n]+?)[ \t]*\|[ \t]*[0-9]+[ \t]+usage breakdowns?[ \t]*$", text)
    plain = re.search(r"Plan:[ \t]*(.+)", text)
    legacy = re.search(r"Estimated Usage[ \t]*\|[^\n|]*\|[ \t]*([A-Z][A-Z0-9 +]+)", text) \
        or re.search(r"\|[ \t]*(KIRO[ \t]+[\w+]+)", text)
    plan = (summary or plain or legacy).group(1).strip() if (summary or plain or legacy) else "Kiro"
    managed = "managed by admin" in lowered or "managed by organization" in lowered

    percentage = re.search(r"█+\s*(\d+)%", text)
    credits = re.search(r"\((\d+\.?\d*)\s+of\s+(\d+)\s+covered", text)
    if not percentage and not credits and not summary and not (plain and managed):
        return error("Unrecognized kiro-cli /usage output")
    reset = reset_from_text(text, now) if (percentage or credits) else None
    windows = []
    if percentage:
        # The CLI's percentage stays authoritative over the credit ratio.
        windows.append(window("plan", "Month", used_percent=float(percentage.group(1)), reset_at=reset))
    elif credits:
        windows.append(window("plan", "Month", used=float(credits.group(1)), limit=float(credits.group(2)),
                              reset_at=reset))
    bonus = bonus_credits(text)
    if bonus:
        windows.append(window("bonus", "Bonus", used=min(bonus[0], bonus[1]), limit=bonus[1]))
    return ok(windows, detail=plan_label(plan))


def from_cli(ctx: Context) -> dict[str, Any] | None:
    # The report runs as a non-interactive chat, which Kiro may keep as a
    # session; one every refresh is the user's call, so it is opt-in.
    if ctx.setting("cliReport") not in (True, "true", "1") or not ctx.which("kiro-cli"):
        return None
    base = ["kiro-cli", "chat", "--no-interactive", "/usage"]
    result = ctx.run(base + ["--v2"], timeout=20)
    if result is not None and result.returncode != 0 and UNSUPPORTED_V2.search(ANSI.sub("", result.stdout
                                                                                       + result.stderr)):
        # Older CLIs without harness selection already produce the report.
        result = ctx.run(base, timeout=20)
    if result is None:
        return error("kiro-cli did not run")
    return parse_report(result.stdout + "\n" + result.stderr, ctx.now())


def fetch(ctx: Context) -> dict[str, Any] | None:
    record, status = from_api(ctx)
    if record is not None:
        return record
    cli = from_cli(ctx)
    if cli is not None:
        return cli
    if status in (401, 403):
        return unauthenticated("Kiro rejected the CLI's token; run kiro-cli login")
    if state_database(ctx).is_file():
        return error("Kiro returned no plan figures; set cliReport: true to read kiro-cli's /usage report")
    return None
