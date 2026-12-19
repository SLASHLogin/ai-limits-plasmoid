# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's museai.js (https://github.com/steipete/CodexBar, MIT).
"""Muse (muse.ai): the weekly token allowance of the Free, Power and Maximum plans.

muse.ai has no usage API. The website's settings dialog calls a Next.js server
action (`fetchSubscriptionAction`) whose ID changes on every deploy, so the
ID is discovered from the signed-in page's JavaScript chunks: the app chunk
names the lazy settings module, the loader lists that module's chunks, and
one of them holds the action reference. A working ID is cached under the
user cache directory; a stale one (HTTP 400/404/409) is rediscovered once.
The action answers React flight rows; the one with `success` holds the plan.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from ._web import session_expired, web_failure
from ._sdk import BROWSER_UA, Context, Response, dig, error, num, ok, period_label, window

SPEC = {
    "id": "museai",
    "name": "Muse",
    "shortName": "M",
    "symbol": "museai-symbolic.svg",
    "url": "https://muse.ai",
    "defaultDetail": "Paste a muse.ai Cookie header to read weekly usage",
    "auth": "web",
    "setup": "cookie in providers.json (a Cookie header from a signed-in muse.ai request), or browser cookies",
    "source": "POST https://muse.ai/ (Next.js server action fetchSubscriptionAction, discovered from the page's chunks)",
    "values": "Weekly token allowance used (%), top-up tokens used (%)",
    "icon": {"from": "Lobe Icons muse.svg", "license": "MIT", "mark": "Muse logo", "owner": "Meta Platforms, Inc."},
}

ORIGIN = "https://muse.ai"
STALE = (400, 404, 409)
CHUNK = re.compile(r"static/(?:immutable/)?chunks/[\w~.-]+\.js")
SETTINGS_MODULE = re.compile(r"\.A\((\d+)\)\.then\(\(\{[^}]*Settings")
ACTION = re.compile(r'"([0-9a-f]{40,})",[^"]{0,200}"fetchSubscriptionAction"')
FLIGHT_ROW = re.compile(r"^[0-9a-f]+:(\{.*\})\s*$")
TOKENS_LEFT = re.compile(r"\(([^()]+ tokens left)\)")
LOGGED_OUT = '"prelude":{"user":{"kind":"loggedOut"'
MAX_PAGE_CHUNKS, MAX_SETTINGS_CHUNKS, BATCH = 96, 32, 8
MAX_TEXT = 8 * 1024 * 1024


class DiscoveryFailed(Exception):
    pass


def signed_out(response: Response) -> bool:
    if response.status in (401, 403):
        return True
    if (response.header("Location") or "").startswith("https://auth.muse.ai/"):
        return True
    if (response.url or "").startswith("https://auth.muse.ai/"):
        return True
    return LOGGED_OUT in re.sub(r'\\+"', '"', response.text)


def chunk_paths(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for path in CHUNK.findall(text):
        seen.setdefault(f"/_next/{path}", None)
    return list(seen)


def fetch_chunks(ctx: Context, paths: list[str]) -> list[str]:
    bodies = []
    for path in paths:
        # Static chunks are public: no session cookie.
        response = ctx.get(f"{ORIGIN}{path}", headers={"Accept": "*/*", "User-Agent": BROWSER_UA})
        bodies.append(response.text if response.ok else "")
    return bodies


def discover(ctx: Context, cookie: str) -> str | None:
    """The current action ID; None when muse.ai treats the session as signed out."""
    page = ctx.get(f"{ORIGIN}/", headers={"Cookie": cookie, "Accept": "text/html", "User-Agent": BROWSER_UA})
    if signed_out(page):
        return None
    if not page.ok:
        raise DiscoveryFailed(f"muse.ai returned HTTP {page.status}" if not page.error else page.error)
    paths = chunk_paths(page.text)[:MAX_PAGE_CHUNKS]
    text = ""
    for start in range(0, len(paths), BATCH):
        text += "\n" + "\n".join(fetch_chunks(ctx, paths[start:start + BATCH]))
        if len(text) > MAX_TEXT:
            break
        module = SETTINGS_MODULE.search(text)
        if not module:
            continue
        loader = re.search(
            r"[,{\[]" + module.group(1) + r",\w+=>\{\w+\.v\(\w+=>Promise\.all\(\[([^\]]*)", text)
        if not loader:
            continue
        settings = chunk_paths(loader.group(1))[:MAX_SETTINGS_CHUNKS]
        for inner in range(0, len(settings), BATCH):
            for body in fetch_chunks(ctx, settings[inner:inner + BATCH]):
                found = ACTION.search(body)
                if found:
                    return found.group(1)
        break
    raise DiscoveryFailed("Could not find a working muse.ai subscription action; muse.ai may have changed")


def post(ctx: Context, cookie: str, action: str) -> Response:
    return ctx.post(f"{ORIGIN}/", data=json.dumps([{"includeAgreement": True}]).encode("utf-8"), headers={
        "Cookie": cookie,
        "Accept": "text/x-component",
        "Next-Action": action,
        "Origin": ORIGIN,
        # muse.ai answers 403 to server actions that do not look like same-origin browser fetches.
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Content-Type": "text/plain;charset=UTF-8",
        "User-Agent": BROWSER_UA,
    })


def subscription(response: Response) -> dict[str, Any] | None:
    found = None
    for line in response.text.split("\n"):
        match = FLIGHT_ROW.match(line)
        if not match:
            continue
        try:
            row = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("success") is True:
            found = row.get("subscription")
    return found if isinstance(found, dict) else None


def cache_file(ctx: Context) -> Any:
    return ctx.cache_home / "limit-widget" / "museai-action"


def cached_action(ctx: Context) -> str | None:
    text = ctx.read_text(cache_file(ctx))
    action = text.strip() if text else ""
    return action if re.fullmatch(r"[0-9a-f]{40,}", action) else None


def remember_action(ctx: Context, action: str | None) -> None:
    path = cache_file(ctx)
    if action:
        ctx.write_private(path, action + "\n")
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["muse.ai"])
    if not cookie:
        return None

    action = cached_action(ctx)
    response = post(ctx, cookie, action) if action else None
    if response is None or (not signed_out(response) and response.status in STALE):
        remember_action(ctx, None)
        try:
            action = discover(ctx, cookie)
        except DiscoveryFailed as failed:
            return error(str(failed))
        if action is None:
            return session_expired("muse.ai")
        response = post(ctx, cookie, action)
        if not signed_out(response) and response.status in STALE:
            return error("The muse.ai subscription action changed; refresh to retry")
    if signed_out(response):
        return session_expired("muse.ai")
    if response.status != 200 or response.error:
        return web_failure(response, "muse.ai")

    sub = subscription(response)
    percent = dig(sub, "usage", "percentUsed")
    try:
        valid_percent = not isinstance(percent, bool) and isinstance(percent, (int, float)) and math.isfinite(float(percent))
    except OverflowError:
        valid_percent = False
    if sub is None or not valid_percent:
        return error("Unexpected muse.ai response")
    remember_action(ctx, action)

    windows = [window("week", period_label(7 * 24 * 60), used_percent=percent, reset_at=dig(sub, "usage", "resetsAt"))]
    # Top-ups never expire and sit outside the weekly allowance.
    left, total = num(sub.get("topupBalance")), num(sub.get("topupTotal"))
    if left is not None and total is not None and total > 0:
        try:
            ratio = (total - left) / total
            if math.isfinite(ratio):
                windows.append(window("topup", "Top-up", used_percent=max(0.0, min(1.0, ratio)) * 100))
        except OverflowError:
            pass

    plan = dig(sub, "tier", "name") or sub.get("usageRowLabel")
    tokens = TOKENS_LEFT.search(sub.get("usageRowValueLabel") or "") if isinstance(sub.get("usageRowValueLabel"), str) else None
    parts = [part for part in (plan if isinstance(plan, str) else None, tokens.group(1) if tokens else None) if part]
    return ok(windows, detail=" · ".join(parts) or None)
