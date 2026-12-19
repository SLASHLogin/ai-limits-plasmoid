# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's MiniMaxUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""MiniMax: Coding Plan / Token Plan prompt windows and the points balance.

Two ways in, as in CodexBar:

* A Coding Plan API key (sk-cp-…) reads /v1/token_plan/remains, then the
  legacy /v1/api/openplatform/coding_plan/remains, on api.minimax.io (or
  api.minimaxi.com in China). A key rejected on the global host is retried on
  the China host before it counts as rejected. Standard sk-api- keys cannot
  read the plan and go straight to the web path.
* A platform session cookie reads the Coding Plan page (its __NEXT_DATA__ or
  its text) and then the same remains endpoints on the platform hosts; China
  tries the current www.minimax.cn token_plan/remains_percent endpoint first.
  A rejected key falls back to the cookie when one is set.

"usage_count" in model_remains is the REMAINING count, not the used one.
Percent-schema rows (China console) carry used/total percentages, where a
total above 100% is a boosted allowance.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlsplit

from ._sdk import (
    BROWSER_UA,
    Context,
    balance,
    cookie_value,
    error,
    num,
    ok,
    period_label,
    rate_limited,
    unauthenticated,
    window,
)

SPEC = {
    "id": "minimax",
    "name": "MiniMax",
    "shortName": "M",
    "symbol": "minimax-symbolic.svg",
    "url": "https://platform.minimax.io/user-center/payment/coding-plan?cycle_type=3",
    "defaultDetail": "Add a MiniMax Coding Plan key or session cookie to read usage",
    "auth": "api",
    "setup": "apiKey (Coding Plan sk-cp- key) in providers.json, or MINIMAX_CODING_API_KEY / MINIMAX_API_KEY; "
             "or cookie (platform.minimax.io Cookie header or \"Copy as cURL\"), or MINIMAX_COOKIE / "
             "MINIMAX_COOKIE_HEADER; optional groupId; region \"global\" (default) or \"cn\"",
    "source": "GET https://api.minimax.io/v1/token_plan/remains (key), or the Coding Plan page and "
              "/v1/api/openplatform/coding_plan/remains (cookie); minimaxi.com / minimax.cn hosts for China",
    "values": "Prompt windows (5h, weekly, per-service daily), plan name, points balance",
    "icon": {"from": "Lobe Icons minimax.svg", "license": "MIT", "mark": "MiniMax logo", "owner": "MiniMax"},
}

REGIONS: dict[str, dict[str, str]] = {
    "global": {
        "platform": "https://platform.minimax.io",
        "api": "https://api.minimax.io",
        "web": "https://www.minimax.io",
        "page": "https://platform.minimax.io/user-center/payment/coding-plan?cycle_type=3",
    },
    "cn": {
        "platform": "https://platform.minimaxi.com",
        "api": "https://api.minimaxi.com",
        "web": "https://www.minimaxi.com",
        "page": "https://platform.minimax.cn/console/usage",
    },
}
ALIASES = {"china": "cn", "mainland": "cn", "china-mainland": "cn", "chinamainland": "cn",
           "international": "global", "intl": "global"}
REMAINS_PATH = "/v1/api/openplatform/coding_plan/remains"
TOKEN_PLAN_PATH = "/v1/token_plan/remains"
CURRENT_CN_REMAINS = "https://www.minimax.cn/backend/account/token_plan/remains_percent"

KEY_ENV = ("MINIMAX_CODING_API_KEY", "MINIMAX_API_KEY")
COOKIE_ENV = ("MINIMAX_COOKIE", "MINIMAX_COOKIE_HEADER")
COOKIE_DOMAINS = (
    "platform.minimax.io", "openplatform.minimax.io", "account.minimax.io", "www.minimax.io", "minimax.io",
    "platform.minimax.cn", "account.minimax.cn", "www.minimax.cn", "minimax.cn",
    "platform.minimaxi.com", "openplatform.minimaxi.com", "account.minimaxi.com", "www.minimaxi.com", "minimaxi.com",
)
# Only consulted for browser-imported cookies; a pasted header is taken as is.
SESSION_COOKIES = ("HERTZ-SESSION", "_token")
UTC8 = timezone(timedelta(hours=8))

# Short window-label prefixes for the non-text services.
SHORT_NAMES = {
    "general": "", "text generation": "", "video": "Video", "text to speech": "Speech", "image": "Image",
    "image generation": "Image", "text to video": "Video", "image to video": "Video Fast",
    "music generation": "Music", "music cover": "Music Cover", "lyrics generation": "Lyrics",
    "image understanding": "Vision",
}


class Failed(Exception):
    """kind: auth | unavailable (302/404/405) | http | network | parse | api."""

    def __init__(self, kind: str, message: str = "", status: int = 0) -> None:
        super().__init__(message or kind)
        self.kind = kind
        self.message = message
        self.status = status


# --- settings -------------------------------------------------------------------


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", default="global")).strip().strip("'\"").lower()
    raw = ALIASES.get(raw, raw)
    return raw if raw in REGIONS else "global"


def key_kind(token: str) -> str:
    if token.startswith("sk-cp-"):
        return "coding"
    if token.startswith("sk-api-"):
        return "standard"
    return "unknown"


COOKIE_PATTERNS = (
    r"(?i)-H\s*'Cookie:\s*([^']+)'",
    r'(?i)-H\s*"Cookie:\s*([^"]+)"',
    r"(?i)\bcookie:\s*'([^']+)'",
    r'(?i)\bcookie:\s*"([^"]+)"',
    r"(?i)\bcookie:\s*([^\r\n]+)",
    r"(?i)(?:^|\s)(?:--cookie|-b)\s*'([^']+)'",
    r'(?i)(?:^|\s)(?:--cookie|-b)\s*"([^"]+)"',
    r"(?i)(?:^|\s)-b([^\s=]+=[^\s]+)",
    r"(?i)(?:^|\s)(?:--cookie|-b)\s+([^\s]+)",
)
AUTHORIZATION_PATTERN = r"(?i)\bauthorization:\s*bearer\s+([A-Za-z0-9._\-+=/]+)"
GROUP_PATTERNS = (r"(?i)\bx-group-id:\s*([0-9]{4,})", r"(?i)\bminimax_group_id_v2=([0-9]{4,})",
                  r"(?i)\bgroup[_]?id=([0-9]{4,})")


def first_capture(patterns: tuple[str, ...] | list[str], text: str) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def parse_cookie_override(raw: str) -> tuple[str | None, str | None, str | None]:
    """(cookie header, bearer token, group id) from a pasted header or cURL line."""
    value = raw.strip()
    cookie = first_capture(COOKIE_PATTERNS, value) or value
    if cookie.lower().startswith("cookie:"):
        cookie = cookie[len("cookie:"):].strip()
    if len(cookie) >= 2 and cookie[0] == cookie[-1] and cookie[0] in "'\"":
        cookie = cookie[1:-1]
    cookie = cookie.strip()
    return (cookie or None, first_capture([AUTHORIZATION_PATTERN], value), first_capture(GROUP_PATTERNS, value))


# --- value parsing --------------------------------------------------------------


def to_int(value: Any) -> int | None:
    number = num(value, allow_negative=True)
    return None if number is None else int(number)


def percent_value(value: Any) -> float | None:
    number = num(value, allow_negative=True)
    if number is not None:
        return float(number)
    if isinstance(value, str) and value.strip().endswith("%"):
        number = num(value.strip()[:-1], allow_negative=True)
        return None if number is None else float(number)
    return None


def date_from_epoch(value: Any) -> datetime | None:
    raw = to_int(value)
    if raw is None:
        return None
    try:
        if raw > 1_000_000_000_000:
            return datetime.fromtimestamp(raw / 1000, timezone.utc)
        if raw > 1_000_000_000:
            return datetime.fromtimestamp(raw, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return None


def resets_at(end: datetime | None, remains: Any, now: datetime) -> datetime | None:
    if end is not None and end > now:
        return end
    value = to_int(remains)
    if value is None or value <= 0:
        return None
    seconds = value / 1000 if value > 1_000_000 else value
    try:
        return now + timedelta(seconds=seconds)
    except (OverflowError, ValueError):
        return None


def window_type(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "Unknown"
    hours = (end - start).total_seconds() / 3600
    if 23 <= hours <= 25:
        return "Today"
    if 4 <= hours <= 6:
        return "5 hours"
    if 1 <= hours < 23:
        return f"{int(hours)} hours"
    return "Custom"


def window_minutes(kind: str) -> int | None:
    text = kind.strip().lower()
    if text == "today":
        return 1440
    if text == "weekly":
        return 10080
    parts = text.split(" ")
    if len(parts) < 2 or not parts[0].isdigit():
        return None
    value = int(parts[0])
    if parts[1] in ("hour", "hours", "h", "hr", "hrs"):
        return value * 60
    if parts[1] in ("minute", "minutes", "min", "mins", "m"):
        return value
    if parts[1] in ("day", "days", "d"):
        return value * 1440
    return None


def is_text_model(name: str) -> bool:
    lower = name.lower()
    return lower == "general" or "minimax-m" in lower or lower.startswith("m2.")


def service_type(model_name: str) -> str:
    lower = model_name.strip().lower()
    if lower in ("general", "video"):
        return lower
    if is_text_model(model_name):
        return "Text Generation"
    if "speech" in lower:
        return "Text to Speech"
    if "hailuo" in lower and "fast" in lower:
        return "Image to Video"
    if "hailuo" in lower:
        return "Text to Video"
    if lower.startswith("image-"):
        return "Image Generation"
    if "music" in lower:
        return "Music Generation"
    return model_name


def display_name(service: str) -> str:
    names = {"general": "General", "video": "Video", "text-generation": "Text Generation",
             "text generation": "Text Generation", "text-to-speech": "Text to Speech",
             "text to speech": "Text to Speech", "image": "Image"}
    return names.get(service.lower(), service)


def is_primary_lane(service: str) -> bool:
    return service.strip().lower() == "general" or display_name(service) == "Text Generation"


def date_for_time(clock: str, tz: Any, now: datetime) -> datetime | None:
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", clock)
    if not match or tz is None:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    local_now = now.astimezone(tz)
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate < local_now:
        candidate += timedelta(days=1)
    return candidate


def zone(hint: str | None) -> Any:
    if not hint:
        return timezone.utc
    text = hint.strip()
    match = re.fullmatch(r"(?i)(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", text)
    if match:
        try:
            offset = timedelta(hours=int(match.group(2)), minutes=int(match.group(3) or 0))
            return timezone(-offset if match.group(1) == "-" else offset)
        except ValueError:
            return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(text)
    except Exception:  # noqa: BLE001 - unknown zone names are just unknown
        return None


# --- model_remains --------------------------------------------------------------


def remaining_percent(item: dict[str, Any], lane: str) -> float | None:
    explicit = num(item.get(f"current_{lane}_remaining_percent"), allow_negative=True)
    if explicit is not None:
        return float(explicit)
    used = percent_value(item.get(f"current_{lane}_used_percent"))
    if used is None or used < 0:
        return None
    raw_limit = percent_value(item.get(f"current_{lane}_total_percent"))
    raw_limit = 100.0 if raw_limit is None else raw_limit
    if raw_limit < 0:
        return None
    limit = 100.0 if raw_limit == 0 else raw_limit
    return max(0.0, min(100.0, 100 - used / limit * 100))


def boost_permille(item: dict[str, Any], prefix: str, lane: str) -> int | None:
    for key in (f"{prefix}_boost_permill", f"{prefix}_boost_permille"):
        value = to_int(item.get(key))
        if value is not None:
            return value
    total = percent_value(item.get(f"current_{lane}_total_percent"))
    if total is not None and total > 0:
        scaled = total * 10
        if math.isfinite(scaled):
            return int(round(scaled))
    return None


def unlimited(lane: dict[str, Any], kind: str) -> bool:
    service = lane["service"].strip().lower()
    if lane["status"] != 3 or service not in ("text generation", "general"):
        return False
    if lane["percent_schema"]:
        return True
    rp = lane["remaining_percent"]
    return kind.strip().lower() == "weekly" and rp is not None and rp >= 100


def placeholder(lane: dict[str, Any]) -> bool:
    """Status 3 with an empty quota: a lane the subscription does not include."""
    if lane["override"] and unlimited(lane, lane["override"]):
        return False
    rp = lane["remaining_percent"]
    return (lane["status"] == 3 and (lane["total"] or 0) == 0 and (lane["remaining"] or 0) == 0
            and rp is not None and rp >= 100)


def lane_input(item: dict[str, Any], service: str, weekly: bool) -> dict[str, Any]:
    lane, prefix, start_key = ("weekly", "weekly", "weekly_") if weekly else ("interval", "interval", "")
    has_used = percent_value(item.get(f"current_{lane}_used_percent")) is not None
    start = to_int(item.get(f"{start_key}start_time"))
    if weekly:
        override = "Weekly"
    else:
        override = "5 hours" if has_used and start is None else None
    return {
        "service": service,
        "percent_schema": has_used,
        "override": override,
        "total": to_int(item.get(f"current_{lane}_total_count")),
        "remaining": to_int(item.get(f"current_{lane}_usage_count")),
        "remaining_percent": remaining_percent(item, lane),
        "status": to_int(item.get(f"current_{lane}_status")),
        "start": start,
        "end": to_int(item.get(f"{start_key}end_time")),
        "remains": to_int(item.get(f"{start_key}remains_time" if weekly else "remains_time")),
        "boost": boost_permille(item, prefix, lane),
    }


def make_service(lane: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    if placeholder(lane):
        return None
    start, end = date_from_epoch(lane["start"]), date_from_epoch(lane["end"])
    kind = lane["override"] or window_type(start, end)
    service = {"service": lane["service"], "kind": kind, "unlimited": unlimited(lane, kind), "reset": None}
    if service["unlimited"]:
        return service
    service["reset"] = resets_at(end, lane["remains"], now)
    rp = lane["remaining_percent"]
    if rp is not None:
        service["used_percent"] = min(100.0, max(0.0, 100 - rp))
        return service
    total, remaining = lane["total"], lane["remaining"]
    if total is None or total <= 0 or remaining is None:
        return None
    service["used"] = max(0, total - remaining)
    service["limit"] = total
    return service


def plan_name(data: dict[str, Any], remains: list[Any]) -> str | None:
    card = data.get("current_combo_card")
    for value in (data.get("current_subscribe_title"), data.get("plan_name"), data.get("combo_title"),
                  data.get("current_plan_title"), card.get("title") if isinstance(card, dict) else None):
        if isinstance(value, str) and value.strip():
            return value.strip()
    # A text lane next to an excluded video lane is what the Plus tier looks like.
    has_text = any(isinstance(i, dict) and isinstance(i.get("model_name"), str) and is_text_model(i["model_name"])
                   for i in remains)
    has_no_video = any(
        isinstance(i, dict) and str(i.get("model_name", "")).strip().lower() == "video"
        and placeholder(lane_input(i, "Text to Video", False) | {"override": None})
        for i in remains)
    return "Plus" if has_text and has_no_video else None


def check_base(base: Any) -> None:
    if not isinstance(base, dict):
        return
    status = to_int(base.get("status_code"))
    if status in (None, 0):
        return
    message = base.get("status_msg") if isinstance(base.get("status_msg"), str) else f"status_code {status}"
    lower = message.strip().lower()
    if status == 1004 or lower == "invalid api key" or "cookie" in lower or "log in" in lower or "login" in lower:
        raise Failed("auth", message)
    raise Failed("api", message)


def parse_model_remains(root: dict[str, Any], now: datetime) -> dict[str, Any]:
    data = root.get("data") if "data" in root else root
    if not isinstance(data, dict):
        raise Failed("parse", "Missing coding plan data")
    check_base(data.get("base_resp") or root.get("base_resp"))
    remains = data.get("model_remains")
    if not isinstance(remains, list) or not remains or not isinstance(remains[0], dict):
        raise Failed("parse", "Missing coding plan data")

    services: list[dict[str, Any]] = []
    for item in remains:
        if not isinstance(item, dict) or not isinstance(item.get("model_name"), str):
            continue
        name = service_type(item["model_name"])
        interval = make_service(lane_input(item, name, False), now)
        if interval:
            services.append(interval)
        if is_text_model(item["model_name"]):
            weekly = make_service(lane_input(item, name, True), now)
            if weekly:
                services.append(weekly)

    snapshot: dict[str, Any] = {"plan": plan_name(data, remains), "services": services, "fallback": None}
    for key in ("points_balance", "point_balance", "credits_balance", "credit_balance", "balance"):
        points = num(data.get(key), allow_negative=True)
        if points is not None:
            snapshot["points"] = points
            break
    if not services:
        # Rows without model names: CodexBar's single-window compatibility fields.
        first = remains[0]
        rp = remaining_percent(first, "interval")
        total, left = to_int(first.get("current_interval_total_count")), to_int(first.get("current_interval_usage_count"))
        if rp is not None:
            used_percent: float | None = min(100.0, max(0.0, 100 - rp))
        elif total and total > 0 and left is not None:
            used_percent = min(100.0, max(0.0, max(0, total - left) / total * 100))
        else:
            used_percent = None
        start, end = date_from_epoch(first.get("start_time")), date_from_epoch(first.get("end_time"))
        minutes = int((end - start).total_seconds() // 60) if start and end and end > start else None
        snapshot["fallback"] = {"used_percent": used_percent, "minutes": minutes,
                                "reset": resets_at(end, first.get("remains_time"), now)}
    return snapshot


def multi_service_reset(time_range: str, kind: str, now: datetime) -> datetime | None:
    lower = kind.strip().lower()
    if lower == "today":
        parts = time_range.split("-", 1)
        if len(parts) != 2:
            return None
        try:
            return datetime.strptime(parts[1].strip(), "%Y/%m/%d %H:%M").replace(tzinfo=UTC8)
        except ValueError:
            return None
    if "h" in lower:
        parts = time_range.split("-")
        if len(parts) < 2:
            return None
        return date_for_time(re.sub(r"\(.*\)", "", parts[1]).strip(), UTC8, now)
    return None


def parse_multi_service(root: Any, now: datetime) -> dict[str, Any] | None:
    items = root.get("data", {}).get("services") if isinstance(root.get("data"), dict) else None
    if not isinstance(items, list) or not items:
        return None
    services: list[dict[str, Any]] = []
    plan = None
    for item in items:
        if not isinstance(item, dict):
            continue
        kind, time_range = item.get("window_type"), item.get("time_range")
        raw_type = item.get("service_type")
        usage, limit = to_int(item.get("usage")), to_int(item.get("limit"))
        if not all(isinstance(v, str) for v in (raw_type, kind, time_range)) or usage is None or not limit or limit <= 0:
            continue
        lower = raw_type.lower()
        if "text" in lower and "generation" in lower:
            service = "text-generation"
        elif "text" in lower and "speech" in lower:
            service = "text-to-speech"
        elif "image" in lower:
            service = "image"
        else:
            service = lower.replace(" ", "-").replace("_", "-")
        if plan is None and ("pro" in lower or "max" in lower):
            plan = raw_type
        services.append({"service": service, "kind": kind, "unlimited": False, "used": usage, "limit": limit,
                         "reset": multi_service_reset(time_range, kind, now)})
    if not services:
        return None
    return {"plan": plan, "services": services, "fallback": None}


def parse_remains(root: Any, now: datetime) -> dict[str, Any]:
    if not isinstance(root, dict):
        raise Failed("parse", "MiniMax answered without JSON")
    return parse_multi_service(root, now) or parse_model_remains(root, now)


# --- the Coding Plan page -------------------------------------------------------


def visible_text(html: str) -> str:
    text = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", html)
    text = re.sub(r"(?is)<style\b[^>]*>.*?</style>", "", text)
    text = re.sub(r"(?is)<!--.*?-->", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def looks_signed_out(html: str) -> bool:
    lower = visible_text(html).lower()
    return any(marker in lower for marker in ("sign in", "log in", "登录", "登入"))


def camel_aliases(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    for key, alias in (("model_remains", "modelRemains"), ("current_subscribe_title", "currentSubscribeTitle"),
                       ("plan_name", "planName"), ("combo_title", "comboTitle"),
                       ("current_plan_title", "currentPlanTitle"), ("current_combo_card", "currentComboCard"),
                       ("base_resp", "baseResp"), ("points_balance", "pointsBalance"),
                       ("credits_balance", "creditsBalance")):
        if out.get(key) is None and alias in out:
            out[key] = out[alias]
    if isinstance(out.get("data"), dict):
        out["data"] = camel_aliases(out["data"])
    return out


def find_remains_payload(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        if "model_remains" in value or "modelRemains" in value:
            return value
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_remains_payload(child)
        if found is not None:
            return found
    return None


def parse_next_data(html: str, now: datetime) -> dict[str, Any] | None:
    marker = html.find('id="__NEXT_DATA__"')
    if marker < 0:
        return None
    start = html.find(">", marker)
    end = html.find("</script>", start + 1) if start >= 0 else -1
    if start < 0 or end < 0:
        return None
    try:
        payload = find_remains_payload(json.loads(html[start + 1:end]))
        return None if payload is None else parse_model_remains(camel_aliases(payload), now)
    except (ValueError, Failed):
        return None


def strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html)
    for entity, char in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")):
        text = text.replace(entity, char)
    return re.sub(r"\s+", " ", text).strip()


def unit_minutes(value: float, unit: str) -> float | None:
    lower = unit.lower()
    if lower.startswith("d"):
        return value * 1440
    if lower.startswith("h"):
        return value * 60
    if lower.startswith("m"):
        return value
    return None


def parse_page_text(html: str, now: datetime) -> dict[str, Any]:
    text = strip_html(html)
    plan = None
    for pattern, source in ((r'(?i)"planName"\s*:\s*"([^"]+)"', html), (r'(?i)"plan"\s*:\s*"([^"]+)"', html),
                            (r'(?i)"packageName"\s*:\s*"([^"]+)"', html),
                            (r"(?i)Coding\s*Plan\s*([A-Za-z0-9][A-Za-z0-9\s._-]{0,32})", text)):
        match = re.search(pattern, source)
        if match:
            name = re.sub(r"(?i)\s+available\s+usage.*$", "", match.group(1)).strip()
            if name:
                plan = name
                break

    minutes = prompts = None
    match = re.search(r"(?i)available\s+usage[:\s]*([0-9][0-9,]*)\s*prompts?\s*/\s*"
                      r"([0-9]+(?:\.[0-9]+)?)\s*(hours?|hrs?|h|minutes?|mins?|m|days?|d)", text)
    if match:
        count = int(match.group(1).replace(",", ""))
        length = unit_minutes(float(match.group(2)), match.group(3))
        if count > 0 and length and length > 0:
            prompts, minutes = count, int(round(length))

    used_percent = None
    for pattern in (r"(?i)([0-9]{1,3}(?:\.[0-9]+)?)\s*%\s*used", r"(?i)used\s*([0-9]{1,3}(?:\.[0-9]+)?)\s*%"):
        found = re.search(pattern, text)
        if found and 0 <= float(found.group(1)) <= 100:
            used_percent = float(found.group(1))
            break

    reset = None
    found = re.search(r"(?i)resets?\s+in\s+([0-9]+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)",
                      text)
    if found:
        length = unit_minutes(float(found.group(1)), found.group(2))
        try:
            reset = now + (timedelta(minutes=length) if length is not None else timedelta(seconds=float(found.group(1))))
        except (OverflowError, ValueError):
            reset = None
    else:
        found = re.search(r"(?i)resets?\s+at\s+([0-9]{1,2}:[0-9]{2})(?:\s*\(([^)]+)\))?", text)
        if found:
            reset = date_for_time(found.group(1), zone(found.group(2)), now)

    if plan is None and prompts is None and used_percent is None:
        raise Failed("parse", "Missing coding plan data")
    return {"plan": plan, "services": [], "fallback": {"used_percent": used_percent, "minutes": minutes,
                                                       "reset": reset}}


def parse_page(html: str, now: datetime) -> dict[str, Any]:
    return parse_next_data(html, now) or parse_page_text(html, now)


# --- requests -------------------------------------------------------------------


def checked(response: Any) -> Any:
    if response.error:
        raise Failed("network", response.error)
    if response.status in (401, 403):
        raise Failed("auth", status=response.status)
    if response.status in (302, 404, 405):
        raise Failed("unavailable", status=response.status)
    if response.status != 200:
        raise Failed("http", status=response.status)
    return response


def try_next(failure: Failed, retry_auth: bool = False) -> bool:
    if failure.kind == "auth":
        return retry_auth
    return failure.kind in ("unavailable", "network", "parse")


def api_fetch(ctx: Context, token: str, url: str) -> dict[str, Any]:
    response = checked(ctx.get(url, bearer=token, headers={"Content-Type": "application/json",
                                                            "MM-API-Source": "AI Limits"}))
    return parse_remains(response.data, ctx.now())


def api_once(ctx: Context, token: str, area: str) -> dict[str, Any]:
    host = REGIONS[area]["api"]
    try:
        return api_fetch(ctx, token, host + TOKEN_PLAN_PATH)
    except Failed as first:
        if not try_next(first, retry_auth=True):
            raise
        try:
            return api_fetch(ctx, token, host + REMAINS_PATH)
        except Failed:
            if first.kind == "auth":
                raise first
            raise


def api_usage(ctx: Context, token: str, area: str) -> tuple[dict[str, Any], str]:
    try:
        return api_once(ctx, token, area), area
    except Failed as failure:
        # Older setups used the China host by default; retry it before calling the key rejected.
        if failure.kind != "auth" or area != "global":
            raise
        try:
            return api_once(ctx, token, "cn"), "cn"
        except Failed:
            raise failure from None


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def web_headers(url: str, area: str, cookie: str, bearer: str | None, accept: str) -> dict[str, str]:
    headers = {
        "Cookie": cookie,
        "Accept": accept,
        "User-Agent": BROWSER_UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": origin(url),
        "Referer": REGIONS[area]["page"].split("?", 1)[0],
    }
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


def web_response(ctx: Context, url: str, headers: dict[str, str]) -> dict[str, Any]:
    response = checked(ctx.get(url, headers=headers))
    if "application/json" in (response.header("Content-Type") or "").lower():
        return parse_remains(response.data, ctx.now())
    html = response.text
    if looks_signed_out(html):
        raise Failed("auth")
    return parse_page(html, ctx.now())


def remains_urls(area: str) -> list[str]:
    current = [CURRENT_CN_REMAINS] if area == "cn" else []
    return current + [REGIONS[area]["platform"] + REMAINS_PATH, REGIONS[area]["web"] + REMAINS_PATH]


def web_remains(ctx: Context, area: str, cookie: str, bearer: str | None, group: str | None) -> dict[str, Any]:
    last: Failed | None = None
    for base in remains_urls(area):
        is_current = base == CURRENT_CN_REMAINS
        url = base if is_current or not group else f"{base}?{urlencode({'GroupId': group})}"
        headers = web_headers(url, area, cookie, bearer, "application/json, text/plain, */*")
        headers["X-Requested-With"] = "XMLHttpRequest"
        if is_current:
            headers["Origin"] = origin(REGIONS[area]["page"])
            if group:
                headers["X-Group-Id"] = group
        try:
            return web_response(ctx, url, headers)
        except Failed as failure:
            last = failure
            if not try_next(failure):
                raise
    raise last or Failed("parse", "Missing MiniMax remains URL")


def web_quota(ctx: Context, area: str, cookie: str, bearer: str | None, group: str | None) -> dict[str, Any]:
    page_url = REGIONS[area]["page"]
    try:
        page = web_response(ctx, page_url, web_headers(
            page_url, area, cookie, bearer, "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"))
    except Failed as failure:
        if failure.kind not in ("parse", "unavailable"):
            raise
        return web_remains(ctx, area, cookie, bearer, group)
    if page["services"]:
        return page
    try:
        snapshot = web_remains(ctx, area, cookie, bearer, group)
    except Failed as failure:
        if failure.kind == "auth":
            raise
        return page
    if not snapshot.get("plan"):
        snapshot["plan"] = page.get("plan")
    return snapshot


def web_usage(ctx: Context, area: str, raw_cookie: str) -> dict[str, Any]:
    cookie, bearer, group = parse_cookie_override(raw_cookie)
    if not cookie:
        raise Failed("auth")
    raw_group = str(ctx.setting("groupId", default="") or "").strip()
    if raw_group and not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_group):
        group = raw_group
    if bearer:
        attempts: list[str | None] = [bearer]
    else:
        # Without a pasted bearer, CodexBar tries the HERTZ-SESSION value as one, then none.
        session = cookie_value(cookie, "HERTZ-SESSION")
        attempts = [session, None] if session else [None]
    last = Failed("auth")
    for token in attempts:
        try:
            return web_quota(ctx, area, cookie, token, group)
        except Failed as failure:
            if failure.kind not in ("auth", "parse"):
                raise
            last = failure
    raise last


# --- the record -----------------------------------------------------------------


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "text"


def service_window(service: dict[str, Any], used_ids: set[str]) -> dict[str, Any] | None:
    if service["unlimited"]:
        return None
    name = display_name(service["service"])
    prefix = "" if is_primary_lane(service["service"]) else SHORT_NAMES.get(name.lower(), name)
    minutes = window_minutes(service["kind"])
    period = period_label(minutes, "") if minutes else ""
    if prefix:
        label = f"{prefix} {period}".strip()
    else:
        label = period or "Prompts"
    ident = f"{slug(prefix or 'prompts')}-{period or 'window'}"
    while ident in used_ids:
        ident += "-x"
    used_ids.add(ident)
    reset = service["reset"].isoformat() if service.get("reset") else None
    if "used_percent" in service:
        return window(ident, label, used_percent=service["used_percent"], reset_at=reset)
    return window(ident, label, used=service["used"], limit=service["limit"], reset_at=reset)


def record(snapshot: dict[str, Any], area: str) -> dict[str, Any]:
    services = sorted(snapshot["services"], key=lambda s: (0 if is_primary_lane(s["service"]) else 1,
                                                           1 if s["kind"].strip().lower() == "weekly" else 0))
    windows: list[dict[str, Any] | None] = []
    used_ids: set[str] = set()
    # CodexBar shows the first three lanes, text first and its weekly lane after its 5h one.
    for service in services[:3]:
        windows.append(service_window(service, used_ids))
    fallback = snapshot.get("fallback")
    if not services and fallback and fallback.get("used_percent") is not None:
        reset = fallback["reset"].isoformat() if fallback.get("reset") else None
        windows.append(window("prompts", period_label(fallback.get("minutes"), "Prompts"),
                              used_percent=fallback["used_percent"], reset_at=reset))
    points = snapshot.get("points")
    balances = [balance("points", "Points", points, unit="points")] if points is not None and points >= 0 else []

    plan = snapshot.get("plan")
    detail = plan
    if services[:3] and all(s["unlimited"] for s in services[:3]):
        detail = f"{plan} · Unlimited" if plan else "Unlimited"
    return ok(windows, balances=balances, detail=detail, source_url=REGIONS[area]["page"])


def failed_record(failure: Failed, credential: str) -> dict[str, Any]:
    if failure.kind == "auth":
        if credential == "key":
            return unauthenticated("MiniMax rejected the API key; update it in providers.json")
        return unauthenticated("MiniMax session expired; paste a fresh cookie in providers.json")
    if failure.kind == "network":
        return error(f"MiniMax request failed: {failure.message}")
    if failure.status == 429:
        return rate_limited()
    if failure.status:
        return error(f"MiniMax usage request failed (HTTP {failure.status})")
    if failure.kind == "api":
        return error(f"MiniMax API error: {failure.message[:120]}")
    return error("MiniMax answered without Coding Plan data")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=KEY_ENV)
    pasted = ctx.setting("cookie", COOKIE_ENV)
    raw_cookie = ctx.cookie(COOKIE_DOMAINS, () if pasted else SESSION_COOKIES, env=COOKIE_ENV)
    if not token and not raw_cookie:
        return None
    area = region(ctx)

    if token and key_kind(token) != "standard":
        try:
            snapshot, used_area = api_usage(ctx, token, area)
            return record(snapshot, used_area)
        except Failed as failure:
            falls_back = failure.kind == "auth" or failure.status == 404
            if not (falls_back and raw_cookie):
                return failed_record(failure, "key")

    if raw_cookie:
        try:
            return record(web_usage(ctx, area, raw_cookie), area)
        except Failed as failure:
            return failed_record(failure, "cookie")

    return unauthenticated("A standard MiniMax API key (sk-api-) cannot read the Coding Plan; "
                           "use a Coding Plan key (sk-cp-) or a session cookie")
