# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's VertexAI provider (https://github.com/steipete/CodexBar, MIT).
"""Vertex AI: the most-used Vertex AI quota in the gcloud project.

Credentials are gcloud's Application Default Credentials. A user login
(`gcloud auth application-default login`) is refreshed in memory against
Google's token endpoint; gcloud keeps ownership of the file. A service-account
key needs a signed JWT, which the standard library cannot make, so its token
comes from `gcloud auth application-default print-access-token`, as in CodexBar.

Cloud Monitoring reports each quota's allocation usage and its limit as
separate time series over the last day. Usage and limit series are matched by
quota metric, limit name, and location, and the highest usage percentage is
shown: Google publishes no single allowance, so this is the quota closest to
its cap, not a share of a plan.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote

from ._sdk import Context, Response, dig, error, failure, forbidden, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "vertexai",
    "name": "Vertex AI",
    "shortName": "V",
    "symbol": "vertexai-symbolic.svg",
    "url": "https://console.cloud.google.com/vertex-ai",
    "defaultDetail": "Run gcloud auth application-default login to read Vertex AI quotas",
    "auth": "oauth",
    "setup": "gcloud auth application-default login and gcloud config set project PROJECT_ID; "
             "projectId in providers.json, or GOOGLE_CLOUD_PROJECT, overrides the project",
    "source": "Cloud Monitoring timeSeries for serviceruntime.googleapis.com/quota/allocation/usage "
              "and quota/limit (aiplatform.googleapis.com consumer_quota)",
    "values": "Highest Vertex AI quota usage in the project over the last 24 hours",
    "icon": {"from": "Lobe Icons vertexai.svg", "license": "MIT", "mark": "Vertex AI logo", "owner": "Google LLC"},
}

TOKEN_URL = "https://oauth2.googleapis.com/token"
MONITORING_URL = "https://monitoring.googleapis.com/v3/projects/{project}/timeSeries"
PROJECT_ENV = ("GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT", "CLOUDSDK_CORE_PROJECT")
USAGE_WINDOW = timedelta(hours=24)
MAX_PAGES = 100
LOGIN_HINT = "gcloud login expired; run gcloud auth application-default login"


def gcloud_dir(ctx: Context) -> Path:
    configured = ctx.env.get("CLOUDSDK_CONFIG", "").strip()
    return ctx.path(configured) if configured else ctx.path("~/.config/gcloud")


def credentials_path(ctx: Context) -> Path:
    explicit = ctx.setting("credentialsFile", ("GOOGLE_APPLICATION_CREDENTIALS",))
    if isinstance(explicit, str) and explicit:
        return ctx.path(explicit)
    return gcloud_dir(ctx) / "application_default_credentials.json"


CONFIG_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
PROJECT_ID = re.compile(r"^[A-Za-z0-9:._-]{1,128}$")


def valid_project_id(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned in (".", "..") or not PROJECT_ID.fullmatch(cleaned):
        return None
    return cleaned


def configured_project(ctx: Context) -> str | None:
    """gcloud's core/project from the active configuration (CodexBar reads
    config_default; gcloud names the active one in active_config)."""
    directory = gcloud_dir(ctx)
    raw_active = (ctx.read_text(directory / "active_config") or "").strip()
    active = raw_active if CONFIG_NAME.fullmatch(raw_active) else "default"
    text = ctx.read_text(directory / "configurations" / f"config_{active}")
    if text is None and active != "default":
        text = ctx.read_text(directory / "configurations" / "config_default")
    section = ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        key, sep, value = line.partition("=")
        if sep and key.strip() == "project" and section in ("", "core") and value.strip():
            return value.strip()
    return None


def project_id(ctx: Context, adc: dict[str, Any]) -> str | None:
    explicit = ctx.setting("projectId")
    if isinstance(explicit, str) and explicit:
        return explicit
    if is_service_account(adc):
        own = str(adc.get("project_id") or "").strip()
        if own:
            return own
    project = configured_project(ctx)
    if project:
        return project
    project = ctx.setting("projectId", PROJECT_ENV)
    if isinstance(project, str) and project:
        return project
    quota_project = str(adc.get("quota_project_id") or "").strip()
    return quota_project or None


def is_service_account(adc: dict[str, Any]) -> bool:
    return bool(str(adc.get("client_email") or "").strip() and str(adc.get("private_key") or "").strip())


def is_user_login(adc: dict[str, Any]) -> bool:
    return (
        isinstance(adc.get("client_id"), str)
        and isinstance(adc.get("client_secret"), str)
        and isinstance(adc.get("refresh_token"), str)
        and bool(adc["refresh_token"].strip())
    )


def user_access_token(ctx: Context, adc: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """A current access token, refreshed in memory when it is missing or
    within five minutes of expiry. Returns (token, None) or (None, record)."""
    token = str(adc.get("access_token") or "").strip()
    expiry = iso(adc.get("token_expiry"))
    if token and expiry and datetime.fromisoformat(expiry) > ctx.now() + timedelta(minutes=5):
        return token, None
    response = ctx.post(TOKEN_URL, form={
        "client_id": adc["client_id"],
        "client_secret": adc["client_secret"],
        "refresh_token": adc["refresh_token"],
        "grant_type": "refresh_token",
    })
    if response.status in (400, 401):
        return None, unauthenticated(LOGIN_HINT)
    if not response.ok:
        return None, failure(response, "gcloud token refresh")
    fresh = dig(response.data, "access_token")
    if not isinstance(fresh, str) or not fresh.strip():
        return None, error("gcloud token refresh returned no access token")
    return fresh.strip(), None


def service_account_token(ctx: Context) -> tuple[str | None, dict[str, Any] | None]:
    if not ctx.which("gcloud"):
        return None, error("Service-account credentials need the gcloud CLI to mint a token")
    # gcloud reads the service account from GOOGLE_APPLICATION_CREDENTIALS;
    # one named only in providers.json would otherwise be ignored, and gcloud
    # would mint a token for a different login.
    environment = {**ctx.env, "GOOGLE_APPLICATION_CREDENTIALS": str(credentials_path(ctx))}
    result = ctx.run(["gcloud", "auth", "application-default", "print-access-token"], env=environment)
    token = result.stdout.strip() if result and result.returncode == 0 else ""
    if not token:
        return None, unauthenticated("gcloud could not mint a token for the service account")
    return token, None


def quota_key(series: dict[str, Any]) -> tuple[str, str, str] | None:
    metric = dig(series, "metric", "labels") or {}
    resource = dig(series, "resource", "labels") or {}
    quota = metric.get("quota_metric") or resource.get("quota_id")
    if not isinstance(quota, str) or not quota:
        return None
    return quota, str(metric.get("limit_name") or ""), str(resource.get("location") or "global")


def point_value(point: Any) -> float | None:
    value = dig(point, "value", "doubleValue")
    if value is None:
        value = dig(point, "value", "int64Value")
    number = num(value, allow_negative=True)
    return None if number is None else float(number)


def time_series(ctx: Context, token: str, project: str, metric: str) -> tuple[dict | None, Response | None, str | None]:
    """Max value per quota key across every page of one metric's series."""
    now = ctx.now()
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    params = {
        "filter": (
            f'metric.type="serviceruntime.googleapis.com/quota/{metric}" '
            'AND resource.type="consumer_quota" '
            'AND resource.label.service="aiplatform.googleapis.com"'
        ),
        "interval.startTime": (now - USAGE_WINDOW).strftime(stamp),
        "interval.endTime": now.strftime(stamp),
        "aggregation.alignmentPeriod": "3600s",
        "aggregation.perSeriesAligner": "ALIGN_MAX",
        "view": "FULL",
    }
    buckets: dict[tuple[str, str, str], float] = {}
    seen: set[str] = set()
    page_token = None
    while True:
        query = dict(params)
        if page_token:
            query["pageToken"] = page_token
        response = ctx.get(MONITORING_URL.format(project=quote(project, safe="")), bearer=token, params=query)
        if not response.ok:
            return None, response, None
        data = response.data
        if not isinstance(data, dict):
            return None, None, "Cloud Monitoring answered without JSON"
        for series in data.get("timeSeries") or []:
            if not isinstance(series, dict):
                continue
            key = quota_key(series)
            values = [v for v in (point_value(p) for p in series.get("points") or []) if v is not None]
            if key is None or not values:
                continue
            buckets[key] = max(buckets.get(key, 0.0), max(values))
        next_token = data.get("nextPageToken")
        # A repeated cursor ends the walk after keeping this page.
        if not isinstance(next_token, str) or not next_token or next_token in seen:
            return buckets, None, None
        seen.add(next_token)
        if len(seen) >= MAX_PAGES:
            return None, None, "Cloud Monitoring page limit exceeded"
        page_token = next_token


def matching_limit(key: tuple[str, str, str], limits: dict[tuple[str, str, str], float]) -> float | None:
    exact = limits.get(key)
    if exact is not None and exact > 0:
        return exact
    quota, limit_name, location = key
    if limit_name:
        return None
    # Usage without a limit name matches only an unambiguous limit in its location.
    candidates = [value for (q, _, loc), value in limits.items() if value > 0 and q == quota and loc == location]
    return candidates[0] if len(candidates) == 1 else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    adc = ctx.read_json(credentials_path(ctx))
    if not isinstance(adc, dict):
        return None
    if is_service_account(adc):
        token, problem = service_account_token(ctx)
    elif is_user_login(adc):
        token, problem = user_access_token(ctx, adc)
    else:
        return None
    if problem:
        return problem

    raw_project = project_id(ctx, adc)
    if not raw_project:
        return error("No Google Cloud project; run gcloud config set project PROJECT_ID")
    project = valid_project_id(raw_project)
    if not project:
        return error("Invalid Google Cloud project ID")

    results: list[dict] = []
    for metric in ("allocation/usage", "limit"):
        buckets, response, problem_text = time_series(ctx, token, project, metric)
        if response is not None:
            if response.status == 401:
                return unauthenticated(LOGIN_HINT)
            if response.status == 403:
                return forbidden("No permission to read Cloud Monitoring in this project")
            return failure(response, "Cloud Monitoring request")
        if problem_text:
            return error(problem_text)
        results.append(buckets or {})
    usage, limits = results

    highest = None
    for key, used in usage.items():
        limit = matching_limit(key, limits)
        if limit is None:
            continue
        percent = used / limit * 100.0
        highest = percent if highest is None else max(highest, percent)
    if highest is None:
        return ok([], detail="No Vertex AI quota usage in the last 24h")
    return ok([window("quota", "Quota", used_percent=highest)], detail="Highest quota, last 24h")
