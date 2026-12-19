# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's GeminiStatusProbe.swift (https://github.com/steipete/CodexBar, MIT).
"""Gemini CLI: the daily request quota per model family (Pro, Flash, Flash Lite).

Reads the Google sign-in Gemini CLI keeps in ~/.gemini/oauth_creds.json and
asks Code Assist: loadCodeAssist for the project and tier, then
retrieveUserQuota for the buckets. An expired access token is refreshed in
memory with the OAuth client the installed Gemini CLI ships; the CLI's file
is never written. Only the default OAuth path is ported, not CodexBar's
opt-in Gemini-app cookie source.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._sdk import Context, dig, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "gemini",
    "name": "Gemini",
    "shortName": "GE",
    "symbol": "gemini-symbolic.svg",
    "url": "https://gemini.google.com",
    "defaultDetail": "Sign in to Gemini CLI with a Google account to read usage",
    "auth": "oauth",
    "setup": "sign in to Gemini CLI with Google (~/.gemini/oauth_creds.json); token refresh uses the installed "
             "CLI's OAuth client, or GEMINI_OAUTH_CLIENT_ID / GEMINI_OAUTH_CLIENT_SECRET / GEMINI_OAUTH2_JS_PATH",
    "source": "POST https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist and :retrieveUserQuota",
    "values": "Daily quota (percent used) for Pro, Flash, and Flash Lite models; plan",
    "icon": {"from": "Lobe Icons gemini.svg", "license": "MIT", "mark": "Gemini logo", "owner": "Google LLC"},
}

CODE_ASSIST = "https://cloudcode-pa.googleapis.com/v1internal"
PROJECTS = "https://cloudresourcemanager.googleapis.com/v1/projects"
TOKEN = "https://oauth2.googleapis.com/token"
OAUTH_FILE = "dist/src/code_assist/oauth2.js"
CLIENT_ID = re.compile(r"(?:const|let|var)?\s*OAUTH_CLIENT_ID\s*=\s*['\"]([\w\-\.]+)['\"]\s*;")
CLIENT_SECRET = re.compile(r"(?:const|let|var)?\s*OAUTH_CLIENT_SECRET\s*=\s*['\"]([\w\-]+)['\"]\s*;")
DEPRECATED = ("Google no longer serves Gemini CLI sign-in for individual, AI Pro, or Ultra accounts; "
              "use Antigravity instead")


class Deprecated(Exception):
    pass


def deprecation_signal(text: str) -> bool:
    lowered = text.lower()
    if "unsupported_client" in lowered or "ineligibletiererror" in lowered:
        return True
    if "migrate" in lowered and "antigravity" in lowered and "gemini" in lowered:
        return True
    return "no longer supported" in lowered and "gemini code assist" in lowered


def claims(token: Any) -> dict[str, Any]:
    if not isinstance(token, str) or token.count(".") < 1:
        return {}
    part = token.split(".")[1]
    try:
        value = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


# --- the OAuth client the Gemini CLI ships ----------------------------------------


def client_from_text(text: str | None) -> tuple[str, str] | None:
    if not text:
        return None
    found_id, found_secret = CLIENT_ID.search(text), CLIENT_SECRET.search(text)
    return (found_id.group(1), found_secret.group(1)) if found_id and found_secret else None


def client_from_package(ctx: Context, root: Path) -> tuple[str, str] | None:
    for path in (root / OAUTH_FILE, root / "node_modules/@google/gemini-cli-core" / OAUTH_FILE,
                 root / "bundle/gemini.js"):
        found = client_from_text(ctx.read_text(path))
        if found:
            return found
    bundle = root / "bundle"
    if ctx.home == Path.home() or bundle.is_relative_to(ctx.home):
        try:
            scripts = sorted(bundle.glob("*.js"), key=lambda path: path.name != "gemini.js")
        except OSError:
            return None
        for path in scripts:
            found = client_from_text(ctx.read_text(path))
            if found:
                return found
    return None


def package_root(ctx: Context, start: Path) -> Path | None:
    current = start if start.is_dir() else start.parent
    for _ in range(9):
        for relative in ("package.json", "lib/node_modules/@google/gemini-cli/package.json",
                         "libexec/lib/node_modules/@google/gemini-cli/package.json"):
            manifest = current / relative
            data = ctx.read_json(manifest)
            if isinstance(data, dict) and data.get("name") == "@google/gemini-cli":
                return manifest.parent
        if current.parent == current:
            return None
        current = current.parent
    return None


def oauth_client(ctx: Context) -> tuple[str, str] | None:
    client_id = ctx.env.get("GEMINI_OAUTH_CLIENT_ID", "").strip()
    client_secret = ctx.env.get("GEMINI_OAUTH_CLIENT_SECRET", "").strip()
    if client_id and client_secret:
        return client_id, client_secret
    js_path = ctx.env.get("GEMINI_OAUTH2_JS_PATH", "").strip()
    if js_path:
        found = client_from_text(ctx.read_text(js_path))
        if found:
            return found
    binary = ctx.which("gemini")
    if binary:
        real = Path(binary).resolve()
        base = real.parent.parent
        nested = "node_modules/@google/gemini-cli/node_modules/@google/gemini-cli-core/" + OAUTH_FILE
        for path in (base / "libexec/lib" / nested, base / "lib" / nested,
                     base / "share/gemini-cli/node_modules/@google/gemini-cli-core" / OAUTH_FILE,
                     base.parent / "gemini-cli-core" / OAUTH_FILE,
                     base / "node_modules/@google/gemini-cli-core" / OAUTH_FILE):
            found = client_from_text(ctx.read_text(path))
            if found:
                return found
        root = package_root(ctx, real)
        found = client_from_package(ctx, root) if root else None
        if found:
            return found
    prefixes = [ctx.home / ".npm-global/lib", ctx.home / ".local/lib"]
    if ctx.home == Path.home():
        prefixes = [Path("/usr/local/lib"), Path("/usr/lib"), *prefixes]
    for prefix in prefixes:
        for path in (prefix / "node_modules/@google/gemini-cli-core" / OAUTH_FILE,
                     prefix / "node_modules/@google/gemini-cli/node_modules/@google/gemini-cli-core" / OAUTH_FILE):
            found = client_from_text(ctx.read_text(path))
            if found:
                return found
        found = client_from_package(ctx, prefix / "node_modules/@google/gemini-cli")
        if found:
            return found
    return None


def refresh(ctx: Context, refresh_token: str) -> tuple[str | None, dict[str, Any] | None]:
    """(a fresh access token, or None and the record explaining why)."""
    client = oauth_client(ctx)
    if client is None:
        return None, error("Could not refresh the Gemini sign-in: Gemini CLI's OAuth client was not found; "
                           "reinstall Gemini CLI or set GEMINI_OAUTH_CLIENT_ID and GEMINI_OAUTH_CLIENT_SECRET")
    response = ctx.post(TOKEN, form={"client_id": client[0], "client_secret": client[1],
                                     "refresh_token": refresh_token, "grant_type": "refresh_token"})
    if not response.ok:
        if deprecation_signal(response.text):
            return None, error(DEPRECATED)
        if response.error:
            return None, failure(response, "Gemini token refresh")
        return None, unauthenticated("Gemini sign-in expired; run gemini to sign in again")
    token = dig(response.data, "access_token")
    if not isinstance(token, str) or not token:
        return None, error("Could not parse the Gemini token refresh")
    return token, None


# --- Code Assist ------------------------------------------------------------------


def code_assist(ctx: Context, token: str, hosted_domain: Any) -> dict[str, Any]:
    response = ctx.post(f"{CODE_ASSIST}:loadCodeAssist", bearer=token,
                        json_body={"metadata": {"ideType": "GEMINI_CLI", "pluginType": "GEMINI"}})
    if not response.ok:
        if not response.error and deprecation_signal(response.text):
            raise Deprecated()
        return {}
    data = response.data if isinstance(response.data, dict) else {}
    project = data.get("cloudaicompanionProject")
    if isinstance(project, dict):
        project = project.get("id") or project.get("projectId")
    paid = dig(data, "paidTier", "name")
    paid = paid.strip() if isinstance(paid, str) and paid.strip() else None
    ineligible = data.get("ineligibleTiers") if isinstance(data.get("ineligibleTiers"), list) else []
    unsupported = paid is None and not hosted_domain and any(
        isinstance(entry, dict) and any(isinstance(entry.get(key), str) and deprecation_signal(entry[key])
                                        for key in ("reasonCode", "reasonMessage"))
        for entry in ineligible)
    tier = dig(data, "currentTier", "id")
    if tier is None and unsupported:
        raise Deprecated()
    return {
        "project": project.strip() if isinstance(project, str) and project.strip() else None,
        "tier": tier if isinstance(tier, str) else None,
        "paid": paid,
        "unsupported": unsupported,
    }


def discover_project(ctx: Context, token: str) -> str | None:
    response = ctx.get(PROJECTS, bearer=token)
    projects = dig(response.data, "projects") if response.ok else None
    for project in projects if isinstance(projects, list) else []:
        project_id = project.get("projectId") if isinstance(project, dict) else None
        if not isinstance(project_id, str):
            continue
        labels = project.get("labels") if isinstance(project.get("labels"), dict) else {}
        if project_id.startswith("gen-lang-client") or "generative-language" in labels:
            return project_id
    return None


def plan(status: dict[str, Any], hosted_domain: Any) -> str | None:
    if status.get("paid"):
        return status["paid"]
    tier = status.get("tier")
    if tier == "standard-tier":
        return "Paid"
    if tier == "free-tier":
        return "Workspace" if hosted_domain else "Free"
    if tier == "legacy-tier":
        return "Legacy"
    return None


def quota_windows(data: Any) -> list[dict[str, Any] | None]:
    buckets = dig(data, "buckets")
    lowest: dict[str, tuple[float, Any]] = {}
    for bucket in buckets if isinstance(buckets, list) else []:
        if not isinstance(bucket, dict) or not isinstance(bucket.get("modelId"), str):
            continue
        fraction = num(bucket.get("remainingFraction"), allow_negative=True)
        if fraction is None:
            continue
        model = bucket["modelId"]
        # Per model the lowest remaining bucket wins (usually input tokens).
        if model not in lowest or fraction < lowest[model][0]:
            lowest[model] = (float(fraction), bucket.get("resetTime"))

    def family(id: str, label: str, matches) -> dict[str, Any] | None:
        picked = None
        for model in sorted(lowest):
            if matches(model.lower()) and (picked is None or lowest[model][0] < picked[0]):
                picked = lowest[model]
        if picked is None:
            return None
        return window(id, label, remaining_percent=picked[0] * 100, reset_at=picked[1])

    return [
        family("pro", "Pro", lambda model: "pro" in model),
        family("flash", "Flash", lambda model: "flash" in model and "flash-lite" not in model),
        family("flash-lite", "Flash Lite", lambda model: "flash-lite" in model),
    ]


def fetch(ctx: Context) -> dict[str, Any] | None:
    credentials = ctx.read_json("~/.gemini/oauth_creds.json")
    if not isinstance(credentials, dict):
        return None
    settings = ctx.read_json("~/.gemini/settings.json")
    selected = dig(settings, "security", "auth", "selectedType")
    if selected in ("api-key", "gemini-api-key"):
        return error("Gemini API-key sign-in has no quota to read; sign in with a Google account")
    if selected == "vertex-ai":
        return error("Gemini Vertex AI sign-in has no quota to read; sign in with a Google account")

    token = credentials.get("access_token") if isinstance(credentials.get("access_token"), str) else None
    expiry = num(credentials.get("expiry_date"))
    expired = False
    if expiry is not None:
        try:
            expired = datetime.fromtimestamp(expiry / 1000, timezone.utc) < ctx.now()
        except (OverflowError, OSError, ValueError):
            expired = expiry <= 0
    if not token or expired:
        refresh_token = credentials.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            return unauthenticated("Gemini sign-in expired; run gemini to sign in again")
        token, problem = refresh(ctx, refresh_token)
        if problem:
            return problem
    hosted_domain = claims(credentials.get("id_token")).get("hd")

    try:
        status = code_assist(ctx, token, hosted_domain)
    except Deprecated:
        return error(DEPRECATED)
    project = status.get("project") or discover_project(ctx, token)
    response = ctx.post(f"{CODE_ASSIST}:retrieveUserQuota", bearer=token,
                        json_body={"project": project} if project else {})
    if not response.ok:
        if not response.error and deprecation_signal(response.text):
            return error(DEPRECATED)
        if response.status == 401:
            return unauthenticated("Gemini sign-in expired; run gemini to sign in again")
        if response.status == 403 and status.get("unsupported") and status.get("tier") != "standard-tier":
            return error(DEPRECATED)
        return failure(response, "Gemini quota request")
    windows = quota_windows(response.data)
    if not any(windows):
        return error("Gemini answered without quota buckets")
    return ok(windows, detail=plan(status, hosted_domain))
