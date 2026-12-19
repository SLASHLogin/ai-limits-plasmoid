# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""The toolkit every provider module is written against.

A provider module is one file in this directory exporting:

    SPEC = {
        "id": "openrouter",            # CodexBar's provider id, so the
                                       # optional CodexBar rows dedupe
        "name": "OpenRouter",          # short, as the popup shows it
        "shortName": "O",
        "symbol": "openrouter-symbolic.svg",   # in contents/icons/
        "url": "https://openrouter.ai/settings/credits",
        "defaultDetail": "Add an OpenRouter API key to read usage",
        "auth": "api",                 # api | oauth | cli | local | web
        "setup": "apiKey in providers.json, or OPENROUTER_API_KEY",
        "source": "GET /api/v1/key and /api/v1/credits",
    }

    def fetch(ctx: Context) -> dict | None: ...

fetch() returns None when the provider is simply not set up on this machine
(no key, no login, no CLI): the row is then left out entirely, so a hundred
supported providers do not become a hundred "not configured" rows. Anything
else is a record built with ok() / unauthenticated() / error() and friends.

Everything a module touches outside itself goes through the Context: the
network, environment variables, files, subprocesses, and cookies. Tests swap
those for fakes, so a module never needs patching to be tested and a test can
never reach a real vendor.

Standard library only. Credentials never leave the collector: a record holds
numbers and short labels, never a key, token, or cookie.
"""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import math
import os
import shutil
import ssl
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence
import ipaddress
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

TIMEOUT_SECONDS = 8
LOOPBACK_TIMEOUT_SECONDS = 2
COMMAND_TIMEOUT_SECONDS = 20
USER_AGENT = "limit-widget/0.3"
# For web consoles that serve a login page or a token-less shell to anything
# that does not look like a browser.
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"

# --- values ------------------------------------------------------------------


def num(value: Any, *, allow_negative: bool = False) -> int | float | None:
    """A finite number, accepting numeric strings ("12.5"); else None.

    Negative values are refused unless asked for: a negative remaining or used
    figure is a parse error for a quota, but a legitimate prepaid balance.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return None
        try:
            value = float(text) if any(c in text for c in ".eE") else int(text)
        except ValueError:
            return None
    if not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value < 0 and not allow_negative:
        return None
    return value


def dig(value: Any, *path: Any) -> Any:
    """Walk dicts by key and lists by index; None as soon as a step is missing."""
    for step in path:
        if isinstance(step, int) and isinstance(value, list):
            if -len(value) <= step < len(value):
                value = value[step]
                continue
            return None
        if isinstance(value, dict) and step in value:
            value = value[step]
            continue
        return None
    return value


def first_match(value: Any, test: Callable[[dict], Any], arrays: bool = True) -> Any:
    """Depth-first through nested dicts (and lists, with `arrays`): the first
    non-None result of `test`, each dict tested before its descendants."""
    if isinstance(value, dict):
        found = test(value)
        if found is not None:
            return found
        children: Iterable[Any] = value.values()
    elif arrays and isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = first_match(child, test, arrays)
        if found is not None:
            return found
    return None


def find_object(value: Any, predicate: Callable[[dict], Any]) -> dict | None:
    """The first nested dict satisfying `predicate`, depth-first."""
    return first_match(value, lambda candidate: candidate if predicate(candidate) else None)


# A number past this is an epoch in milliseconds: in seconds it would be
# later than the year 33658.
MS_EPOCH_THRESHOLD = 1e12


def epoch_seconds(value: Any) -> float | None:
    """Epoch seconds from a number in seconds or milliseconds; None for zero,
    negatives, and anything that is not a finite number."""
    number = num(value)
    if number is None or number <= 0:
        return None
    return number / 1000.0 if number > MS_EPOCH_THRESHOLD else float(number)


def iso(value: Any) -> str | None:
    """An ISO-8601 UTC timestamp from a datetime, an ISO string, or epoch seconds/ms."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return iso(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    number = num(value)
    if number is None:
        return None
    if number > MS_EPOCH_THRESHOLD:
        number = number / 1000.0
    try:
        return datetime.fromtimestamp(float(number), timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "CNY": "¥"}


def money(amount: float, currency: str = "USD") -> str:
    """An amount as the popup shows money: $1,234.50, -$5.00 for an
    overdraft, 12.00 CHF for a currency without a symbol here."""
    code = currency.upper()
    symbol = CURRENCY_SYMBOLS.get(code)
    if symbol:
        sign = "-" if amount < 0 else ""
        return f"{sign}{symbol}{abs(amount):,.2f}"
    return f"{amount:,.2f} {code}"


def title_case(text: str) -> str:
    """"pay_as_you_go" → "Pay As You Go", for plan and method names."""
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.replace("_", " ").split())


def month_start(now: datetime) -> datetime:
    """Midnight UTC on the first day of now's calendar month."""
    now = now.astimezone(timezone.utc)
    return datetime(now.year, now.month, 1, tzinfo=timezone.utc)


def next_month_start(now: datetime) -> datetime:
    """Midnight UTC on the first day of the following calendar month."""
    start = month_start(now)
    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)
    return start.replace(month=start.month + 1)


def clamp_percent(value: Any) -> float | None:
    number = num(value, allow_negative=True)
    if number is None:
        return None
    return float(min(100.0, max(0.0, number)))


# --- records -------------------------------------------------------------------

PERIOD_LABELS = ((300, "5h"), (1440, "1d"), (10080, "7d"), (43200, "30d"))


def period_label(minutes: Any, fallback: str = "Window") -> str:
    """The label this widget uses for a window of a given length: 5h, 7d."""
    value = num(minutes)
    if value is None or value <= 0:
        return fallback
    for known, label in PERIOD_LABELS:
        if abs(value - known) < 1:
            return label
    if value < 60:
        return f"{int(round(value))}m"
    if value < 1440:
        return f"{int(round(value / 60))}h"
    return f"{int(round(value / 1440))}d"


def window(
    id: str,
    label: str,
    *,
    used_percent: Any = None,
    remaining_percent: Any = None,
    used: Any = None,
    remaining: Any = None,
    limit: Any = None,
    reset_at: Any = None,
    unit: str | None = None,
    currency: str | None = None,
    minutes: Any = None,
    period: str | None = None,
) -> dict[str, Any] | None:
    """One usage window, or None when the numbers do not define one.

    Give a percentage (used_percent or remaining_percent, 0-100), or two of
    used / remaining / limit. Nothing is guessed: a window without a positive
    limit is not a window, so the applet shows "—" instead of a fake value.
    `minutes` states the window's length when its label does not ("Day"),
    for the even-pace marker and the burndown.
    """
    reset = iso(reset_at)
    span = num(minutes)
    extra: dict[str, Any] = {"windowMinutes": span} if span else {}
    if period in {"month"}:
        extra["period"] = period
    if used_percent is not None or remaining_percent is not None:
        if used_percent is not None:
            used_value = clamp_percent(used_percent)
        else:
            remaining_value = clamp_percent(remaining_percent)
            used_value = None if remaining_value is None else 100.0 - remaining_value
        if used_value is None:
            return None
        return {
            "id": id,
            "label": label,
            "unit": "percent",
            "used_percentage": used_value,
            "resetAt": reset,
            **extra,
        }

    limit_value = num(limit)
    used_value = num(used)
    remaining_value = num(remaining)
    if limit_value is None or limit_value <= 0:
        return None
    if remaining_value is None and used_value is not None:
        remaining_value = max(0, limit_value - used_value)
    if remaining_value is None:
        return None
    if used_value is None:
        used_value = max(0, limit_value - remaining_value)
    record: dict[str, Any] = {
        "id": id,
        "label": label,
        "unit": unit if unit in {"percent", "count"} else "count",
        "remaining": remaining_value,
        "limit": limit_value,
        "used": used_value,
        "resetAt": reset,
        **extra,
    }
    if currency:
        record["currency"] = currency.upper()
    return record


def balance(id: str, label: str, amount: Any, currency: str | None = None, *, unit: str | None = None) -> dict[str, Any] | None:
    """A prepaid balance or credit count with no allowance to divide it by.

    `currency` is an ISO code (USD, EUR, CNY); `unit` names a non-currency
    credit ("credits", "points"). Negative balances are kept: X API and some
    gateways report overdrafts.
    """
    value = num(amount, allow_negative=True)
    if value is None:
        return None
    record: dict[str, Any] = {"id": id, "label": label, "amount": value}
    if currency:
        record["currency"] = currency.upper()
    if unit:
        record["unit"] = unit
    return record


def ok(
    windows: Iterable[dict[str, Any] | None] = (),
    *,
    balances: Iterable[dict[str, Any] | None] = (),
    detail: str | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    """A successful read. Empty windows and balances are dropped; a read with
    neither, but with a detail such as "$12.30 this month", is still ok."""
    record: dict[str, Any] = {
        "state": "ok",
        "windows": [item for item in windows if item],
        "balances": [item for item in balances if item],
    }
    if detail:
        record["detail"] = detail
    if source_url:
        record["sourceUrl"] = source_url
    # A read with nothing measurable is only a success when it says
    # something — a spend figure, a plan state — in its detail.
    if not record["windows"] and not record["balances"] and not detail:
        record["state"] = "unknown"
        record["detail"] = "No usage data in the response"
    return record


def unauthenticated(detail: str) -> dict[str, Any]:
    return {"state": "unauthenticated", "detail": detail}


def forbidden(detail: str) -> dict[str, Any]:
    return {"state": "forbidden", "detail": detail}


def rate_limited(detail: str = "Rate limited; try again later") -> dict[str, Any]:
    return {"state": "rateLimited", "detail": detail}


def unknown(detail: str) -> dict[str, Any]:
    """A read that worked but measured nothing to show, said in `detail`."""
    return {"state": "unknown", "detail": detail}


def error(detail: str) -> dict[str, Any]:
    return {"state": "error", "detail": detail}


def failure(response: "Response", what: str = "Usage request") -> dict[str, Any]:
    """The record for a response that did not succeed, by HTTP status."""
    if response.error:
        return error(f"{what} failed: {response.error}")
    if response.status in (401, 419):
        return unauthenticated("Credential rejected; update it in providers.json")
    if response.status == 403:
        return forbidden("Credential lacks permission to read usage")
    if response.status == 429:
        return rate_limited()
    return error(f"{what} failed (HTTP {response.status})")


# --- transport ---------------------------------------------------------------


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    url: str = ""

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status < 300

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    @property
    def data(self) -> Any:
        """The body as JSON, or None when it is not JSON."""
        try:
            return json.loads(self.body) if self.body else None
        except (ValueError, TypeError):
            return None

    def header(self, name: str) -> str | None:
        lowered = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lowered:
                return value
        return None


Transport = Callable[[str, str, Mapping[str, str], "bytes | None", float], Response]


# Headers a redirect may carry to another origin. Everything else — Authorization,
# Cookie, api-key, x-api-key, CSRF tokens, vendor key headers — stays with the
# origin it was meant for.
CROSS_ORIGIN_HEADERS = frozenset({"user-agent", "accept", "accept-language", "accept-encoding"})


def plain_http_allowed(host: str | None) -> bool:
    """Plain HTTP is for self-hosted endpoints on this machine or the local
    network only: loopback, private and link-local addresses, and .local."""
    name = (host or "").strip("[]").rstrip(".").lower()
    if not name or name.startswith("."):
        return False
    if name == "localhost" or name.endswith(".localhost") or (name.endswith(".local") and len(name) > 6):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def is_loopback(host: str | None) -> bool:
    """localhost, *.localhost, or a loopback address."""
    name = (host or "").strip("[]").rstrip(".").lower()
    if not name or name.startswith("."):
        return False
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def endpoint_url(
    raw: Any,
    *,
    http: str | None = None,
    bare_host: bool = False,
    path: bool = True,
    query: bool = False,
) -> str | None:
    """`raw` as a safe place to send a credential, else None.

    CodexBar's endpoint-override policy (ProviderEndpointOverrideValidator.swift,
    https://github.com/steipete/CodexBar, MIT), and the one place it lives:
    HTTPS anywhere, plain HTTP only where `http` allows it — None (nowhere),
    "loopback", or "private" (see plain_http_allowed). Never user info,
    whitespace, a percent-encoded host, or a malformed port. `bare_host`
    reads "api.example.com" as HTTPS; `path=False` accepts an origin only;
    `query=True` lets a query or fragment through for the caller to keep.

    The result has a lowercase scheme and no trailing slash, so callers can
    append paths and compare prefixes without normalizing it again.
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if "://" not in text:
        if not bare_host:
            return None
        text = "https://" + text
    try:
        parts = urlsplit(text)
        # Reading the port validates it: "http:gw.local" as a bare host
        # becomes host "http" with port "gw.local", which only fails here.
        parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in ("https", "http") or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if any(character.isspace() or ord(character) < 0x20 or ord(character) == 0x7F for character in text) or "%" in parts.netloc or "\\" in parts.netloc:
        return None
    if not query and (parts.query or parts.fragment or text.endswith(("?", "#"))):
        return None
    if not path and parts.path.strip("/"):
        return None
    if scheme == "http":
        allowed = is_loopback if http == "loopback" else plain_http_allowed if http == "private" else None
        if allowed is None or not allowed(host):
            return None
    cleaned = scheme + text[len(parts.scheme):]
    if query:
        return cleaned
    return cleaned.rstrip("/")


def endpoint_setting(
    ctx: "Context", key: str, env: Sequence[str], default: str | None, **policy: Any
) -> str | None:
    """The endpoint configured as `key` (providers.json) or in `env`,
    checked with endpoint_url(**policy); `default` when nothing is set.

    None means an override is set but refused. Callers must then report an
    error rather than fall back to the default, which would quietly send the
    credential somewhere the user did not choose.
    """
    raw = ctx.setting(key, env)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    return endpoint_url(raw, **policy)


def split_query(url: str) -> tuple[str, str]:
    """The URL up to its query or fragment, without trailing slashes, and the rest."""
    cut = min((index for index in (url.find("?"), url.find("#")) if index >= 0), default=len(url))
    return url[:cut].rstrip("/"), url[cut:]


def strip_v1(base: str) -> str:
    """A service root from a base URL that may end in the OpenAI-style /v1."""
    return base[: -len("/v1")] if base.endswith("/v1") else base


def origin(url: str) -> tuple[str, str, int | None]:
    """(scheme, host, port), with the scheme's default port filled in.
    Raises ValueError for a URL that cannot be parsed, port included."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port if parts.port is not None else {"https": 443, "http": 80}.get(scheme)
    return scheme, (parts.hostname or "").lower(), port


class GuardedRedirectHandler(HTTPRedirectHandler):
    """Follow redirects without handing credentials to anyone else.

    urllib's own handler copies every header onto the redirected request,
    so an expired session bounced to a sign-in host, or a gateway answering
    with an http:// Location, would receive the user's key or cookie. Here a
    redirect may not leave HTTPS or reach a public host over plain HTTP, and
    one that changes origin keeps only harmless headers.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802 - urllib's name
        try:
            target, source = origin(newurl), origin(req.full_url)
        except ValueError:
            # A captive portal or broken proxy can answer with any Location.
            raise HTTPError(newurl, code, "refusing a malformed redirect", headers, fp) from None
        if target[0] not in ("https", "http"):
            raise HTTPError(newurl, code, "refusing a redirect to a non-HTTP URL", headers, fp)
        if target[0] == "http" and (source[0] == "https" or not plain_http_allowed(target[1])):
            raise HTTPError(newurl, code, "refusing a redirect to plain HTTP", headers, fp)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and target != source:
            redirected.headers = {key: value for key, value in redirected.headers.items()
                                  if key.lower() in CROSS_ORIGIN_HEADERS}
            redirected.unredirected_hdrs = {}
        return redirected


OPENER = build_opener(GuardedRedirectHandler)


def urllib_transport(method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float) -> Response:
    try:
        scheme, host, _port = origin(url)
    except ValueError:
        return Response(0, error="Refusing a malformed URL", url=url)
    if scheme not in ("https", "http"):
        return Response(0, error="Refusing a non-HTTP URL", url=url)
    if scheme == "http" and not plain_http_allowed(host):
        return Response(0, error="Refusing plain HTTP to a public host", url=url)
    try:
        request = Request(url, headers=dict(headers), method=method, data=body)
        with OPENER.open(request, timeout=timeout) as response:
            # The URL the response came from, after any redirect: modules
            # tell a sign-in page from the dashboard by it.
            return Response(response.status, response.read(), dict(response.headers.items()), url=response.geturl())
    except HTTPError as failure_response:
        # An error response holds the connection open until it is closed.
        try:
            payload = failure_response.read() if failure_response.fp else b""
        except (OSError, HTTPException):
            payload = b""
        finally:
            failure_response.close()
        headers_out = dict(failure_response.headers.items()) if failure_response.headers else {}
        return Response(failure_response.code, payload, headers_out, url=failure_response.geturl() or url)
    except (OSError, URLError, TimeoutError, ValueError, HTTPException):
        # ValueError: a URL urllib cannot parse; HTTPException: one http.client
        # refuses to send, such as a path with spaces or control characters.
        return Response(0, error="network request failed", url=url)


class NoRedirect(HTTPRedirectHandler):
    """Refuse every redirect, so a loopback request cannot be sent elsewhere."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _loopback_opener() -> Any:
    """An opener for local desktop daemons on loopback only: bypasses any
    configured proxy, refuses redirects, and accepts a self-signed loopback
    certificate."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))


def loopback_transport(method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float) -> Response:
    """Send a request strictly to a loopback host, bypassing proxies and
    refusing redirects.

    Intended for local desktop app servers (such as Antigravity's language
    server) that bind 127.0.0.1 with a self-signed certificate. Non-loopback
    URLs are refused before any connection is made.
    """
    try:
        scheme, host, _port = origin(url)
    except ValueError:
        return Response(0, error="Refusing a malformed URL", url=url)
    if scheme not in ("https", "http"):
        return Response(0, error="Refusing a non-HTTP URL", url=url)
    if not is_loopback(host):
        return Response(0, error="Refusing a non-loopback URL", url=url)
    try:
        request = Request(url, headers=dict(headers), method=method, data=body)
        with _loopback_opener().open(request, timeout=timeout) as response:
            return Response(response.status, response.read(), dict(response.headers.items()), url=response.geturl())
    except HTTPError as failure_response:
        try:
            payload = failure_response.read() if failure_response.fp else b""
        except (OSError, HTTPException):
            payload = b""
        finally:
            failure_response.close()
        headers_out = dict(failure_response.headers.items()) if failure_response.headers else {}
        return Response(failure_response.code, payload, headers_out, url=failure_response.geturl() or url)
    except (OSError, URLError, TimeoutError, ValueError, HTTPException):
        return Response(0, error="network request failed", url=url)


def default_process_alive(pid: int) -> bool:
    """Whether `pid` is a live process of this user.

    A pid this user may not signal (PermissionError) belongs to someone else:
    the daemon record outlived its server and the pid was reused.
    """
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (OSError, OverflowError):
        return False
    return True


def default_process_cmdline(pid: int) -> bytes | None:
    """Raw /proc/<pid>/cmdline bytes, or None when procfs cannot be read."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return b""
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes()
    except FileNotFoundError:
        # On Linux with procfs mounted, a missing entry means the process
        # exited between os.kill and open.
        return b"" if Path("/proc").is_dir() else None
    except OSError:
        return None


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float, "str | None", "Mapping[str, str] | None"], "CommandResult | None"]


def subprocess_runner(argv: Sequence[str], timeout: float, stdin: str | None, env: Mapping[str, str] | None) -> CommandResult | None:
    try:
        completed = subprocess.run(
            list(argv),
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=dict(env) if env is not None else None,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


# --- the context -------------------------------------------------------------


def strip_cookie_prefix(value: str) -> str:
    text = value.strip()
    if text.lower().startswith("cookie:"):
        text = text[len("cookie:"):].strip()
    return text


def cookie_pairs(header: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for part in header.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            pairs[name.strip()] = value.strip()
    return pairs


def find_cookie(header: str, names: Sequence[str]) -> tuple[str, str] | None:
    """(name, value) for the first of `names` in a Cookie header, matched
    case-insensitively, reassembling a chunked cookie (name.0, name.1, …)."""
    pairs: dict[str, tuple[str, str]] = {}
    for name, value in cookie_pairs(strip_cookie_prefix(header)).items():
        if value:
            pairs[name.lower()] = (name, value)
    for expected in names:
        direct = pairs.get(expected.lower())
        if direct:
            return direct
        chunks: dict[int, tuple[str, str]] = {}
        prefix = expected.lower() + "."
        for lowered, pair in pairs.items():
            suffix = lowered[len(prefix):] if lowered.startswith(prefix) else ""
            if suffix.isdigit():
                chunks[int(suffix)] = pair
        if chunks and sorted(chunks) == list(range(len(chunks))):
            first = chunks[0][0]
            return first[: first.rfind(".")], "".join(chunks[index][1] for index in range(len(chunks)))
    return None


def has_session(header: str, required: Sequence[str]) -> bool:
    """Whether a Cookie header carries any of the `required` cookies, chunked
    ones included (see find_cookie); with nothing required, any header does."""
    return not required or find_cookie(header, required) is not None


def cookie_value(header: str, name: str) -> str | None:
    """One cookie's value from a Cookie header; see find_cookie."""
    found = find_cookie(header, (name,))
    return found[1] if found else None


class Context:
    """What a provider module may touch. One instance per provider per run."""

    def __init__(
        self,
        provider_id: str,
        config: Mapping[str, Any] | None = None,
        *,
        settings: Mapping[str, Any] | None = None,
        transport: Transport | None = None,
        loopback_transport_fn: Transport | None = None,
        runner: Runner | None = None,
        env: Mapping[str, str] | None = None,
        home: Path | None = None,
        which: Callable[[str], str | None] | None = None,
        process_alive: Callable[[int], bool] | None = None,
        process_cmdline: Callable[[int], bytes | None] | None = None,
        cookie_reader: Callable[[Sequence[str], Sequence[str]], str | None] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.provider_id = provider_id
        # This provider's entry in providers.json.
        self.config: dict[str, Any] = dict(config or {})
        # The file's global settings, e.g. {"browserCookies": {...}}.
        self.settings: dict[str, Any] = dict(settings or {})
        self._transport = transport or urllib_transport
        self._loopback_transport = loopback_transport_fn or loopback_transport
        self._runner = runner or subprocess_runner
        self.env: Mapping[str, str] = env if env is not None else os.environ
        self.home = home or Path.home()
        self._which = which or shutil.which
        self._process_alive = process_alive or default_process_alive
        self._process_cmdline = process_cmdline or default_process_cmdline
        self._cookie_reader = cookie_reader
        self._now = now or (lambda: datetime.now(timezone.utc))

    # -- paths --------------------------------------------------------------

    def _xdg(self, variable: str, default: str) -> Path:
        value = self.env.get(variable, "")
        return Path(value) if value and Path(value).is_absolute() else self.home / default

    @property
    def config_home(self) -> Path:
        return self._xdg("XDG_CONFIG_HOME", ".config")

    @property
    def data_home(self) -> Path:
        return self._xdg("XDG_DATA_HOME", ".local/share")

    @property
    def state_home(self) -> Path:
        return self._xdg("XDG_STATE_HOME", ".local/state")

    @property
    def cache_home(self) -> Path:
        return self._xdg("XDG_CACHE_HOME", ".cache")

    def path(self, value: str | Path) -> Path:
        """Expand "~/" against this context's home."""
        text = str(value)
        if text == "~" or text.startswith("~/"):
            return self.home / text[2:]
        return Path(text)

    def read_text(self, value: str | Path) -> str | None:
        try:
            return self.path(value).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def read_json(self, value: str | Path) -> Any:
        text = self.read_text(value)
        if text is None:
            return None
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            return None

    def now(self) -> datetime:
        return self._now()

    def write_private(self, value: str | Path, text: str) -> bool:
        """Replace a small cache file atomically, readable by the user only.

        The temporary file has a unique name, so overlapping collector runs
        do not trip over each other. False when it could not be written.
        """
        target = self.path(value)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
        except OSError:
            return False
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text)
            os.replace(temporary, target)
            return True
        except OSError:
            Path(temporary).unlink(missing_ok=True)
            return False
        except BaseException:
            # Interrupted mid-write: leave no temporary file behind.
            Path(temporary).unlink(missing_ok=True)
            raise

    def write_in_place(self, value: str | Path, text: str) -> bool:
        """Rewrite an existing file without replacing its inode.

        Preserves hardlinks (such as a Codex auth file shared with a proxy)
        and keeps the existing file's mode. False when it could not be written.
        """
        target = self.path(value)
        data = text.encode("utf-8")
        try:
            descriptor = os.open(target, os.O_WRONLY)
        except OSError:
            return False
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.truncate(len(data))
            return True
        except OSError:
            return False

    @contextmanager
    def file_lock(self, value: str | Path) -> Iterator[None]:
        """Hold an exclusive advisory lock on `value` for the block's duration."""
        lock_path = self.path(value)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield

    # -- configuration and secrets -----------------------------------------

    def setting(self, key: str, env: Sequence[str] = (), default: Any = None) -> Any:
        """A provider setting: providers.json first, then the environment."""
        value = self.config.get(key)
        if isinstance(value, str):
            value = value.strip()
        if value not in (None, ""):
            return value
        for name in env:
            candidate = self.env.get(name, "").strip()
            if candidate:
                return candidate
        return default

    def secret(self, key: str = "apiKey", env: Sequence[str] = (), files: Sequence[str | Path] = ()) -> str | None:
        """A credential: providers.json, then environment variables, then the
        first non-empty line of a key file. Never logged, never returned."""
        value = self.setting(key, env)
        if isinstance(value, str) and value:
            return value
        for candidate in files:
            text = self.read_text(candidate)
            if text:
                line = text.strip().splitlines()[0].strip() if text.strip() else ""
                if line:
                    return line
        return None

    def cookie(self, domains: Sequence[str], required: Sequence[str] = (), *, env: Sequence[str] = ()) -> str | None:
        """A Cookie header for the given domains.

        A pasted header ("cookie" in providers.json, or an env var) always
        wins. Otherwise, and only when the user has opted in with
        {"browserCookies": {"enabled": true}}, the cookies are read from the
        local browser profiles. `required` lists cookie names, any one of which
        must be present for the header to count as a session.
        """
        source = self.cookie_source()
        if source == "off":
            return None
        pasted = self.setting("cookie", env)
        if isinstance(pasted, str) and pasted:
            header = strip_cookie_prefix(pasted)
            if header and "\r" not in header and "\n" not in header and has_session(header, required):
                return header
            return None
        if source == "manual":
            return None
        if not self.browser_cookies_enabled() or self._cookie_reader is None:
            return None
        header = self._cookie_reader(list(domains), list(required))
        if header and "\r" not in header and "\n" not in header and has_session(header, required):
            return header
        return None

    def cookie_source(self) -> str:
        """auto | manual | off, as the provider's cookieSource setting says."""
        return str(self.config.get("cookieSource", "auto")).strip().lower() or "auto"

    def browser_cookies_enabled(self) -> bool:
        preference = self.settings.get("browserCookies")
        return isinstance(preference, dict) and preference.get("enabled") is True

    # -- network ------------------------------------------------------------

    def _send(
        self,
        transport: Transport,
        url: str,
        *,
        method: str = "GET",
        headers: Mapping[str, str] | None = None,
        json_body: Any = None,
        form: Mapping[str, Any] | None = None,
        data: bytes | None = None,
        params: Mapping[str, Any] | None = None,
        bearer: str | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> Response:
        merged: dict[str, str] = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if bearer:
            merged["Authorization"] = f"Bearer {bearer}"
        body = data
        if json_body is not None:
            body = json.dumps(json_body, separators=(",", ":")).encode("utf-8")
            merged["Content-Type"] = "application/json"
        elif form is not None:
            body = urlencode(form).encode("utf-8")
            merged["Content-Type"] = "application/x-www-form-urlencoded"
        merged.update(headers or {})
        if params:
            url = url + ("&" if "?" in url else "?") + urlencode(params)
        return transport(method.upper(), url, merged, body, timeout)

    def request(self, url: str, **kwargs: Any) -> Response:
        return self._send(self._transport, url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> Response:
        return self.request(url, method="GET", **kwargs)

    def post(self, url: str, **kwargs: Any) -> Response:
        return self.request(url, method="POST", **kwargs)

    def loopback_request(self, url: str, *, timeout: float = LOOPBACK_TIMEOUT_SECONDS, **kwargs: Any) -> Response:
        """Send a request through the loopback-only transport."""
        return self._send(self._loopback_transport, url, timeout=timeout, **kwargs)

    def loopback_post(self, url: str, **kwargs: Any) -> Response:
        return self.loopback_request(url, method="POST", **kwargs)

    # -- processes ------------------------------------------------------------

    def which(self, name: str) -> str | None:
        return self._which(name)

    def process_alive(self, pid: int) -> bool:
        return self._process_alive(pid)

    def process_cmdline(self, pid: int) -> bytes | None:
        return self._process_cmdline(pid)

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float = COMMAND_TIMEOUT_SECONDS,
        stdin: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult | None:
        """Run a program without a shell. None when it cannot be started."""
        if not argv:
            return None
        return self._runner(list(argv), timeout, stdin, env)
