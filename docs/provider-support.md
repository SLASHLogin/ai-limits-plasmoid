# Provider support matrix

The helper now performs best-effort automatic collection using the same local
sign-ins as the provider CLIs. It never prints or sends credentials to QML.
A provider may expose more than one window; Claude and Codex report a rolling
five-hour window plus a seven-day window where available.

| Provider | Automatic source | Values shown | Caveat |
| --- | --- | --- | --- |
| ChatGPT | `~/.codex/auth.json` / `$CODEX_HOME`, then CLIProxyAPI's `codex-*.json` OAuth copies, then `GET https://chatgpt.com/backend-api/wham/usage` | 5h, 7d, and Codex Spark windows when returned | This is a Codex client endpoint, not a stable public third-party API. |
| Claude Code | `~/.claude/.credentials.json` (or `$CLAUDE_CONFIG_DIR`), then `GET https://api.anthropic.com/api/oauth/usage` | 5h and 7d percentage remaining, plus per-model weekly windows and reset times | This is the endpoint behind Claude Code's own `/usage`, not a documented public API. Falls back to the status-line cache, labelled stale. |
| GitHub Copilot | `gh api copilot_internal/user`, using GitHub CLI's credential store | Premium-interaction remaining / entitlement and monthly reset | `copilot_internal/user` is used by current clients but is not documented as a public REST endpoint. |
| Mistral Vibe | Opt-in Cookie header in `providers.json`, then `GET https://admin.mistral.ai/subscription`, with the console's `billing.vibeUsage` route as fallback | Both monthly allowances a plan includes — API and Vibe Code — remaining / budget in EUR | The allowances answer a browser session only; the pasted cookie expires. |

## Provider modules

Every other provider is a module in `package/contents/tools/providers/`. A
module whose credential or app is not found gets no row at all, so only the
providers you set up appear. Settings go in
`~/.config/limit-widget/providers.json` (keep it `0600`) under the provider's
id, or in the listed environment variable.

`limit-widget-helper --list-providers` prints every supported provider with
its setup (`--list-providers --json` prints machine-readable metadata). A
provider can be switched off with `"enabled": false`.

<!-- BEGIN provider-modules -->
| Provider | Sign-in | Values shown | Setup | Source |
| --- | --- | --- | --- | --- |
| [Antigravity](https://antigravity.google) | Local files | One percent window per model vendor (Gemini, Claude) at its tightest model, with reset times; plan tier | Running Antigravity desktop app (~/.gemini/antigravity/daemon/*.json) | POST https://127.0.0.1:<port>/exa.language_server_pb.LanguageServerService/GetUserStatus |
<!-- END provider-modules -->

Official usage pages remain available from each popup row:

- [ChatGPT usage](https://chatgpt.com/settings/usage)
- [Claude usage](https://claude.ai/settings/usage)
- [Copilot usage limits](https://docs.github.com/en/copilot/concepts/usage-limits)
- [Mistral subscriptions and billing](https://admin.mistral.ai/subscriptions)
- [Antigravity](https://antigravity.google)

## Claude Code

The helper reads the same endpoint Claude Code's own `/usage` command reads,
reusing the OAuth login already stored by the CLI. Nothing has to be running:
the values are current every time the widget refreshes.

Each window is returned as `utilization`, the percentage of the limit
**consumed** from 0 to 100, plus an ISO `resets_at`. The widget converts this
to remaining percentage (`100 - utilization`) so it has the same direction as
Codex and Copilot. Both the panel and the popup show remaining, and the popup
labels it `left`; no view shows the native used percentage, because two
directions in one widget invite reading `99%` as nearly exhausted.

Alongside `five_hour` and `seven_day`, plans with per-model caps also return
`seven_day_opus` and `seven_day_sonnet`. All of them appear in the popup. The
panel shows the session window and the *tightest* weekly one, so a per-model
cap can never hide behind the combined weekly total.

If the stored access token has expired the helper refreshes it against
`https://platform.claude.com/v1/oauth/token`. Anthropic rotates the refresh
token on every exchange, so the read-modify-write is serialized with a lock
file next to the credentials and the rotated pair is written back atomically
with mode `0600`. Losing a rotation would sign the user out of Claude Code, so
the refresh re-reads the file under the lock and yields to a token Claude Code
refreshed first.

### Status-line fallback

`limit-widget-setup claude` remains supported and is only needed when the
helper cannot read a login — for example when the CLI keeps credentials
somewhere other than `~/.claude/.credentials.json`:

```sh
limit-widget-setup claude
```

This makes a mode-`0600` backup before wrapping the current command. To wrap
an existing status-line command manually in `~/.claude/settings.json`:

```json
{
  "statusLine": {
    "type": "command",
    "command": "limit-widget-claude-statusline --delegate bash /home/me/.claude/statusline-command.sh"
  }
}
```

The bridge writes `~/.config/limit-widget/claude-limits.json` atomically with
permissions `0600` and passes the original JSON unchanged to the delegate.
Values recovered from this cache are reported as `stale` and labelled with
their age. They are never rewritten to zero when a window's reset time passes:
an elapsed reset is not evidence that nothing was consumed since.

## Mistral Vibe

Mistral exposes the allowances a plan includes — the API allowance and the
Vibe Code allowance — only to a browser session on the Admin console; there
is no API-key billing route. The widget therefore reads both from the
`admin.mistral.ai` subscription page, and only when the user opts in by
pasting the `Cookie` header from <https://admin.mistral.ai/subscription> into
`~/.config/limit-widget/providers.json`:

```json
{ "providers": { "mistral": { "cookie": "ory_session_…=…; csrftoken=…" } } }
```

This is the same manual mode CodexBar uses on Linux, where browser cookie
import is unavailable. Keep the file `0600` — it holds a session credential.
A leading `Cookie:` prefix is stripped. The header must contain an
`ory_session_*` cookie; without one the row notes that no session is
configured and makes no request.

With a session, the helper requests the subscription page and extracts the
`budget.api_budget` / `budget.vibe_budget` pair (`usage_percentage`,
`initial_budget`, `currency`, `reset_at`) from the page's embedded React
Flight payload. The amounts are derived the way CodexBar derives them:
`used = initial_budget × usage_percentage / 100`, floored at zero for
remaining. Each allowance becomes a counted EUR window labelled `API` and
`Vibe Code`, and the panel shows both, as it shows Codex's and
Claude's session and weekly values.

When the page carries no Vibe budget, the helper falls back to the console's
`billing.vibeUsage` tRPC route, forwarding only the `csrftoken` and
`ory_session_*` cookies plus the `X-CSRFToken` header — every other
`admin.mistral.ai` cookie stays origin-bound. That route answers a
percentage only, so the Vibe window then renders as a percentage rather than
an amount. A plan without an allowance is a legitimate absence and produces
no window.

The session expires; the row then notes it and asks for a fresh cookie
rather than showing a stale number.

Session cookies expire. A rejected session is reported as "Vibe session
expired; paste a fresh cookie" in the row's detail, and the API-key monthly
window keeps showing unaffected. The page parsing requires exactly one
distinct budget record; a partial or contradictory page reads as no data
rather than a wrong number.

## Antigravity

The Antigravity desktop app starts a language server bound to `127.0.0.1` and
records it in `~/.gemini/antigravity/daemon/<name>.json` as
`{"pid", "httpsPort", "httpPort", "csrfToken"}`. The helper reads the files
whose `pid` is still alive, newest first, and posts to the server's
`GetUserStatus` RPC (Connect protocol, JSON) with the token in
`X-Codeium-Csrf-Token`. The HTTPS port presents a self-signed loopback
certificate, so it is not verified; the plain HTTP port is the fallback. Any
configured proxy is bypassed. No Google sign-in is read: the app answers for
the account it is signed into.

The answer lists every model and thinking level the picker offers, each with
`quotaInfo.remainingFraction` (0–1) and `quotaInfo.resetTime`. The response is
proto3 JSON, which omits a field at its zero value, so a quota with a reset
time but no fraction is exhausted; a quota without either stays unknown.
Models draw on a pool per vendor, so they are folded into one percent window
per model-id prefix — `Gemini`, `Claude` — at the family's lowest remaining
fraction and, among those, its earliest reset. The row's detail is the plan
tier's name, such as `Google AI Pro`.

The pools are independent: Gemini running out leaves Claude usable. The panel
therefore shows both values while either pool has quota left, and only the
time until the closest reset once every pool is exhausted.

If Antigravity is not installed (`~/.gemini/antigravity/daemon/` is absent),
the module returns no row at all. Once installed, closing the app leaves the
row signed out so "Hide providers with no usage yet" hides it from the panel.

## Normalized source contract

A custom source in `providers.json` may print one JSON object:

```json
{
  "windows": [
    {
      "id": "five_hour",
      "label": "5h",
      "remaining": 72,
      "limit": 100,
      "resetAt": "2026-08-01T00:00:00Z"
    },
    {
      "id": "seven_day",
      "label": "7d",
      "remaining": 91,
      "limit": 100
    }
  ],
  "detail": "Subscription windows"
}
```

For a single window, `remaining` and `limit` at the top level are also
accepted. If valid `used` and `limit` are supplied instead, the helper computes
`limit - used`. Any malformed, missing, negative, or non-positive quota remains
unknown and is rendered as `—`.

Each window also carries a `unit`: `percent` renders as `72%`, `count` as
`72 / 300`. A window given as `usedPercentage`, or one whose `limit` is 100, is
treated as a percentage; anything else counts. Set `"unit": "count"` explicitly
for a counted quota that happens to have a limit of exactly 100.
