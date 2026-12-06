# AI Limits — KDE Plasma 6 widget

[![CI](https://github.com/SLASHLogin/ai-limits-plasmoid/actions/workflows/ci.yml/badge.svg)](https://github.com/SLASHLogin/ai-limits-plasmoid/actions/workflows/ci.yml)
[![License: GPL v3+](https://img.shields.io/badge/License-GPLv3+-blue.svg)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**Contributions are very welcome** — bug reports, new providers, panel layouts,
and translations especially. If you are not sure whether an idea fits, open an
issue and ask; a rough patch with a question attached is fine. See
[`CONTRIBUTING.md`](CONTRIBUTING.md) to get started.

A small Plasma 6 panel widget for keeping ChatGPT, Claude Code, GitHub
Copilot, Mistral Vibe, and Antigravity limits in one monochrome view. The panel
representation is a single compact summary (`C  — · A  — · G  — · M  — · V  —`);
clicking it opens a popup with one symbolic row per provider. A setting can draw
the same values as monochrome, LCD-style segment meters instead of percentages.

The widget uses the local sign-ins already used by the provider CLIs; it does
not scrape browser dashboards or read browser cookies. Codex, Claude, Copilot,
Mistral, and Antigravity are all read automatically when their local CLI
credentials are available. Unknown values stay `—`; they are never shown as zero.

![AI Limits expanded widget](screenshots/widget-popup.png)

![AI Limits settings](screenshots/widget-settings.png)

## Install

The only dependencies are the normal Plasma 6 runtime and Python 3. The
collector ships inside the widget package, so no separate executable has to be
on `PATH`.

From the KDE Store, install through **Edit Panel → Add Widgets → Get New
Widgets**, or install the downloaded archive directly:

```sh
kpackagetool6 --type Plasma/Applet --install ai-limits.plasmoid
```

From source, either install the package alone:

```sh
kpackagetool6 --type Plasma/Applet --install package
```

or use CMake, which additionally puts the collector and the optional Claude
status-line bridge on `PATH` for command-line use:

```sh
cmake -S . -B build -DCMAKE_INSTALL_PREFIX="$HOME/.local"
cmake --build build
cmake --install build
```

Add **AI Limits** to the panel using **Edit Panel → Add Widgets**, then drag it
next to the task manager. It is a Plasma panel widget rather than a task-manager
plugin, so it can also be placed on the desktop.

## Setup and automatic collection

After installation, the helper automatically tries:

- **ChatGPT:** the ChatGPT OAuth login in `~/.codex/auth.json` (or
  `$CODEX_HOME`). Sign in with the Codex CLI using your ChatGPT account. If
  CLIProxyAPI owns the login, its OAuth copy is used when the Codex file's
  refresh token has already been rotated.
- **GitHub Copilot:** `gh api copilot_internal/user`, reusing GitHub CLI's
  keychain-backed login. Run `gh auth login` if needed. This is the endpoint
  used by current Copilot clients, but GitHub does not document it as a public
  third-party API, so it may change. gh answers for its active account; if you
  are logged in to several, pin the one with Copilot in `providers.json` with
  `{"providers": {"copilot": {"user": "octocat"}}}` so `gh auth switch` does
  not move the row.
- **Claude Code:** the OAuth login in `~/.claude/.credentials.json` (or
  `$CLAUDE_CONFIG_DIR`), read through the same usage endpoint Claude Code's own
  `/usage` command uses. Sign in with the Claude Code CLI. Nothing needs to be
  running: the widget shows **5h** and **7d** — plus per-model weekly windows on
  plans that have them — as of every refresh. Expired tokens are refreshed and
  written back the way the CLI does, so the login keeps working.
- **Mistral Vibe:** the plan's monthly allowances, read from the Admin console
  with a pasted browser session. Mistral exposes the included **API**
  allowance and the **Vibe Code** allowance only to a browser session on
  <https://admin.mistral.ai/subscription>, so the widget reads both from an
  opt-in `Cookie` header pasted into
  `~/.config/limit-widget/providers.json` as
  `{"providers": {"mistral": {"cookie": "…"}}}` — keep the file `0600`, it
  holds a session cookie. The widget shows both allowances as counted EUR
  windows as of every refresh. The session expires, so re-paste when the row
  notes it.
- **Antigravity:** the weekly Gemini allowance from the `agy` CLI's own `/usage`
  report. Install the `agy` CLI and sign in once with `agy` using your Google
  account (`GEMINI_API_KEY` sessions have no account quota). In `agy` 1.5.21+,
  Antigravity reports one shared weekly Gemini quota pool tied to your
  individual tier (consumed proportionally to token cost across Gemini models);
  if an older `agy` release still reports `Claude/GPT` or `5h` buckets, those
  are read too while applicable. Google AI Credits (`/credits`) are not
  included in `/usage`. The widget never reads or copies `agy`'s login, and
  nothing needs to be running: each refresh runs `/usage` in print mode, which
  sends no model prompt.

If the helper cannot read a Claude login, a status-line bridge can cache the
same windows instead:

```sh
limit-widget-setup claude
```

This backs up `~/.claude/settings.json`, wraps your existing status-line
command, and leaves credentials untouched. Values recovered this way are marked
stale and labelled with their age rather than being reset to zero.

If a CLI is not logged in, the popup gives a setup message instead of a fake
number. For a simple, credential-free snapshot, create
`~/.config/limit-widget/limits.json`:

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

A live sign-in always wins over a snapshot entry; the snapshot is the
fallback for providers without one.

For live values, use `~/.config/limit-widget/providers.json` to point at a
local command for each provider:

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

The Mistral entry also accepts a `cookie` key instead of a `command` — the
pasted Admin-session Cookie header described above, which adds the Vibe Code
monthly-plan window. A `command` overrides automatic collection for its
provider entirely, so the two keys are not combined.

Each command must print one JSON object to stdout, for example:

```json
{"remaining": 12, "limit": 100, "resetAt": "2026-08-01T00:00:00Z", "detail": "Primary window"}
```

Commands are executed without a shell, with an eight-second timeout, and only
their normalized result is sent to the widget. Keep credentials in the command
or a system secret store; do not put them in Plasma configuration or JSON files
that are world-readable. See `examples/` for copyable templates.

### More providers through CodexBar (optional)

The collectors above are built in and need nothing installed. If you want
breadth as well, install the [CodexBar](https://github.com/steipete/CodexBar)
CLI (MIT) and this widget will pick up the providers it reports — Cursor,
Gemini, Grok, OpenRouter, DeepSeek, Zed, AWS Bedrock and many more:

```sh
yay -S codexbar-cli          # Arch
brew install steipete/tap/codexbar
codexbar config enable --provider cursor
```

The widget runs `codexbar usage --format json` only if `codexbar` is on `PATH`.
It contributes providers this widget has no native collector for; Codex,
Claude, Copilot, Mistral, and Antigravity keep their built-in ones, so nothing
breaks if you remove the binary. Extra providers appear in the popup and are kept
out of the panel, which would otherwise grow past the width of the screen. Turn it
off with:

```json
{ "providers": { "codexbar": { "enabled": false } } }
```

Refresh is five minutes by default and can be changed in the widget settings
from 1–60 minutes. Press **Refresh** in the popup for an immediate update.

The settings page also lists every provider the widget has seen, so you can
switch off the ones you do not use, and takes an explicit path to the CodexBar
CLI if yours is not on `PATH`. Two more toggles live there: hiding providers
that have no usage yet from the panel and its tooltip (no sign-in, or a plan
without an allowance), and showing the closest reset time when a rolling
5h/weekly window runs out — monthly allowances such as Mistral's and Copilot's are
excluded, since their rows already carry their reset time.

## Provider limitations

- **ChatGPT:** the helper uses the same OAuth login and usage endpoint
  as the Codex CLI. OpenAI can change this client endpoint; if it stops
  working, sign in again or use a local adapter.
- **Claude Code:** the widget reads the five-hour and seven-day windows, and
  any per-model weekly windows, from the endpoint behind Claude Code's `/usage`.
  Anthropic can change this client endpoint; if it stops working, sign in again
  or use the status-line bridge.
- **GitHub Copilot:** the helper reads the current premium-interaction quota
  through the logged-in GitHub CLI. Account tiers may expose unlimited chat or
  completion quotas, which are displayed as unlimited rather than converted to
  a made-up total.
- **Mistral Vibe:** the helper reads the subscription's monthly allowance and
  month-to-date spend from Mistral's billing endpoints, using the API key the
  Vibe CLI stores. Those endpoints are not documented as a public API, and the
  key needs billing scope. The Vibe Code monthly-plan window needs a browser
  session, supplied as a pasted Cookie header, and the session expires.
- **Antigravity:** the helper invokes `agy -p /usage --output-format json` in
  print mode, reusing `agy`'s own Google sign-in. Each refresh starts `agy`
  briefly (about 1.5 seconds). `GEMINI_API_KEY` sessions have no account quota
  in `/usage`, and Google AI Credits (`/credits`) are not exposed in `/usage`.

The popup links to each provider's official usage page. See
[`docs/provider-support.md`](docs/provider-support.md) for the support matrix
and endpoint details.

### Checking that it works

Each time the widget runs the collector, the run is logged to
`~/.cache/limit-widget/runs.jsonl`: when it started, how long it took, which
process started it, and each provider's state, reason, and duration. Read it
without opening the popup:

```sh
python3 ~/.local/share/plasma/plasmoids/dev.slashlogin.ailimits/contents/tools/limit-widget-helper --status
```

It exits non-zero when the latest finished run had an error row or crashed,
or when a run died before finishing. A run that should have happened but is
missing from the list means the widget stopped refreshing. Failures inside the
widget itself, such as output it could not read, appear in
`journalctl --user -t plasmashell` with an `AI Limits:` prefix.

## Privacy

Collection is entirely local. The widget runs one Python collector on your own
machine and renders what it returns; there is no telemetry, no analytics, and
no server belonging to this project.

- Credentials are read from the locations the provider CLIs already use:
  `~/.codex/auth.json`, `~/.claude/.credentials.json`, and GitHub CLI's own
  credential store. They are never copied elsewhere, never written to Plasma
  configuration, and never exposed to QML — only normalized numbers reach the
  widget.
- When a Claude access token has expired, the collector refreshes it and writes
  the result back to `~/.claude/.credentials.json` exactly where the CLI expects
  it, with the file created `0600`.
- The only network requests are made directly to the providers, over HTTPS:
  `chatgpt.com` (Codex usage), `api.anthropic.com` and `platform.claude.com`
  (Claude usage and token refresh), and `api.github.com` via the `gh` CLI
  (Copilot quota). Requests carry your existing login and nothing else.
- The optional Mistral session cookie is read from
  `~/.config/limit-widget/providers.json` and sent only to `admin.mistral.ai`
  and `console.mistral.ai`, never anywhere else. When the Vibe Code window
  falls back to the console route, only the `csrftoken` and `ory_session_*`
  cookies cross; every other cookie stays origin-bound.
- For **Antigravity**, the collector runs `agy -p /usage --output-format json`
  locally inside an isolated temporary working directory. It never reads or
  copies `~/.gemini/antigravity-cli` credentials; `agy` itself contacts Google
  using its own sign-in, with auto-update disabled and browser openers blocked.
- If a provider is not signed in, its row shows a setup message. Unknown values
  stay `—` and are never shown as zero.

## KDE Store status

The widget package is self-contained and ready for Store upload; see
[`docs/kde-store.md`](docs/kde-store.md) for the release checklist and the
endpoint-stability disclosure that belongs in the listing.

## Development and tests

```sh
cmake -S . -B build -DBUILD_TESTING=ON
ctest --test-dir build --output-on-failure
```

The test suite uses sanitized temporary configuration and never contacts a
provider. Manual Plasma testing should cover both horizontal and vertical
panels, a missing helper, malformed JSON, and a command timeout.

To build the archive for Store upload:

```sh
./tools/make-store-archive.sh
```

## Contributing

Contributions are welcome and actively wanted. Good places to start:

- **Add a provider.** The collector is one Python file and each provider is a
  self-contained function; `CONTRIBUTING.md` walks through it.
- **Report what breaks.** These are vendor client endpoints and they move.
  An issue saying "Codex stopped reporting today" is genuinely useful.
- **Translations.** Strings go through `i18n()`/`qsTr()` already.
- **Panel layouts.** Vertical panels and very small panel heights get the least
  testing.

Every pull request runs the collector tests plus licence and secret hygiene
checks, and attaches a built package a reviewer can install. See
[`CONTRIBUTING.md`](CONTRIBUTING.md) for the build steps and the DCO sign-off.

## License

The widget is licensed **GPL-3.0-or-later**; see [`LICENSE`](LICENSE). If you
distribute a modified version, its source has to be available under the same
terms.

Version 1.0.0 is the first release and is GPL-3.0-or-later. The project carried
the MIT license during development before that, and anyone who took a copy of
those earlier commits keeps their MIT rights to them; relicensing applies going
forward, not retroactively.

The provider logos are **not** covered by the GPL grant. They are trademarks of
OpenAI, Anthropic, GitHub, Mistral AI, and Google, used only to identify which
service each row refers to, and excluded as an additional term under GPL-3.0
section 7(e). See [`TRADEMARKS.md`](TRADEMARKS.md) for the notice and
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for each file's origin.

This project is not affiliated with, endorsed by, or sponsored by OpenAI,
Anthropic, GitHub, Mistral AI, or Google.
