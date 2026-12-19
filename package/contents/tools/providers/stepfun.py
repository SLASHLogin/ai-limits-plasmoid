# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Providers/StepFun (https://github.com/steipete/CodexBar, MIT).
"""StepFun Step Plan: the 5-hour and weekly rate limits, or the credit
balance on credit-based plans.

The platform's dashboard API takes an Oasis-Token cookie. The token is either
pasted (copied from a signed-in browser) or obtained with StepFun's
username/password sign-in: an ingress cookie, an anonymous device
registration, then SignInByPassword. Nothing is cached between runs, so the
password route signs in on every refresh; a pasted token is lighter. A rejected
token is refreshed once in memory, then replaced by a fresh sign-in when a
username and password are configured.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from ._sdk import (
    Context,
    Response,
    dig,
    error,
    failure,
    iso,
    num,
    ok,
    rate_limited,
    unauthenticated,
    window,
)

SPEC = {
    "id": "stepfun",
    "name": "StepFun",
    "shortName": "S",
    "symbol": "stepfun-symbolic.svg",
    "url": "https://platform.stepfun.com/plan-usage",
    "defaultDetail": "Add a StepFun Oasis-Token or username and password",
    "auth": "web",
    "setup": "token (Oasis-Token value or Cookie header) in providers.json, or username + password; "
             "env STEPFUN_TOKEN, or STEPFUN_USERNAME + STEPFUN_PASSWORD",
    "source": "POST https://platform.stepfun.com/api/step.openapi.devcenter.Dashboard/"
              "QueryStepPlanRateLimit and GetStepPlanStatus",
    "values": "5h and 7d Step Plan rate limits, or the credit balance on credit plans; plan name",
    "icon": {"from": "Lobe Icons stepfun.svg", "license": "MIT", "mark": "StepFun logo", "owner": "StepFun"},
}

PLATFORM = "https://platform.stepfun.com"
DASHBOARD = f"{PLATFORM}/api/step.openapi.devcenter.Dashboard"
PASSPORT = f"{PLATFORM}/passport/proto.api.passport.v1.PassportService"
# StepFun's web client id, used before a token carries its own device_id.
DEFAULT_WEBID = "c8a1002d2c457e758785a9979832217c7c0b884c"
BASE_HEADERS = {
    "Content-Type": "application/json",
    "oasis-appid": "10300",
    "oasis-platform": "web",
    "oasis-webid": DEFAULT_WEBID,
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/147.0.0.0 Safari/537.36",
}
AUTH_WORDS = ("401", "403", "unauthorized", "unauthenticated", "invalid credentials", "invalid token",
              "token expired", "expired token")
INGRESS = re.compile(r"INGRESSCOOKIE=([^;,\s]+)")


class AuthFailure(Exception):
    pass


def _safe_cookie_value(value: str) -> bool:
    return bool(value) and not any(ch.isspace() or ch == ";" or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def normalize_token(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if "Oasis-Token=" in text:
        text = text.split("Oasis-Token=", 1)[1].split(";", 1)[0].strip()
    return text if _safe_cookie_value(text) else None


def webid(token: str) -> str:
    """The device_id claim the Oasis-Webid must match; it lives in the refresh
    half of an "access...refresh" pair."""
    for half in reversed(token.split("...")):
        parts = half.split(".")
        if len(parts) < 2:
            continue
        try:
            claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except (ValueError, TypeError):
            continue
        if isinstance(claims, dict) and isinstance(claims.get("device_id"), str) and _safe_cookie_value(claims["device_id"]):
            return claims["device_id"]
    return DEFAULT_WEBID


def post(ctx: Context, url: str, *, token: str | None = None, ingress: str | None = None,
         body: Any = None, extra: dict[str, str] | None = None) -> Response:
    headers = dict(BASE_HEADERS)
    cookies = []
    if token:
        headers["oasis-webid"] = webid(token)
        cookies.append(f"Oasis-Token={token}; Oasis-Webid={headers['oasis-webid']}")
    if ingress:
        cookies.append(f"INGRESSCOOKIE={ingress}")
    if cookies:
        headers["Cookie"] = "; ".join(cookies)
    headers.update(extra or {})
    return ctx.post(url, headers=headers, data=json.dumps(body if body is not None else {}).encode("utf-8"))


def token_pair(response: Response) -> str | None:
    access = dig(response.data, "accessToken", "raw")
    if not response.ok or not isinstance(access, str) or not _safe_cookie_value(access):
        return None
    refresh = dig(response.data, "refreshToken", "raw")
    return f"{access}...{refresh}" if isinstance(refresh, str) and _safe_cookie_value(refresh) else access


def sign_in(ctx: Context, username: str, password: str) -> str | dict[str, Any]:
    """A fresh token from the password sign-in, or the failure record."""
    landing = ctx.get(PLATFORM, headers={k: v for k, v in BASE_HEADERS.items() if k != "Content-Type"})
    if landing.error:
        return failure(landing, "StepFun sign-in")
    ingress = None
    for name, value in landing.headers.items():
        match = INGRESS.search(value) if name.lower() == "set-cookie" else None
        if match:
            ingress = match.group(1)
    if not ingress:
        return error("StepFun sign-in failed: no ingress cookie")
    anonymous = token_pair(post(ctx, f"{PASSPORT}/RegisterDevice", ingress=ingress))
    if not anonymous:
        return error("StepFun device registration failed")
    response = post(ctx, f"{PASSPORT}/SignInByPassword", token=anonymous, ingress=ingress,
                    body={"username": username, "password": password})
    token = token_pair(response)
    if token:
        return token
    if response.status in (400, 401, 403) or (response.ok and response.data is not None):
        return unauthenticated("StepFun rejected the username or password")
    return failure(response, "StepFun sign-in")


def refresh(ctx: Context, token: str) -> str | None:
    return token_pair(post(ctx, f"{PASSPORT}/RefreshToken", token=token, extra={"Oasis-Token": token}))


def is_auth_failure(message: str) -> bool:
    lowered = message.strip().lower()
    return any(word in lowered for word in AUTH_WORDS)


def epoch(value: Any) -> str | None:
    number = num(value)
    return iso(number) if number else None


def windows(data: dict[str, Any]) -> list[dict[str, Any] | None] | None:
    """The plan's windows, or None when a rate-window plan lacks its fields."""
    five_reset, weekly_reset = num(data.get("five_hour_usage_reset_time")), num(data.get("weekly_usage_reset_time"))
    credit = data.get("plan_credit_rate_limit") if isinstance(data.get("plan_credit_rate_limit"), dict) else {}
    buckets = credit.get("credit_buckets") if isinstance(credit.get("credit_buckets"), list) else []
    # A live rolling window wins over credit metadata.
    credit_plan = not (five_reset or weekly_reset) and (
        credit.get("subscription_credit_left_rate") is not None
        or credit.get("topup_credit_left_rate") is not None
        or bool(buckets)
        or num(data.get("plan_family")) == 2)
    if credit_plan:
        return [window("credits", "Credits", remaining_percent=_percent(credit_left(credit, buckets)),
                       reset_at=epoch(credit.get("subscription_credit_reset_time")))]
    five_left, weekly_left = num(data.get("five_hour_usage_left_rate")), num(data.get("weekly_usage_left_rate"))
    if None in (five_left, weekly_left, five_reset, weekly_reset):
        return None
    return [
        window("5h", "5h", remaining_percent=five_left * 100, reset_at=epoch(five_reset)),
        window("7d", "7d", remaining_percent=weekly_left * 100, reset_at=epoch(weekly_reset)),
    ]


def _percent(rate: float | None) -> float | None:
    return None if rate is None else rate * 100


def credit_left(credit: dict[str, Any], buckets: list[Any]) -> float | None:
    """Remaining credit fraction, weighted across buckets when every bucket has
    a usable size; else the subscription (or top-up) rate alone, since the
    independent rates cannot be added."""
    fallback = num(credit.get("subscription_credit_left_rate"))
    if fallback is None:
        fallback = num(credit.get("topup_credit_left_rate"))
    if not buckets:
        return fallback
    total = residual = 0.0
    for bucket in buckets:
        size, left = num(dig(bucket, "credit_total")), num(dig(bucket, "credit_residual"))
        if not size or left is None or left > size:
            return fallback
        total += size
        residual += left
    return residual / total


def query(ctx: Context, token: str) -> dict[str, Any]:
    """The usage record for a token; raises AuthFailure when it is rejected."""
    response = post(ctx, f"{DASHBOARD}/QueryStepPlanRateLimit", token=token)
    if response.status in (401, 403):
        raise AuthFailure(f"HTTP {response.status}")
    if response.status == 429:
        return rate_limited()
    if not response.ok:
        return failure(response, "StepFun usage request")
    data = response.data
    if not isinstance(data, dict):
        return error("StepFun answered without usage data")
    if data.get("status") != 1:
        message = next((str(data[k]).strip() for k in ("message", "desc") if str(data.get(k) or "").strip()),
                       str(data.get("code", "unknown")))
        if is_auth_failure(message):
            raise AuthFailure(message)
        return error(f"StepFun API error: {message}")
    lanes = windows(data)
    if lanes is None:
        return error("StepFun answered without usage rates or reset times")
    plan = None
    status = post(ctx, f"{DASHBOARD}/GetStepPlanStatus", token=token)
    name = dig(status.data, "subscription", "name") if status.ok else None
    if isinstance(name, str) and name.strip():
        plan = name.strip()
    return ok(lanes, detail=plan)


def password_login(user: Any, password: Any) -> tuple[str, str] | None:
    if isinstance(user, str) and user.strip() and isinstance(password, str) and password:
        return user.strip(), password
    return None


def fetch(ctx: Context) -> dict[str, Any] | None:
    pasted = normalize_token(ctx.config.get("token"))
    configured = password_login(ctx.config.get("username"), ctx.config.get("password"))
    env_token = normalize_token(ctx.env.get("STEPFUN_TOKEN", ""))
    env_login = password_login(ctx.env.get("STEPFUN_USERNAME"), ctx.env.get("STEPFUN_PASSWORD"))
    login = configured or env_login

    # CodexBar's order: pasted token, configured sign-in, STEPFUN_TOKEN, env sign-in.
    token, signed_in = pasted, False
    if not token and (configured or (env_login and not env_token)):
        token = sign_in(ctx, *login)
        if isinstance(token, dict):
            return token
        signed_in = True
    token = token or env_token
    if not token:
        return None

    try:
        return query(ctx, token)
    except AuthFailure as rejected:
        reason = str(rejected)
    renewed = refresh(ctx, token)
    if renewed:
        try:
            return query(ctx, renewed)
        except AuthFailure as rejected:
            reason = str(rejected)
    if login and not signed_in:
        fresh = sign_in(ctx, *login)
        if isinstance(fresh, dict):
            return fresh
        try:
            return query(ctx, fresh)
        except AuthFailure as rejected:
            reason = str(rejected)
    hint = "paste a fresh Oasis-Token" if not login else "check the StepFun username and password"
    return unauthenticated(f"StepFun rejected the token ({reason}); {hint}")
