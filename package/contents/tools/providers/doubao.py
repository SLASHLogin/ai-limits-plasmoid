# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's DoubaoUsageFetcher.swift and DoubaoVolcengineSigner.swift
# (https://github.com/steipete/CodexBar, MIT).
"""Doubao (Volcengine Ark): Coding Plan and Agent Plan quota windows.

Three sources, in CodexBar's order:

* Configured credentials win, so an ambient arkcli login cannot silently
  switch accounts. A Volcengine access key pair (AKLT…) signs Top OpenAPI
  calls to GetCodingPlanUsage and GetAFPUsage (Agent Plan) with Volcengine's
  HMAC-SHA256 V4 scheme. If that fails and an Ark API key is also set, or
  when only an Ark key is set, a one-token chat completion against the
  Coding Plan endpoint reads the x-ratelimit-*-requests headers.
* Otherwise `arkcli usage plan --format json` reports the personal and team
  Coding Plan and Agent Plan windows of the signed-in arkcli session.

The Ark key probe is a real (one-token) request; Ark often omits trustworthy
request-limit headers, in which case no window is shown rather than a guess.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from ._sdk import (
    Context,
    dig,
    error,
    forbidden,
    iso,
    num,
    ok,
    rate_limited,
    unauthenticated,
    window,
)

SPEC = {
    "id": "doubao",
    "name": "Doubao",
    "shortName": "D",
    "symbol": "doubao-symbolic.svg",
    "url": "https://console.volcengine.com/ark/region:ark+cn-beijing/openManagement?LLM=%7B%7D&advancedActiveKey=subscribe",
    "defaultDetail": "Sign in with arkcli, or add Volcengine access keys or an Ark API key",
    "auth": "cli",
    "setup": "arkcli auth login (ARKCLI_PATH to locate it); or apiKey = Volcengine access key ID (AKLT…) plus "
             "secretKey, or VOLCENGINE_ACCESS_KEY_ID / VOLCENGINE_SECRET_ACCESS_KEY; or apiKey = Ark API key, "
             "or ARK_API_KEY / VOLCENGINE_API_KEY / DOUBAO_API_KEY (arkApiKey next to an access key pair); "
             "optional region (default cn-beijing)",
    "source": "arkcli usage plan --format json; signed POST https://open.volcengineapi.com/?Action=GetCodingPlanUsage "
              "and GetAFPUsage; Ark key: one-token POST /api/coding/v3/chat/completions rate-limit headers",
    "values": "Coding Plan 5h / weekly / monthly, Agent Plan and team windows; Ark key: request limit",
    "icon": {"from": "Lobe Icons doubao.svg", "license": "MIT", "mark": "Doubao logo", "owner": "ByteDance"},
}

API_KEY_ENV = ("ARK_API_KEY", "VOLCENGINE_API_KEY", "DOUBAO_API_KEY")
ACCESS_KEY_ENV = ("VOLCENGINE_ACCESS_KEY_ID", "VOLCENGINE_ACCESS_KEY", "VOLC_ACCESSKEY", "DOUBAO_ACCESS_KEY_ID")
SECRET_KEY_ENV = ("VOLCENGINE_SECRET_ACCESS_KEY", "VOLCENGINE_SECRET_KEY", "VOLCENGINE_ACCESS_KEY_SECRET",
                  "VOLC_SECRETKEY", "DOUBAO_SECRET_ACCESS_KEY")
REGION_ENV = ("VOLCENGINE_REGION", "VOLCENGINE_REGION_ID", "VOLC_REGION", "DOUBAO_REGION")
DEFAULT_REGION = "cn-beijing"

ARK_URL = "https://ark.cn-beijing.volces.com/api/coding/v3/chat/completions"
CODING_PLAN_URL = "https://open.volcengineapi.com/?Action=GetCodingPlanUsage&Version=2024-01-01"
AGENT_PLAN_URL = "https://open.volcengineapi.com/?Action=GetAFPUsage&Version=2024-01-01"
SIGNED_HEADERS = "content-type;host;x-content-sha256;x-date"
FORM_TYPE = "application/x-www-form-urlencoded; charset=utf-8"
ARKCLI_MAX_BYTES = 256 * 1024

# (level prefix, window id prefix, label prefix); the plain Coding Plan comes first.
PLANS = (("", "", ""), ("agent_", "agent-", "Agent "), ("coding_team_", "team-", "Team "),
         ("agent_team_", "agent-team-", "Agent Team "))
PERIODS = (("session", "5h", ("session", "5-hour", "five_hour", "5h")),
           ("weekly", "7d", ("weekly", "week")),
           ("monthly", "Month", ("monthly", "month")))
PRODUCTS = {"coding-plan": "", "agent-plan": "agent_", "coding-plan-team": "coding_team_",
            "agent-plan-team": "agent_team_"}
ARKCLI_AUTH_MARKERS = ("not logged in", "not authenticated", "authentication required", "login required",
                       "please login", "please log in", "arkcli auth login", "credentialinvalid",
                       "requires volcengine ark sso sts")


class Failed(Exception):
    def __init__(self, status: int = 0, code: str = "", record: dict[str, Any] | None = None) -> None:
        super().__init__(code or str(status))
        self.status = status
        self.code = code
        self.record = record


# --- credentials ----------------------------------------------------------------


def credentials(ctx: Context) -> tuple[str | None, str | None, str | None, str]:
    """(Ark API key, access key ID, secret access key, region).

    A configured apiKey that is not an AKLT access key ID is an Ark key and
    replaces any access-key pair from the environment, as in CodexBar."""
    configured = ctx.setting("apiKey")
    raw_region = str(ctx.setting("region", REGION_ENV, DEFAULT_REGION)).strip()
    region = raw_region if raw_region and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", raw_region) else DEFAULT_REGION
    if isinstance(configured, str) and configured and not configured.startswith("AKLT"):
        return configured, None, None, region
    access = configured or next((ctx.env.get(name, "").strip() for name in ACCESS_KEY_ENV
                                 if ctx.env.get(name, "").strip()), None)
    secret = ctx.setting("secretKey", SECRET_KEY_ENV)
    api_key = ctx.setting("arkApiKey", API_KEY_ENV)
    return api_key or None, access or None, secret or None, region


# --- Volcengine V4 signing ------------------------------------------------------


def _encode(value: str, safe: str = "") -> str:
    return quote(value, safe="-_.~" + safe)


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def sign(method: str, url: str, body: bytes, access_key: str, secret_key: str, region: str,
         now: datetime) -> dict[str, str]:
    """The headers that sign one Top OpenAPI request (service "ark")."""
    moment = now.astimezone(timezone.utc)
    timestamp = moment.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = moment.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    parts = urlsplit(url)
    host = parts.hostname or ""
    pairs = []
    for item in parts.query.split("&") if parts.query else []:
        name, _, value = item.partition("=")
        pairs.append((_encode(unquote(name)), _encode(unquote(value))))
    canonical = "\n".join([
        method,
        _encode(parts.path or "/", "/"),
        "&".join(f"{name}={value}" for name, value in sorted(pairs)),
        f"content-type:{FORM_TYPE}",
        f"host:{host}",
        f"x-content-sha256:{payload_hash}",
        f"x-date:{timestamp}",
        "",
        SIGNED_HEADERS,
        payload_hash,
    ])
    scope = f"{date_stamp}/{region}/ark/request"
    string_to_sign = "\n".join(["HMAC-SHA256", timestamp, scope,
                                hashlib.sha256(canonical.encode("utf-8")).hexdigest()])
    key = secret_key.encode("utf-8")
    for step in (date_stamp, region, "ark", "request"):
        key = _hmac(key, step)
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "Content-Type": FORM_TYPE,
        "X-Date": timestamp,
        "X-Content-Sha256": payload_hash,
        "Host": host,
        "Authorization": f"HMAC-SHA256 Credential={access_key}/{scope}, "
                         f"SignedHeaders={SIGNED_HEADERS}, Signature={signature}",
    }


# --- windows --------------------------------------------------------------------


def epoch_date(value: Any) -> str | None:
    """Epoch seconds or milliseconds; 0 and negative values are "no reset"."""
    number = num(value)
    return None if number is None or number <= 0 else iso(number)


def plan_windows(quotas: list[tuple[str, float, str | None]]) -> list[dict[str, Any] | None]:
    levels = [level.lower() for level, _, _ in quotas]
    windows: list[dict[str, Any] | None] = []
    for level_prefix, id_prefix, label_prefix in PLANS:
        for period_id, label, aliases in PERIODS:
            names = {level_prefix + alias for alias in aliases}
            # The first matching quota in response order, whichever alias it uses.
            index = next((i for i, level in enumerate(levels) if level in names), None)
            if index is None:
                continue
            _, percent, reset = quotas[index]
            windows.append(window(id_prefix + period_id, label_prefix + label,
                                  used_percent=min(100.0, max(0.0, percent)), reset_at=reset))
    return windows


# --- signed API -----------------------------------------------------------------


def volc_code(response: Any) -> str:
    code = dig(response.data, "ResponseMetadata", "Error", "Code")
    return code.strip()[:60] if isinstance(code, str) else ""


def signed_post(ctx: Context, url: str, access: str, secret: str, region: str) -> Any:
    headers = sign("POST", url, b"", access, secret, region, ctx.now())
    response = ctx.post(url, headers=headers, data=b"", timeout=15)
    if response.error:
        raise Failed(code="network")
    if response.status != 200:
        raise Failed(response.status, volc_code(response))
    return response.data


def coding_plan(data: Any) -> list[tuple[str, float, str | None]]:
    result = dig(data, "Result")
    if not isinstance(result, dict):
        raise Failed(code="parse")
    quotas = []
    raw_usage = result.get("QuotaUsage")
    for item in raw_usage if isinstance(raw_usage, list) else []:
        level, percent = dig(item, "Level"), num(dig(item, "Percent"), allow_negative=True)
        if isinstance(level, str) and percent is not None:
            quotas.append((level, float(percent), epoch_date(dig(item, "ResetTimestamp"))))
    return quotas


def agent_plan(data: Any) -> list[tuple[str, float, str | None]]:
    result = dig(data, "Result")
    if not isinstance(result, dict):
        raise Failed(code="parse")
    quotas = []
    # AFPDaily is skipped, as in CodexBar: only 5h, weekly and monthly have a slot.
    for key, level in (("AFPFiveHour", "agent_5h"), ("AFPWeekly", "agent_weekly"), ("AFPMonthly", "agent_monthly")):
        quota, used = num(dig(result, key, "Quota")), num(dig(result, key, "Used"))
        if quota and quota > 0 and used is not None:
            quotas.append((level, min(100.0, max(0.0, used / quota * 100)),
                           epoch_date(dig(result, key, "ResetTime"))))
    return quotas


def signed_usage(ctx: Context, access: str, secret: str, region: str) -> dict[str, Any]:
    coding = coding_plan(signed_post(ctx, CODING_PLAN_URL, access, secret, region))
    try:
        agent = agent_plan(signed_post(ctx, AGENT_PLAN_URL, access, secret, region))
    except Failed as failure:
        # Most accounts hold only one of the plans; 403/404 means no Agent Plan.
        if coding or failure.status in (403, 404):
            agent = []
        else:
            raise
    return ok(plan_windows(coding + agent), source_url=SPEC["url"])


# --- Ark API key probe ----------------------------------------------------------


def reset_from_header(value: str | None, now: datetime) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"[0-9.]+", text):
        stamp = iso(text)
        if stamp:
            return stamp
    seconds = 0.0
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|[dhms])", text):
        seconds += float(amount) * {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
    if seconds <= 0:
        number = num(text)
        seconds = float(number) if number is not None else 0.0
    if seconds <= 0:
        return None
    try:
        return (now + timedelta(seconds=seconds)).isoformat()
    except (OverflowError, ValueError):
        return None


def probe(ctx: Context, api_key: str) -> dict[str, Any]:
    body = {"model": "ark-code-latest", "max_tokens": 1, "messages": [{"role": "user", "content": "hi"}]}
    response = ctx.post(ARK_URL, bearer=api_key, json_body=body, timeout=15)
    if response.error:
        raise Failed(code="network")
    if response.status not in (200, 429):
        raise Failed(response.status)
    remaining = num(response.header("x-ratelimit-remaining-requests"))
    limit = num(response.header("x-ratelimit-limit-requests"))
    return {
        "status": response.status,
        "remaining": remaining,
        "limit": limit,
        "reset": reset_from_header(response.header("x-ratelimit-reset-requests"), ctx.now()),
        # A bare 429 proves the key works but may describe another throttle.
        "reliable": limit is not None and (response.status == 429 or remaining is not None),
    }


def ambiguous_zero(result: dict[str, Any]) -> bool:
    return (result["status"] == 200 and result["reliable"] and (result["limit"] or 0) > 0
            and result["remaining"] == 0)


def ark_usage(ctx: Context, api_key: str) -> dict[str, Any]:
    result = probe(ctx, api_key)
    if ambiguous_zero(result):
        # HTTP 200 with zero remaining is suspicious: confirm once before trusting it.
        try:
            confirmation = probe(ctx, api_key)
        except Failed:
            confirmation = None
        if confirmation is not None and not (confirmation["status"] == 429 and not confirmation["reliable"]):
            result = confirmation
            if ambiguous_zero(confirmation):
                result = dict(confirmation, reliable=False)
    limit = result["limit"]
    if limit and limit > 0 and result["reliable"]:
        used = max(0, limit - (result["remaining"] or 0))
        return ok([window("requests", "Requests", used=used, limit=limit, reset_at=result["reset"])],
                  source_url=SPEC["url"])
    return ok([], detail="Ark key active; request limits unavailable", source_url=SPEC["url"])


# --- arkcli ---------------------------------------------------------------------


def arkcli_binary(ctx: Context) -> str | None:
    override = ctx.setting("arkcliPath", ("ARKCLI_PATH",))
    if isinstance(override, str) and override and ctx.path(override).is_file():
        return str(ctx.path(override))
    if ctx.which("arkcli"):
        return "arkcli"
    local = ctx.path("~/.local/bin/arkcli")
    return str(local) if local.is_file() else None


def stderr_message(stderr: str) -> str:
    try:
        payload = json.loads(stderr)
    except (ValueError, TypeError):
        return stderr
    if isinstance(payload, dict):
        for candidate in (dig(payload, "error", "message"), payload.get("message")):
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return stderr


def arkcli_record(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return error("arkcli returned unreadable usage output")
    method = dig(payload, "viewer", "auth_method")
    if isinstance(method, str) and method.strip().lower() == "none":
        return unauthenticated("arkcli is not signed in; run arkcli auth login")
    quotas: list[tuple[str, float, str | None]] = []
    for item in payload["items"]:
        product = dig(item, "product")
        if not isinstance(product, str) or product.lower() not in PRODUCTS:
            continue
        if item.get("subscribed") is False:
            continue
        periods = item.get("periods")
        if not isinstance(periods, list) or not periods:
            return error(f"arkcli returned incomplete {product} usage")
        for period in periods:
            label, percent = dig(period, "label"), num(dig(period, "percent"), allow_negative=True)
            if not isinstance(label, str) or percent is None:
                continue
            reset = period.get("reset_at")
            reset_at = epoch_date(reset) if isinstance(reset, (int, float)) else iso(reset)
            quotas.append((PRODUCTS[product.lower()] + label, float(percent), reset_at))
    if not quotas:
        return error("arkcli returned no active Coding or Agent Plan usage")
    return ok(plan_windows(quotas), source_url=SPEC["url"])


def arkcli_usage(ctx: Context, binary: str) -> dict[str, Any]:
    env = dict(ctx.env)
    env["ARKCLI_NO_UPDATE_NOTIFIER"] = "1"
    result = ctx.run([binary, "usage", "plan", "--format", "json"], timeout=15, env=env)
    if result is None:
        return error("arkcli did not finish; check arkcli auth status")
    if result.returncode != 0:
        message = stderr_message(result.stderr or "").lower()
        if any(marker in message for marker in ARKCLI_AUTH_MARKERS):
            return unauthenticated("arkcli is not signed in; run arkcli auth login")
        return error(f"arkcli usage failed (exit {result.returncode})")
    if len(result.stdout.encode("utf-8")) > ARKCLI_MAX_BYTES:
        return error("arkcli returned too much output")
    try:
        payload = json.loads(result.stdout)
    except (ValueError, TypeError):
        return error("arkcli returned unreadable usage output")
    return arkcli_record(payload)


# --- entry point ----------------------------------------------------------------


def failed_record(failure: Failed, what: str) -> dict[str, Any]:
    if failure.code == "network":
        return error(f"{what} failed: network request failed")
    if failure.code == "parse":
        return error(f"{what} answered without usage data")
    if failure.status == 401:
        return unauthenticated("Credential rejected; update it in providers.json")
    if failure.status == 403:
        suffix = f" ({failure.code})" if failure.code else ""
        return forbidden(f"Credential lacks permission to read plan usage{suffix}")
    if failure.status == 429:
        return rate_limited()
    suffix = f": {failure.code}" if failure.code else ""
    return error(f"{what} failed (HTTP {failure.status}){suffix}")


def fetch(ctx: Context) -> dict[str, Any] | None:
    api_key, access, secret, region = credentials(ctx)
    if access and secret:
        try:
            return signed_usage(ctx, access, secret, region)
        except Failed as failure:
            if not api_key:
                return failed_record(failure, "Volcengine usage request")
    if api_key:
        try:
            return ark_usage(ctx, api_key)
        except Failed as failure:
            return failed_record(failure, "Ark request")
    binary = arkcli_binary(ctx)
    if not binary:
        return None
    return arkcli_usage(ctx, binary)
