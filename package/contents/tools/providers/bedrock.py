# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Bedrock provider (https://github.com/steipete/CodexBar, MIT).
"""AWS Bedrock: this month's Bedrock spend from Cost Explorer, against an
optional budget, plus rolling 14-day Claude activity from CloudWatch.

Requests are signed with AWS Signature Version 4 (hmac + hashlib). Credentials
are static keys (providers.json or the usual AWS_* variables) or a named
profile. A profile is resolved with `aws configure export-credentials`, as in
CodexBar, so SSO and assume-role profiles work; without the AWS CLI, static
keys for the profile are read from ~/.aws/credentials and ~/.aws/config.

AWS bills every Cost Explorer request ($0.01 each), so a measured monthly
total is kept for six hours in this widget's own cache file, keyed by a hash
of the access key ID, region, and month. Nothing else is written. CloudWatch
activity is best-effort: without cloudwatch:GetMetricData the spend still
shows.
"""

from __future__ import annotations

import configparser
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qsl, quote, urlsplit

from ._sdk import Context, dig, error, failure, forbidden, money, num, ok, unauthenticated, window

SPEC = {
    "id": "bedrock",
    "name": "Bedrock",
    "shortName": "B",
    "symbol": "bedrock-symbolic.svg",
    "url": "https://console.aws.amazon.com/bedrock",
    "defaultDetail": "Add AWS keys or a profile to read Bedrock spend",
    "auth": "api",
    "setup": "accessKeyId + secretAccessKey (+ sessionToken), or profile, in providers.json; or AWS_ACCESS_KEY_ID / "
             "AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN, or AWS_PROFILE; region / AWS_REGION; optional budget "
             "(USD) or CODEXBAR_BEDROCK_BUDGET. Each Cost Explorer request costs $0.01; spend is cached for 6h",
    "source": "POST https://ce.us-east-1.amazonaws.com GetCostAndUsage; CloudWatch GetMetricData (AWS/Bedrock)",
    "values": "Month-to-date Bedrock spend (against a budget when set), Claude tokens and requests over 14 days",
    "icon": {"from": "Lobe Icons bedrock.svg", "license": "MIT", "mark": "Amazon Bedrock logo",
             "owner": "Amazon.com, Inc."},
}

CE_REGION = "us-east-1"
CE_URL = "https://ce.us-east-1.amazonaws.com/"
DEFAULT_REGION = "us-east-1"
CACHE_SECONDS = 6 * 60 * 60
LOOKBACK_DAYS = 14
MAX_PAGES = 20
REGION_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+-[0-9]+$")
PARTITION_SUFFIXES = (
    ("cn-", "amazonaws.com.cn"),
    ("eusc-", "amazonaws.eu"),
    ("us-iso-", "c2s.ic.gov"),
    ("us-isob-", "sc2s.sgov.gov"),
    ("eu-isoe-", "cloud.adc-e.uk"),
    ("us-isof-", "csp.hci.ic.gov"),
)
AUTH_FAILURES = {"UnrecognizedClientException", "InvalidClientTokenId", "ExpiredTokenException",
                 "InvalidSignatureException", "IncompleteSignatureException"}
CLAUDE_METRICS = (("inputTokens", "InputTokenCount"), ("outputTokens", "OutputTokenCount"),
                  ("requests", "Invocations"))


# --- Signature Version 4 ----------------------------------------------------------


def _hmac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def _encode(text: str) -> str:
    return quote(text, safe="-._~")


def sigv4_headers(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes,
    *,
    access_key: str,
    secret_key: str,
    session_token: str | None,
    region: str,
    service: str,
    when: datetime,
) -> dict[str, str]:
    """`headers` plus X-Amz-Date, the session token, and Authorization.

    Every given header is signed, together with Host (taken from the URL).
    """
    amz_date = when.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    date_stamp = amz_date[:8]
    out = dict(headers)
    out["X-Amz-Date"] = amz_date
    if session_token:
        out["X-Amz-Security-Token"] = session_token
    parts = urlsplit(url)
    canonical = {"host": parts.netloc}
    for name, value in out.items():
        canonical[name.lower()] = " ".join(str(value).split())
    names = sorted(canonical)
    signed_headers = ";".join(names)
    query = "&".join(sorted(f"{_encode(k)}={_encode(v)}" for k, v in parse_qsl(parts.query, keep_blank_values=True)))
    path = "/".join(_encode(segment) for segment in (parts.path or "/").split("/"))
    canonical_request = "\n".join([
        method.upper(),
        path,
        query,
        "".join(f"{name}:{canonical[name]}\n" for name in names),
        signed_headers,
        hashlib.sha256(body).hexdigest(),
    ])
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()])
    key = _hmac(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    for step in (region, service, "aws4_request"):
        key = _hmac(key, step)
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    out["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={signature}")
    return out


# --- credentials ----------------------------------------------------------------


def _shared_files(ctx: Context, profile: str) -> tuple[dict[str, str], str | None]:
    """Static keys and region for a profile from the AWS shared files."""
    def section(path_value: str, names: tuple[str, ...]) -> dict[str, str]:
        text = ctx.read_text(path_value)
        if not text:
            return {}
        parser = configparser.RawConfigParser()
        try:
            parser.read_string(text)
        except configparser.Error:
            return {}
        for name in names:
            if parser.has_section(name):
                return {k.lower(): v.strip() for k, v in parser.items(name)}
        return {}

    credentials_file = ctx.env.get("AWS_SHARED_CREDENTIALS_FILE", "").strip() or "~/.aws/credentials"
    config_file = ctx.env.get("AWS_CONFIG_FILE", "").strip() or "~/.aws/config"
    config_names = (f"profile {profile}",) + (("default",) if profile == "default" else ())
    creds = section(credentials_file, (profile,))
    config = section(config_file, config_names)
    keys = creds if creds.get("aws_access_key_id") else config
    return keys, config.get("region") or None


def resolve(ctx: Context) -> tuple[dict[str, str] | None, str, dict[str, Any] | None] | None:
    """(credentials, region, problem); None when Bedrock is not set up."""
    access = ctx.setting("accessKeyId", ("AWS_ACCESS_KEY_ID",))
    secret = ctx.secret("secretAccessKey", ("AWS_SECRET_ACCESS_KEY",))
    token = ctx.secret("sessionToken", ("AWS_SESSION_TOKEN",))
    profile = ctx.setting("profile", ("AWS_PROFILE",))
    explicit_region = ctx.setting("region", ("AWS_REGION", "AWS_DEFAULT_REGION"))
    mode = str(ctx.setting("authMode", ("CODEXBAR_BEDROCK_AUTH_MODE",), "")).lower()
    if mode not in ("keys", "profile"):
        mode = "keys" if access and secret else "profile" if profile else ""

    if mode == "keys":
        if not (access and secret):
            return None
        return {"access": str(access), "secret": str(secret), "token": token or ""}, \
            str(explicit_region or DEFAULT_REGION), None
    if mode != "profile" or not profile:
        return None

    profile = str(profile).strip()
    if not profile or profile.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._/@:+=-]{1,128}", profile):
        return None, "", error("Invalid AWS profile name")
    aws = ctx.setting("awsCliPath", ("AWS_CLI_PATH",)) or ("aws" if ctx.which("aws") else None)
    if aws:
        # --profile picks the profile; AWS_PROFILE would break credential_source = Environment.
        env = {k: v for k, v in ctx.env.items() if k != "AWS_PROFILE"}
        result = ctx.run([str(aws), "configure", "export-credentials", "--profile", profile, "--format", "process"],
                         env=env)
        if result is None:
            return None, "", error("The AWS CLI could not be started")
        if result.returncode != 0:
            lowered = result.stderr.lower()
            if "sso login" in lowered or "expired" in lowered:
                return None, "", unauthenticated("AWS session expired; run aws sso login for the profile")
            return None, "", error("The AWS CLI could not export the profile's credentials")
        try:
            exported = json.loads(result.stdout)
        except ValueError:
            exported = None
        access = str(dig(exported, "AccessKeyId") or "").strip()
        secret = str(dig(exported, "SecretAccessKey") or "").strip()
        if not (access and secret):
            return None, "", error("Could not read the AWS CLI's exported credentials")
        region = explicit_region
        if not region:
            answer = ctx.run([str(aws), "configure", "get", "region", "--profile", profile], env=env)
            region = answer.stdout.strip() if answer and answer.returncode == 0 else ""
        creds = {"access": access, "secret": secret, "token": str(dig(exported, "SessionToken") or "").strip()}
        return creds, str(region or DEFAULT_REGION), None

    keys, file_region = _shared_files(ctx, profile)
    access = keys.get("aws_access_key_id", "")
    secret = keys.get("aws_secret_access_key", "")
    if not (access and secret):
        return None, "", error("Install the AWS CLI to use this profile (SSO or assume-role)")
    creds = {"access": access, "secret": secret, "token": keys.get("aws_session_token", "")}
    return creds, str(explicit_region or file_region or DEFAULT_REGION), None


# --- Cost Explorer ----------------------------------------------------------------


def month_range(now: datetime) -> tuple[str, str]:
    """Cost Explorer's UTC month to date: the 1st through tomorrow (exclusive end)."""
    today = now.astimezone(timezone.utc).date()
    return today.replace(day=1).isoformat(), (today + timedelta(days=1)).isoformat()


def next_month(now: datetime) -> datetime:
    current = now.astimezone(timezone.utc)
    year, month = (current.year + 1, 1) if current.month == 12 else (current.year, current.month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc)


def _aws_error_type(data: Any) -> str:
    for candidate in (dig(data, "__type"), dig(data, "code"), dig(data, "Code"), dig(data, "Error", "Code")):
        if isinstance(candidate, str) and candidate:
            return candidate.rsplit("#", 1)[-1]
    return ""


def signed_post(ctx: Context, url: str, target: str, content_type: str, payload: dict[str, Any],
                creds: dict[str, str], region: str, service: str) -> Any:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = sigv4_headers(
        "POST", url,
        {"Content-Type": content_type, "X-Amz-Target": target,
         "X-Amz-Content-Sha256": hashlib.sha256(body).hexdigest()},
        body,
        access_key=creds["access"], secret_key=creds["secret"], session_token=creds["token"] or None,
        region=region, service=service, when=ctx.now(),
    )
    return ctx.post(url, headers=headers, data=body, timeout=15)


def cache_file(ctx: Context) -> Path:
    return ctx.cache_home / "limit-widget" / "bedrock-spend.json"


def cached_spend(ctx: Context, key: str) -> float | None:
    data = ctx.read_json(cache_file(ctx))
    if not isinstance(data, dict) or data.get("key") != key:
        return None
    amount = num(data.get("amount"), allow_negative=True)
    try:
        stamp = datetime.fromisoformat(str(data.get("fetchedAt")))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        # A cache written without a zone is read as UTC, not as a crash.
        stamp = stamp.replace(tzinfo=timezone.utc)
    age = (ctx.now() - stamp).total_seconds()
    return amount if amount is not None and 0 <= age < CACHE_SECONDS else None


def store_spend(ctx: Context, key: str, amount: float) -> None:
    ctx.write_private(cache_file(ctx), json.dumps({"key": key, "amount": amount, "fetchedAt": ctx.now().isoformat()}))


def monthly_spend(ctx: Context, creds: dict[str, str], region: str) -> tuple[float | None, dict[str, Any] | None]:
    start, end = month_range(ctx.now())
    key = hashlib.sha256(f"{creds['access']}|{region}|{start}|{end}".encode("utf-8")).hexdigest()
    cached = cached_spend(ctx, key)
    if cached is not None:
        return cached, None

    total = 0.0
    seen: set[str] = set()
    page_token = None
    while True:
        payload: dict[str, Any] = {
            "TimePeriod": {"Start": start, "End": end},
            "Granularity": "MONTHLY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
        }
        if page_token:
            payload["NextPageToken"] = page_token
        response = signed_post(ctx, CE_URL, "AWSInsightsIndexService.GetCostAndUsage", "application/x-amz-json-1.1",
                               payload, creds, CE_REGION, "ce")
        if not response.ok:
            kind = _aws_error_type(response.data) if response.status == 400 else ""
            if kind == "DataUnavailableException":
                return None, error("Spend unavailable: Cost Explorer has no data yet")
            if kind in AUTH_FAILURES:
                return None, unauthenticated("AWS rejected the credentials")
            if kind == "AccessDeniedException":
                return None, forbidden("The AWS credentials lack ce:GetCostAndUsage")
            return None, failure(response, "AWS Cost Explorer request")
        page = response.data
        results = dig(page, "ResultsByTime")
        if not isinstance(results, list):
            return None, error("Cost Explorer answered without ResultsByTime")
        for result in results:
            for group in dig(result, "Groups") or []:
                service = dig(group, "Keys", 0)
                amount = num(dig(group, "Metrics", "UnblendedCost", "Amount"), allow_negative=True)
                # Bedrock models and Bedrock credits both count; other services do not.
                if isinstance(service, str) and "bedrock" in service.lower() and amount is not None:
                    total += float(amount)
        next_token = dig(page, "NextPageToken")
        if not isinstance(next_token, str) or not next_token.strip():
            break
        if next_token in seen:
            return None, error("Cost Explorer repeated a page token")
        seen.add(next_token)
        # Every page is a billed request; stop rather than page on and on.
        if len(seen) >= MAX_PAGES:
            return None, error("Cost Explorer returned too many pages")
        page_token = next_token
    store_spend(ctx, key, total)
    return total, None


# --- CloudWatch -------------------------------------------------------------------


def cloudwatch_url(region: str) -> str | None:
    if not REGION_PATTERN.fullmatch(region):
        return None
    suffix = next((s for prefix, s in PARTITION_SUFFIXES if region.startswith(prefix)), "amazonaws.com")
    return f"https://monitoring.{region}.{suffix}/"


def claude_activity(ctx: Context, creds: dict[str, str], region: str) -> dict[str, int] | None:
    """Rolling 14-day Claude input/output tokens and requests; None on any failure."""
    url = cloudwatch_url(region)
    if not url:
        return None
    now = ctx.now()
    queries = [
        {"Id": metric_id,
         "Expression": f"SUM(SEARCH('{{AWS/Bedrock,ModelId}} MetricName=\"{name}\" claude', 'Sum', 86400))",
         "ReturnData": True}
        for metric_id, name in CLAUDE_METRICS
    ]
    totals = {metric_id: 0.0 for metric_id, _ in CLAUDE_METRICS}
    seen: set[str] = set()
    next_token = None
    while True:
        if len(seen) >= MAX_PAGES:
            return None
        payload: dict[str, Any] = {
            "StartTime": now.timestamp() - LOOKBACK_DAYS * 86400,
            "EndTime": now.timestamp(),
            "ScanBy": "TimestampAscending",
            "MetricDataQueries": queries,
        }
        if next_token:
            payload["NextToken"] = next_token
        response = signed_post(ctx, url, "GraniteServiceVersion20100801.GetMetricData", "application/x-amz-json-1.0",
                               payload, creds, region, "monitoring")
        data = response.data if response.ok else None
        if not isinstance(data, dict) or data.get("Messages"):
            return None
        for result in data.get("MetricDataResults") or []:
            metric_id = dig(result, "Id")
            if metric_id not in totals or dig(result, "StatusCode") != "Complete":
                return None
            for value in dig(result, "Values") or []:
                number = num(value)
                if number is None:
                    return None
                totals[metric_id] += float(number)
        next_token = data.get("NextToken")
        if not isinstance(next_token, str) or not next_token.strip():
            break
        if next_token in seen:
            return None
        seen.add(next_token)
    return {metric_id: int(round(value)) for metric_id, value in totals.items()}


def compact(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1000:
        return f"{count / 1000:.1f}K"
    return str(count)


def fetch(ctx: Context) -> dict[str, Any] | None:
    resolved = resolve(ctx)
    if resolved is None:
        return None
    creds, region, problem = resolved
    if problem:
        return problem

    spend, problem = monthly_spend(ctx, creds, region)
    if problem:
        return problem
    activity = claude_activity(ctx, creds, region)

    budget = num(ctx.setting("budget", ("CODEXBAR_BEDROCK_BUDGET",)))
    windows = []
    parts = []
    if budget and budget > 0:
        windows.append(window("budget", "Month", used=max(0.0, spend), limit=budget, currency="USD",
                              reset_at=next_month(ctx.now()).isoformat()))
    else:
        parts.append(f"{money(spend)} this month")
    if activity:
        tokens = activity["inputTokens"] + activity["outputTokens"]
        parts.append(f"Claude 14d: {compact(tokens)} tokens, {compact(activity['requests'])} requests")
    return ok(windows, detail=", ".join(parts) or None)
