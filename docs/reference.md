# Reference

Files, commands, configuration keys, and settings. For step-by-step setup,
see the [How-to guides](../README.md#how-to-guides); for what each provider
reads and the JSON a source returns, see
[`provider-support.md`](provider-support.md).

- [Files](#files)
- [Command line](#command-line)
- [Environment variables](#environment-variables)
- [providers.json](#providersjson)
- [Command sources](#command-sources)
- [limits.json snapshot](#limitsjson-snapshot)
- [Widget settings](#widget-settings)

## Files

`$XDG_CONFIG_HOME` defaults to `~/.config`, `$XDG_STATE_HOME` to
`~/.local/state`, and `$XDG_CACHE_HOME` to `~/.cache`.

| Path | Contents |
| --- | --- |
| `$XDG_CONFIG_HOME/limit-widget/providers.json` | Keys, cookies, commands, and options. Holds credentials: keep it `0600`. |
| `$XDG_CONFIG_HOME/limit-widget/limits.json` | Credential-free snapshot, used only for providers without a live sign-in. |
| `$XDG_CONFIG_HOME/limit-widget/claude-limits.json` | Claude windows cached by the status-line bridge, written `0600`. |
| `$XDG_STATE_HOME/limit-widget/history.json` | Remaining shares and times per window, kept for eight days. Nothing else. |
| `$XDG_CACHE_HOME/limit-widget/status.json` | Status-page answers, reused for four minutes. |

## Command line

| Command | Effect |
| --- | --- |
| `limit-widget-helper --json` | Print the snapshot the widget renders (see [Normalized source contract](provider-support.md#normalized-source-contract)). |
| `limit-widget-helper --text` | Print the same snapshot for a terminal. |
| `limit-widget-helper --list-providers` | List every supported provider with what it reads and how to set it up. Add `--json` for machine-readable output. |
| `limit-widget-setup claude` | Wrap Claude Code's status-line command with the bridge, after a `0600` backup of `~/.claude/settings.json`. |
| `limit-widget-setup claude --restore` | Restore the pre-setup Claude settings. |
| `limit-widget-claude-statusline --delegate <command…>` | The bridge: caches the windows from Claude Code's status-line JSON and passes the JSON unchanged to `<command…>`. |

Inside the widget package the helper is
`contents/tools/limit-widget-helper`, run with `python3`. A CMake install
also puts the helper and both `limit-widget-*` bridge commands on `PATH`.

## Environment variables

| Variable | Effect |
| --- | --- |
| `LIMIT_WIDGET_CODEXBAR` | Path to the CodexBar CLI, used when `providers.json` names none. |
| `LIMIT_WIDGET_PROVIDERS_DIR` | Directory to load provider modules from instead of the package's own. |
| `LIMIT_WIDGET_DISABLE_AUTO=1` | Skip automatic collection; only commands and the snapshot are read. Also skips status checks. |
| `LIMIT_WIDGET_NO_STATUS=1` | Skip status-page checks. |

Each provider module also reads its own variables (API keys, regions, base
URLs); they are listed in the Setup column of the
[provider support matrix](provider-support.md#provider-support-matrix).

## providers.json

```json
{
  "providers": {
    "openrouter": { "apiKey": "sk-or-…" },
    "mistral": { "cookie": "ory_session_…=…; csrftoken=…" },
    "codexbar": { "enabled": false }
  },
  "browserCookies": { "enabled": true, "browsers": ["firefox", "chrome"], "profile": "Default" },
  "status": { "enabled": false }
}
```

### Top-level keys

| Key | Value | Default |
| --- | --- | --- |
| `providers` | Object of provider entries, keyed by provider id. | `{}` |
| `browserCookies.enabled` | `true` to read sessions from local browser profiles. Anything else leaves it off. | off |
| `browserCookies.browsers` | Browsers to try, in order. | `firefox`, `chrome`, `chromium`, `brave`, `edge`, `vivaldi`, `opera` |
| `browserCookies.profile` | One profile directory, or a Firefox profile name from `profiles.ini`. | Firefox's default profile; Chromium's last used one |
| `status.enabled` | `false` turns off status-page checks. | on |

See [Browser cookies](provider-support.md#browser-cookies) for
how the browser profiles are read.

### Provider entry keys

| Key | Applies to | Value |
| --- | --- | --- |
| `command` | every provider | A command as a JSON array, run instead of automatic collection; see [Command sources](#command-sources). |
| `url` | every provider | An `https://` or `http://` page the row's Usage button opens instead of the default. |
| `enabled` | every provider, `codexbar` | `false` skips the provider entirely (you can also hide rows from widget settings without disabling collection). |
| `cookie` | browser-session modules | A pasted `Cookie` header. A leading `Cookie:` is stripped. Always wins over browser import. |
| `cookieSource` | browser-session modules | `auto` (default): pasted cookie, then browser import; `manual`: pasted cookie only; `off`: no cookie. |
| `apiKey`, `baseUrl`, `region`, … | provider modules | Per module; see the Setup column of the [provider support matrix](provider-support.md#provider-support-matrix). |
| `path` | `codexbar` | Absolute path to the CodexBar CLI. Default: `codexbar` on `PATH`. |

A provider module named in `providers.json` gets a row even when its
credential is missing, so a mistyped key reads as "not configured" rather than
as nothing at all.

A user-configured base URL must be HTTPS, without user info, a query, or a
fragment. Plain HTTP is accepted only for loopback hosts and, for self-hosted
gateways, private-network, link-local, and `.local` hosts.

## Command sources

```json
{
  "providers": {
    "codex": { "command": ["/home/me/bin/codex-limit"] },
    "claude": { "command": ["/home/me/bin/claude-limit"] },
    "copilot": { "command": ["/home/me/bin/copilot-limit"] },
    "mistral": { "command": ["/home/me/bin/mistral-limit"] }
  }
}
```

- A `command` replaces automatic collection for its provider entirely; it is
  not combined with `cookie` or any other credential key.
- Commands run without a shell, with an eight-second timeout. A non-zero exit,
  a timeout, or invalid JSON turns the row into an error.
- The command prints one JSON object to stdout, for example
  `{"remaining": 12, "limit": 100, "resetAt": "2026-08-01T00:00:00Z", "detail": "Primary window"}`.
  The full format is the
  [normalized source contract](provider-support.md#normalized-source-contract).
- Only the normalized result reaches the widget. Keep credentials in the
  command or a system secret store, not in Plasma configuration or
  world-readable JSON. `examples/` has copyable templates.

## limits.json snapshot

A credential-free fallback, in the same
[normalized format](provider-support.md#normalized-source-contract), keyed by
provider id. A live sign-in always wins; the snapshot is read only for
providers without one.

```json
{
  "providers": {
    "codex": {
      "remaining": 12,
      "limit": 100,
      "resetAt": "2026-08-01T00:00:00Z",
      "detail": "Primary window"
    },
    "claude": {
      "remaining": 42,
      "limit": 100,
      "detail": "Five-hour window"
    },
    "copilot": {
      "remaining": 180,
      "limit": 300,
      "detail": "Premium requests"
    },
    "mistral": {
      "windows": [
        {
          "id": "api",
          "label": "API",
          "unit": "count",
          "remaining": 25.5,
          "limit": 25.5,
          "used": 0,
          "resetAt": "2026-11-01T00:00:00Z"
        },
        {
          "id": "vibe",
          "label": "Vibe Code",
          "unit": "count",
          "remaining": 234.1,
          "limit": 255,
          "used": 20.9,
          "resetAt": "2026-11-01T00:00:00Z"
        }
      ],
      "detail": "Mistral subscription"
    }
  }
}
```

## Widget settings

Right-click the widget → **Configure AI Limits…**.

### General

| Setting | Values | Default | Effect |
| --- | --- | --- | --- |
| Refresh interval | 1–60 minutes | 5 minutes | How often the collector runs. **Refresh** in the popup runs it at once. |
| Show unavailable providers | on/off | on | Off hides unavailable rows (neither `ok`, `stale`, `error`, nor `rateLimited`) from the popup and panel. |
| Hide providers with no usage yet in the panel and tooltip | on/off | off | Panel and tooltip only: hides providers with no sign-in, no allowance, or an untouched (100% left / 0% used) allowance. Error rows stay. |
| Show usage as used instead of remaining | on/off | off | Switches the panel (text, level bars, and segment meters), tooltip, notifications, and popup text, bars, pace notches, and charts from remaining allowance to consumption. |
| Show the closest reset when a rolling window is exhausted | on/off | on | The panel shows the time until reset in place of an exhausted rolling window. Monthly allowances, such as Mistral's and Copilot's, are excluded: their rows already carry their reset time. |
| Keep showing the remaining percentage in the panel | on/off | off | With the option above on, keeps an exhausted window's `0%` in the panel and tooltip instead of the time until reset. The reset stays in the popup's `R` hint. |
| Panel shows | Every provider's values / Only the provider closest to running out / Icons with level bars / Icons with segment meters | Every provider's values | See [panel modes](../README.md#panel-modes). |
| Mark the even-use pace on each usage bar | on/off | on | The [pace notch](../README.md#the-pace-notch). |
| Notify below | Off, 5–50% | 10% | Notify when a window falls to this share. |
| Notify when a window runs out and when it is usable again | on/off | on | |
| Popup reset text | Short duration (`30min`) / Long date (`14 Oct 12:25`) / Both | Long date | The popup's reset hint. The panel uses the short duration unless the option above keeps it on the percentage. |
| Show | one checkbox per provider, with up/down buttons | all shown | Hide providers and set their order in the panel, popup, and tooltip. A new provider appears at the end. |
| CodexBar CLI | a path | empty | Path to the CodexBar CLI. Not yet passed to the collector: set `path` under `codexbar` in `providers.json`, or `LIMIT_WIDGET_CODEXBAR`, instead. |

### Providers

Lists every supported provider with its sign-in type, what it shows, and its
setup, and marks the ones in use. Each entry links to the provider's usage
page.
