# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Providers/Shared/AliyunOneConsole and Alibaba token-plan
# parsers (https://github.com/steipete/CodexBar, MIT).
"""Aliyun OneConsole plumbing shared by alibaba, alibabatokenplan, and qwencloud.

The Model Studio / Bailian and Qwen Cloud consoles answer through the same
gateway: a form POST to /data/api.json carrying a sec_token scraped from the
signed-in dashboard, with the real payload often double-encoded as a JSON
string inside the envelope. These helpers walk such payloads without
committing to one schema, and turn the token-plan shapes into windows.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from ._sdk import Context, error, num, ok, rate_limited, unauthenticated, window

# The consoles serve a token-less shell or a login page to non-browser clients.
CHROME_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36")
SAFARI_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.3 Safari/605.1.15")
# Cookies from the Aliyun / Alibaba Cloud sign-in that the Bailian consoles accept.
ALIYUN_COOKIE_DOMAINS = (
    "bailian-singapore-cs.alibabacloud.com", "bailian-cs.console.aliyun.com", "bailian-beijing-cs.aliyuncs.com",
    "modelstudio.console.alibabacloud.com", "bailian.console.aliyun.com", "free.aliyun.com",
    "account.aliyun.com", "signin.aliyun.com", "passport.alibabacloud.com", "console.alibabacloud.com",
    "console.aliyun.com", "alibabacloud.com", "aliyun.com",
)


class ConsoleError(Exception):
    """A failed console read. `kind` drives fallbacks; `detail` is user-facing."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind  # login | credentials | api | parse | network | rate | unavailable
        self.detail = detail

    def record(self) -> dict[str, Any]:
        if self.kind in ("login", "credentials"):
            return unauthenticated(self.detail)
        if self.kind == "rate":
            return rate_limited(self.detail)
        return error(self.detail)


# --- JSON walking ------------------------------------------------------------


def expand(value: Any) -> Any:
    """Parse string values that are themselves JSON objects or arrays, recursively."""
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in ("{", "["):
            try:
                return expand(json.loads(text))
            except ValueError:
                return value
        return value
    if isinstance(value, dict):
        return {key: expand(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expand(item) for item in value]
    return value


def first_match(value: Any, test: Callable[[dict], Any], arrays: bool = True) -> Any:
    """Depth-first: each dict is tested before its descendants."""
    if isinstance(value, dict):
        found = test(value)
        if found is not None:
            return found
        for nested in value.values():
            found = first_match(nested, test, arrays)
            if found is not None:
                return found
    elif arrays and isinstance(value, list):
        for nested in value:
            found = first_match(nested, test)
            if found is not None:
                return found
    return None


def pick(source: Any, keys: Iterable[str], conv: Callable[[Any], Any]) -> Any:
    """The first key of `keys` in this one dict whose value converts."""
    if not isinstance(source, dict):
        return None
    for key in keys:
        converted = conv(source.get(key))
        if converted is not None:
            return converted
    return None


def find(value: Any, keys: Iterable[str], conv: Callable[[Any], Any], arrays: bool = True) -> Any:
    """Exact keys, in caller order at each dict, anywhere in the tree."""
    keys = tuple(keys)
    return first_match(value, lambda d: pick(d, keys, conv), arrays)


def find_ci(value: Any, keys: Iterable[str], conv: Callable[[Any], Any]) -> Any:
    """Case-insensitive keys, searching the whole tree for each key in turn."""
    for wanted in keys:
        lowered = wanted.lower()

        def test(d: dict, lowered: str = lowered) -> Any:
            for key, nested in d.items():
                if isinstance(key, str) and key.lower() == lowered:
                    converted = conv(nested)
                    if converted is not None:
                        return converted
            return None

        found = first_match(value, test)
        if found is not None:
            return found
    return None


def find_object(value: Any, keys: Iterable[str]) -> dict | None:
    wanted = set(keys)
    return first_match(value, lambda d: d if wanted & set(d.keys()) else None)


def as_str(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def as_float(value: Any) -> float | None:
    number = num(value, allow_negative=True)
    return None if number is None else float(number)


def as_dict(value: Any) -> dict | None:
    return value if isinstance(value, dict) else None


def as_list(value: Any) -> list | None:
    return value if isinstance(value, list) else None


def as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = as_str(value)
    if text is None:
        return None
    text = text.lower()
    if text in ("true", "1", "yes", "active", "valid", "normal"):
        return True
    if text in ("false", "0", "no", "inactive", "invalid", "expired"):
        return False
    return None


def as_time(value: Any) -> datetime | None:
    """Epoch seconds or milliseconds (numbers or numeric strings), ISO 8601,
    or "yyyy-MM-dd[ HH:mm[:ss]]" (read as UTC)."""
    number = as_float(value) if not isinstance(value, bool) else None
    if number is not None:
        if number <= 0:
            return None
        seconds = number / 1000 if number >= 1e12 else number
        try:
            return datetime.fromtimestamp(seconds, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = as_str(value)
    if text is None:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# --- console requests --------------------------------------------------------


def cookie_value(header: str, name: str) -> str | None:
    for part in header.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key.strip() == name and value.strip():
            return value.strip()
    return None


def csrf_headers(cookie: str) -> dict[str, str]:
    token = cookie_value(cookie, "login_aliyunid_csrf") or cookie_value(cookie, "csrf")
    return {"x-xsrf-token": token, "x-csrf-token": token} if token else {}


SEC_TOKEN_PATTERNS = (
    r'"secToken"\s*:\s*"([^"]+)"',
    r'"sec_token"\s*:\s*"([^"]+)"',
    r"""secToken['"]?\s*[:=]\s*['"]([^'"]+)['"]""",
    r"""sec_token['"]?\s*[:=]\s*['"]([^'"]+)['"]""",
    # The OneConsole shell's window.ALIYUN_CONSOLE_CONFIG uses SEC_TOKEN: "...".
    r"""SEC_TOKEN['"]?\s*[:=]\s*['"]([^'"]+)['"]""",
)
CSRF_TOKEN_PATTERN = r"""csrfToken['"]?\s*[:=]\s*['"]([^'"]+)['"]"""


def html_sec_token(html: str, csrf: bool = False) -> str | None:
    for pattern in SEC_TOKEN_PATTERNS + ((CSRF_TOKEN_PATTERN,) if csrf else ()):
        match = re.search(pattern, html)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def resolve_sec_token(
    ctx: Context,
    cookie: str,
    dashboard_url: str,
    user_info_url: str,
    *,
    order: Iterable[str] = ("html", "user_info", "cookie"),
    navigate: bool = False,
    csrf: bool = False,
    user_info_keys: Iterable[str] = ("secToken", "sec_token"),
    is_login_page: Callable[[str], bool] | None = None,
) -> str | None:
    """The console's sec_token from the dashboard HTML, user-info JSON, or a cookie."""
    origin = "/".join(dashboard_url.split("/")[:3]) + "/"
    for source in order:
        if source == "html":
            headers = {"Cookie": cookie, "User-Agent": SAFARI_UA,
                       "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
            if navigate:
                # Only a genuine document navigation gets SEC_TOKEN rendered in.
                headers.update({"Referer": origin, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate",
                                "Sec-Fetch-Dest": "document", "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
            response = ctx.get(dashboard_url.split("#", 1)[0], headers=headers)
            if response.ok and not (is_login_page and is_login_page(response.text)):
                token = html_sec_token(response.text, csrf)
                if token:
                    return token
        elif source == "user_info":
            response = ctx.get(user_info_url, headers={
                "Cookie": cookie, "User-Agent": SAFARI_UA, "Accept": "application/json, text/plain, */*",
                "Referer": origin})
            if response.ok and response.data is not None:
                token = find_ci(expand(response.data), user_info_keys, as_str)
                if token:
                    return token
        elif source == "cookie":
            token = cookie_value(cookie, "sec_token")
            if token:
                return token
    return None


def cornerstone(fe_url: str, domain: str, site: str, cookie: str, **extra: Any) -> dict[str, Any]:
    param: dict[str, Any] = {
        "feTraceId": str(uuid.uuid4()), "feURL": fe_url, "protocol": "V2", "console": "ONE_CONSOLE",
        "productCode": "p_efm", **extra, "domain": domain, "consoleSite": site,
        "userNickName": "", "userPrincipalName": "", "xsp_lang": "en-US",
    }
    anonymous = cookie_value(cookie, "cna")
    if anonymous:
        param["X-Anonymous-Id"] = anonymous
    return param


def gateway_params(api: str, data: dict[str, Any]) -> str:
    return json.dumps({"Api": api, "V": "1.0", "Data": data}, separators=(",", ":"))


def gateway_url(base: str, action: str, product: str, api: str) -> str:
    return f"{base}/data/api.json?action={action}&product={product}&api={api}&_v=undefined"


# --- token-plan payloads (Alibaba Token Plan and Qwen Cloud) -----------------

PLAN_NAME_KEYS = ("planName", "plan_name", "packageName", "package_name", "commodityName", "commodity_name",
                  "specType", "SpecType", "instanceName", "instance_name", "displayName", "display_name",
                  "ProductName", "productName", "name", "title", "planType", "plan_type")
USED_KEYS = ("usedQuota", "used_quota", "usedCredits", "usedCredit", "consumedCredits", "usage", "used",
             "usedAmount", "consumeAmount", "usedValue", "UsedValue", "consumedValue", "ConsumedValue")
TOTAL_KEYS = ("totalQuota", "total_quota", "totalCredits", "totalCredit", "quota", "creditLimit", "creditsTotal",
              "monthlyTotalQuota", "amount", "totalValue", "TotalValue", "cycleTotalValue", "CycleTotalValue")
REMAINING_KEYS = ("remainingQuota", "remainQuota", "remainingCredits", "remainingCredit", "availableCredits",
                  "balance", "remaining", "availableAmount", "remainAmount", "totalSurplusValue",
                  "TotalSurplusValue", "surplusValue", "SurplusValue", "cycleSurplusValue", "CycleSurplusValue")
COUNT_KEYS = ("totalCount", "TotalCount", "subscriptionTotalNumber", "SubscriptionTotalNumber")
RESET_KEYS = ("nextRefreshTime", "resetTime", "periodEndTime", "billingCycleEnd", "billCycleEndTime", "expireTime",
              "expirationTime", "endTime", "validEndTime", "instanceEndTime", "EndTime", "cycleEndTime",
              "CycleEndTime", "nearestExpireDate", "NearestExpireDate")
LOGIN_MARKERS = ("login", "tokenerror", "request has expired", "refresh page", "请求已经过期")
DENIED_MARKERS = ("notauthorised", "notauthorized", "not authorised", "not authorized", "unauthorised",
                  "unauthorized", "access denied", "forbidden")


def _check_auth(name: str, code: str | None, message: str | None) -> None:
    combined = " ".join(item.lower() for item in (code, message) if item)
    if any(marker in combined for marker in LOGIN_MARKERS):
        raise ConsoleError("login", f"{name} login required; sign in again and paste a fresh Cookie header")
    # A workspace permission failure is not a dead session.
    if "workspace.notauthorised" in combined or "workspace.notauthorized" in combined:
        return
    if any(marker in combined for marker in DENIED_MARKERS):
        raise ConsoleError("credentials", f"{name} rejected the session; paste a fresh Cookie header")


def check_payload(name: str, payload: dict) -> None:
    """Raise for a gateway envelope that reports a failure, even inside a 200."""
    if as_bool(payload.get("successResponse")) is False:
        if find(payload, ("statusCode", "status_code", "code"), as_int) in (401, 403):
            raise ConsoleError("credentials", f"{name} rejected the session; paste a fresh Cookie header")
        code = find(payload, ("errorCode", "code", "status", "statusCode"), as_str)
        message = find(payload, ("errorMsg", "message", "msg", "statusMessage"), as_str) or code
        _check_auth(name, code, message)
        raise ConsoleError("api", f"{name} API error: {message or 'request was not successful'}")
    frame = first_match(payload, lambda d: d if as_bool(d.get("success")) is False
                        or as_bool(d.get("Success")) is False else None)
    if frame is not None:
        keys = ("errorCode", "Code", "code")
        code = find(frame, keys, as_str) or find(payload, keys, as_str)
        message = (find(frame, ("errorMsg", "Message", "message", "msg"), as_str)
                   or find(payload, ("errorMsg", "Message", "message", "msg", "Code", "code"), as_str))
        _check_auth(name, code, message)
        raise ConsoleError("api", f"{name} API error: {message or 'request was not successful'}")
    status = find(payload, ("statusCode", "status_code", "code"), as_int)
    if status not in (None, 0, 200):
        if status in (401, 403):
            raise ConsoleError("credentials", f"{name} rejected the session; paste a fresh Cookie header")
        message = find(payload, ("statusMessage", "status_msg", "message", "msg"), as_str)
        raise ConsoleError("api", f"{name} API error: {message or f'status code {status}'}")
    _check_auth(name, find(payload, ("errorCode", "code", "status", "statusCode"), as_str),
                find(payload, ("errorMsg", "message", "msg", "statusMessage"), as_str))


def validated_payload(name: str, body: bytes) -> dict:
    text = body.decode("utf-8", errors="replace")
    if not text.strip():
        raise ConsoleError("parse", f"{name} answered with an empty body")
    try:
        parsed = json.loads(text)
    except ValueError:
        lowered = text.lower()
        if "<html" in lowered and any(word in lowered for word in ("login", "sign in", "signin")):
            raise ConsoleError("login", f"{name} login required; sign in again and paste a fresh Cookie header")
        raise ConsoleError("parse", f"{name} answered with invalid JSON")
    payload = expand(parsed)
    if not isinstance(payload, dict):
        raise ConsoleError("parse", f"{name} answered with an unexpected payload")
    check_payload(name, payload)
    return payload


def team_summary(name: str, payload: dict) -> dict[str, Any]:
    """A subscription-summary credit pool: total / used / remaining credits."""
    quota_keys = set(USED_KEYS + TOTAL_KEYS + REMAINING_KEYS)
    data = find(payload, ("Data", "data", "successResponse", "success_response"), as_dict)
    if data is not None and (quota_keys | set(COUNT_KEYS)) & set(data.keys()):
        # A count-only envelope can wrap the actual quota in an equity list.
        summary = find_object(data, quota_keys) or data
    else:
        summary = find_object(payload, quota_keys | set(COUNT_KEYS)) or payload
    total = pick(summary, TOTAL_KEYS, as_float)
    remaining = pick(summary, REMAINING_KEYS, as_float)
    used = pick(summary, USED_KEYS, as_float)
    if used is None and total is not None and remaining is not None:
        used = max(0.0, total - remaining)
    reset = (pick(summary, RESET_KEYS, as_time) or find(summary, RESET_KEYS, as_time)
             or pick(payload, RESET_KEYS, as_time) or find(payload, RESET_KEYS, as_time))
    count = pick(summary, COUNT_KEYS, as_float)
    plan = find(summary, PLAN_NAME_KEYS, as_str) or ("Token Plan" if (count or 0) > 0 or total is not None else None)
    if plan is None and total is None and used is None and remaining is None and count is None:
        raise ConsoleError("parse", f"{name} answered without token-plan data")
    return {"plan": plan, "used": used, "total": total, "remaining": remaining, "reset": reset, "count": count}


def _strict_ratio(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 1 else None


def _strict_ms(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _percent(ratio: float | None) -> float | None:
    return None if ratio is None else min(max(ratio, 0.0), 1.0) * 100


def personal_usage(
    expanded: Any,
    subscription: Any = None,
    default_plan: str | None = None,
    strict: bool = False,
) -> dict[str, Any] | None:
    """Personal/Solo rolling windows: 5h, weekly, and monthly consumed ratios.

    `subscription` is the parsed optional response that names the tier. The
    console's quota-config (credit totals per tier) is not read: the windows
    are the reported percentages. `strict` is the Bailian CLI's contract:
    numeric ratios in 0..1, millisecond resets, no reset without its ratio.
    """
    usage = find_object(expanded, ("per5HourPercentage", "per1WeekPercentage", "per1MonthPercentage"))
    if usage is None:
        return None
    ratio = _strict_ratio if strict else as_float
    reset = _strict_ms if strict else as_time
    five, week, month = (_percent(ratio(usage.get(key)))
                         for key in ("per5HourPercentage", "per1WeekPercentage", "per1MonthPercentage"))
    if five is None and week is None and month is None:
        return None

    def reset_for(key: str, percent: float | None) -> datetime | None:
        return None if strict and percent is None else reset(usage.get(key))

    plan_code = None
    keys = ("specCode", "spec_code", "planName", "plan_name")
    plan = find_object(expand(subscription), keys) if subscription is not None else None
    if plan is not None:
        code = pick(plan, keys, as_str)
        plan_code = code.lower() if code else None
    plan_name = default_plan
    if plan_code:
        plan_name = plan_code.capitalize() if plan_code in ("lite", "standard", "pro", "max") else plan_code
    return {
        "plan": plan_name, "used": None, "total": None, "remaining": None, "reset": None, "count": None,
        "five": (five, reset_for("per5HourResetTime", five)),
        "week": (week, reset_for("per1WeekResetTime", week)),
        "month": (month, reset(usage.get("per1MonthResetTime"))),
    }


def token_plan_windows(snapshot: dict[str, Any]) -> list[dict[str, Any] | None]:
    """5h (or the team credit pool), 7d, and Month, in that order."""
    def percent(id: str, label: str, pair: Any) -> dict[str, Any] | None:
        if not pair or pair[0] is None:
            return None
        return window(id, label, used_percent=pair[0], reset_at=pair[1].isoformat() if pair[1] else None)

    first = percent("5h", "5h", snapshot.get("five"))
    total = snapshot.get("total")
    if first is None and total is not None and total > 0:
        used, remaining = snapshot.get("used"), snapshot.get("remaining")
        reset = snapshot["reset"].isoformat() if snapshot.get("reset") else None
        if used is not None:
            first = window("credits", "Credits", used=min(max(used, 0.0), total), limit=total, reset_at=reset)
        elif remaining is not None:
            first = window("credits", "Credits", remaining=min(max(remaining, 0.0), total), limit=total,
                           reset_at=reset)
    return [first, percent("7d", "7d", snapshot.get("week")), percent("month", "Month", snapshot.get("month"))]


def token_plan_record(snapshot: dict[str, Any], source_url: str) -> dict[str, Any]:
    windows = token_plan_windows(snapshot)
    detail = snapshot.get("plan")
    if not any(windows) and snapshot.get("count") == 0:
        detail = "No active Token Plan subscription"
    return ok(windows, detail=detail, source_url=source_url)
