# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's AzureOpenAIUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Azure OpenAI: a reachability probe of one deployment.

Azure exposes no quota or spend to a deployment key, so, like CodexBar, this
sends a one-token chat completion and reports whether the deployment answered
and with which model. The probe is a (tiny) billable request.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlsplit

from ._sdk import Context, dig, error, failure, ok

SPEC = {
    "id": "azureopenai",
    "name": "Azure OpenAI",
    "shortName": "Z",
    "symbol": "azureopenai-symbolic.svg",
    "url": "https://ai.azure.com",
    "defaultDetail": "Add an Azure OpenAI key, endpoint, and deployment",
    "auth": "api",
    "setup": "apiKey, endpoint (https://<resource>.openai.azure.com), deployment, optional apiVersion in "
             "providers.json, or AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT_NAME, "
             "AZURE_OPENAI_API_VERSION",
    "source": "POST <endpoint>/openai/deployments/<deployment>/chat/completions (a one-token validation request)",
    "values": "Deployment status and model; no quota is exposed",
    "icon": {"from": "Lobe Icons azure.svg", "license": "MIT", "mark": "Azure logo", "owner": "Microsoft Corporation"},
}

DEFAULT_API_VERSION = "2024-10-21"


def endpoint_root(raw: str) -> str | None:
    """The endpoint as an HTTPS URL without query, user info, or a trailing slash."""
    text = raw.strip()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password or "%" in parts.netloc:
        return None
    return f"https://{parts.netloc}{parts.path}".rstrip("/")


def append_path(root: str, expected: list[str]) -> str:
    """Append the expected path, skipping any leading part the endpoint already ends with."""
    existing = [part.lower() for part in urlsplit(root).path.split("/") if part]
    shared = 0
    for count in range(len(expected), 0, -1):
        if existing[-count:] == expected[:count]:
            shared = count
            break
    return "/".join([root, *expected[shared:]])


def probe(root: str, deployment: str, api_version: str) -> tuple[str, dict[str, Any]]:
    if api_version.lower() == "v1":
        url = append_path(root, ["openai", "v1"]) + "/chat/completions"
        body = {"messages": [{"role": "user", "content": "ping"}], "model": deployment, "max_completion_tokens": 64}
        return url, body
    url = (append_path(root, ["openai"]) + f"/deployments/{quote(deployment, safe='')}/chat/completions"
           + f"?api-version={quote(api_version, safe='')}")
    return url, {"messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("AZURE_OPENAI_API_KEY",))
    if not key:
        return None
    raw_endpoint = ctx.setting("endpoint", ("AZURE_OPENAI_ENDPOINT",))
    deployment = ctx.setting("deployment", ("AZURE_OPENAI_DEPLOYMENT_NAME",))
    if not raw_endpoint or not deployment:
        return error("Set the Azure OpenAI endpoint and deployment in providers.json")
    root = endpoint_root(str(raw_endpoint))
    if root is None:
        return error("The Azure OpenAI endpoint must be a plain HTTPS URL")
    api_version = str(ctx.setting("apiVersion", ("AZURE_OPENAI_API_VERSION",), DEFAULT_API_VERSION))

    url, body = probe(root, str(deployment), api_version)
    response = ctx.post(url, json_body=body, headers={"api-key": key}, timeout=20)
    if response.status == 404 and not response.error:
        return error("Azure OpenAI deployment not found; check the endpoint and deployment name")
    if not response.ok:
        return failure(response, "Azure OpenAI validation request")
    if not isinstance(response.data, dict):
        return error("Azure OpenAI answered the validation request without JSON")
    model = dig(response.data, "model")
    detail = "Deployment reachable"
    if isinstance(model, str) and model.strip():
        detail += f" · {model.strip()[:40]}"
    return ok(detail=detail)
