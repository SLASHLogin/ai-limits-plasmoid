# AI Limits — KDE Plasma 6 widget

[![CI](https://github.com/SLASHLogin/ai-limits-plasmoid/actions/workflows/ci.yml/badge.svg)](https://github.com/SLASHLogin/ai-limits-plasmoid/actions/workflows/ci.yml)
[![License: GPL v3+](https://img.shields.io/badge/License-GPLv3+-blue.svg)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**Contributions are very welcome** — bug reports, new providers, panel layouts,
and translations especially. If you are not sure whether an idea fits, open an
issue and ask; a rough patch with a question attached is fine. See
[`CONTRIBUTING.md`](CONTRIBUTING.md) to get started.

A small Plasma 6 panel widget for keeping AI usage limits in one monochrome
view: ChatGPT, Claude Code, GitHub Copilot, and Mistral Vibe built in, plus
more than a hundred further providers — Gemini, Grok Build (formerly Cursor),
OpenRouter, DeepSeek, z.ai, Kimi, Kiro, Amp, Warp, Perplexity, and the rest of
what [CodexBar](https://github.com/steipete/CodexBar) covers — with nothing extra to
install. The panel shows a compact value per provider; clicking it opens a
popup with one symbolic row per provider.

The widget reuses the sign-ins you already have: the provider CLIs' own logins,
API keys you give it, and — only if you opt in — browser sessions. A provider
with nothing set up is simply not shown. Unknown values stay `—`; they are
never shown as zero.


Beyond the numbers, each usage bar marks the even-use pace, a click on a row
opens its burndown, the row warns when a window will run out before it resets,
desktop notifications announce a window running low, running out, and coming
back, and providers' status pages are checked for incidents;
[Reading pace, burndown, and run-out times](#reading-pace-burndown-and-run-out-times)
explains each.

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

## Documentation

- **How-to guides**, below: [set up the built-in providers](#set-up-the-built-in-providers),
  [any other provider](#set-up-any-other-provider),
  [browser cookies](#import-browser-cookies),
  [the Claude status-line bridge](#use-the-claude-status-line-bridge),
  [your own command](#feed-a-provider-from-your-own-command),
  [CodexBar](#add-providers-through-codexbar),
  [status checks](#turn-off-status-checks), and
  [the panel and notifications](#choose-what-the-panel-shows-and-when-to-be-notified).
- **Reference:** [`docs/reference.md`](docs/reference.md) for files, CLI
  flags, environment variables, `providers.json`, `limits.json`, and every
  setting; [`docs/provider-support.md`](docs/provider-support.md) for what
  each provider reads and the JSON a source returns.
- **Explanation**, below: [reading pace, burndown, and run-out times](#reading-pace-burndown-and-run-out-times),
  [provider limitations](#provider-limitations), and [privacy](#privacy);
  how [Claude Code](docs/provider-support.md#claude-code) and
  [Mistral Vibe](docs/provider-support.md#mistral-vibe) are read.

## How-to guides

### Set up the built-in providers

The helper tries these automatically after installation:

- **ChatGPT:** sign in with the Codex CLI using your ChatGPT account. The
  OAuth login in `~/.codex/auth.json` (or `$CODEX_HOME`) is used. If
  CLIProxyAPI owns the login, its OAuth copy is used when the Codex file's
  refresh token has already been rotated.
- **GitHub Copilot:** run `gh auth login`. The helper calls
  `gh api copilot_internal/user`, reusing GitHub CLI's keychain-backed login.
  This is the endpoint current Copilot clients use, but GitHub does not
  document it as a public third-party API, so it may change. `gh` answers for
  its active account; if you are logged in to several, pin the one with Copilot
  in `~/.config/limit-widget/providers.json` with
  `{"providers": {"copilot": {"user": "octocat"}}}` so `gh auth switch` does
  not move the row.
- **Claude Code:** sign in with the Claude Code CLI. The OAuth login in
  `~/.claude/.credentials.json` (or `$CLAUDE_CONFIG_DIR`) is read through the
  same usage endpoint Claude Code's own `/usage` command uses. Nothing needs to
  be running: the widget shows **5h** and **7d** — plus per-model weekly
  windows on plans that have them — as of every refresh. Expired tokens are
  refreshed and written back the way the CLI does, so the login keeps working.
- **Mistral Vibe:** Mistral exposes the plan's included **API** allowance and
  **Vibe Code** allowance only to a browser session on
  <https://admin.mistral.ai/subscription>. Copy the `Cookie` header of a
  signed-in request to that page and paste it into
  `~/.config/limit-widget/providers.json`:

  ```json
  {"providers": {"mistral": {"cookie": "…"}}}
  ```

  Keep the file `0600`: it holds a session cookie. The widget shows both
  allowances as counted EUR windows as of every refresh. The session expires;
  re-paste the cookie when the row says so.

If a CLI is not logged in, the popup gives a setup message instead of a fake
number.

### Set up any other provider

Every further provider is built in too, one module each in
`contents/tools/providers/`. A provider appears once it is set up in one of
these ways:

- Sign in with its CLI (Gemini CLI, Kiro, Amp, Codebuff, Grok, …).
- Put its API key in `~/.config/limit-widget/providers.json` under its id, or
  in its usual environment variable:

  ```json
  { "providers": { "openrouter": { "apiKey": "sk-or-…" }, "zai": { "apiKey": "…" } } }
  ```

- Paste a browser session as `cookie`, or
  [import it from your browser](#import-browser-cookies).

Keys OpenCode already stores are reused for OpenRouter and DeepSeek.
**Settings → Providers** lists every provider with what it reads and how to
set it up, as do `limit-widget-helper --list-providers` and the
[provider support matrix](docs/provider-support.md#provider-support-matrix).

### Import browser cookies

Providers that only answer a signed-in browser session can read it from
Firefox or a Chromium-family browser instead of a pasted cookie. Opt in by
adding this to `providers.json`:

```json
{ "browserCookies": { "enabled": true } }
```

Choosing browsers and profiles, the KWallet prompts, and what is read are
described in
[Browser cookies](docs/provider-support.md#browser-cookies).

### Use the Claude status-line bridge

If the helper cannot read a Claude login — for example because the CLI keeps
credentials somewhere other than `~/.claude/.credentials.json` — let Claude
Code's status line cache the same windows:

```sh
limit-widget-setup claude
```

This backs up `~/.claude/settings.json` (mode `0600`), wraps your existing
status-line command, and leaves credentials untouched;
`limit-widget-setup claude --restore` undoes it. To wrap the command by hand
instead, set it in `~/.claude/settings.json`:

```json
{
  "statusLine": {
    "type": "command",
    "command": "limit-widget-claude-statusline --delegate bash /home/me/.claude/statusline-command.sh"
  }
}
```

Values recovered this way are marked stale and labelled with their age rather
than being reset to zero.

### Feed a provider from your own command

To supply values yourself, point a provider at a local command in
`~/.config/limit-widget/providers.json`:

```json
{ "providers": { "codex": { "command": ["/home/me/bin/codex-limit"] } } }
```

The command prints one JSON object, such as
`{"remaining": 12, "limit": 100, "resetAt": "2026-08-01T00:00:00Z"}`, and
replaces automatic collection for that provider. For a credential-free
fallback, write the same values to `~/.config/limit-widget/limits.json`
instead; a live sign-in always wins over it. See
[Command sources](docs/reference.md#command-sources) and
[limits.json snapshot](docs/reference.md#limitsjson-snapshot) for the rules
and full examples, and `examples/` for copyable templates.

### Add providers through CodexBar

Everything above works without it. If the
[CodexBar](https://github.com/steipete/CodexBar) CLI (MIT) is installed, the
widget also picks up any provider it reports that has no row here yet:

```sh
yay -S codexbar-cli          # Arch
brew install steipete/tap/codexbar
codexbar config enable --provider cursor
```

The widget runs `codexbar usage --format json` only if `codexbar` is on
`PATH`, or at the `path` given under `codexbar` in `providers.json`. It
contributes only providers that have no row of their own here, so nothing
breaks if you remove the binary. Extra providers appear in the popup and are
kept out of the panel, which would otherwise grow past the width of the
screen. Turn it off with:

```json
{ "providers": { "codexbar": { "enabled": false } } }
```

### Turn off status checks

The widget checks the public status pages of the providers you use. To stop
it, add to `providers.json`:

```json
{ "status": { "enabled": false } }
```

### Choose what the panel shows and when to be notified

Open the widget's settings (**Configure AI Limits…**). There you can:

- switch providers off and reorder them;
- show usage as used instead of remaining;
- hide providers with no usage yet from the panel and tooltip;
- keep showing the percentage on exhausted windows in the panel instead of the reset countdown;
- show only the provider closest to running out, icons with level bars, or icons with segment meters;
- set the warning threshold for notifications, or turn notifications off;
- change the refresh interval (1–60 minutes, five by default). **Refresh** in
  the popup updates at once; `limit-widget-helper --text` prints the same
  snapshot in a terminal.

Every setting is listed in [Widget settings](docs/reference.md#widget-settings).


## Reading pace, burndown, and run-out times

Most limits are allowances that refill: 5 hours, 7 days, a month. A number
like "40% left" says how much fuel is in the tank, but not whether it will
last until the refill. The widget adds three readings for that, and each
uses the same yardstick: the **even-use pace**, the share that would be left
right now if the allowance were spent at a steady rate from the start of the
window to its reset — full at the start, empty at the reset.

The pace needs to know when the window started. Rolling windows know their
length (`5H`, `7D`); monthly allowances start one calendar month before their
reset. A window without either gets no pace. With **Show usage as used instead
of remaining** enabled, the bars, pace notches, and charts flip to consumption
together (`0%` at the start, `100%` at the reset).

### The pace notch

Each usage bar is a fuel gauge: the fill is what is left. The notch cut
through it marks the even-use pace. A fill that ends short of the notch means
you are spending faster than the window refills and will run dry before the
reset at this rate; a fill past it means headroom. Turn the notch off with
**Mark the even-use pace on each usage bar**.

### The burndown

Click a row to open its burndown: one small chart per window, the same idea as
a sprint burndown chart. Time runs left to right across the window, ending at
the reset on the right edge; height is the share left. The shaded wedge is
the even-use guide, falling from full at the window's start to empty at the
reset. The line is what was actually left, and its dot is now. A line above
the wedge is spending slower than even; inside it, faster. The caption reads
`40% left · pace 55%`: the share left, then the even-use share for now.

The chart is drawn from usage history the collector records on every refresh
(remaining shares and times only, kept for eight days), so a new window has
little to show:

- Once the history covers about 12 pixels of the window — ten minutes of a
  `5H` window, five and a half hours of a `7D` one — the chart spans the whole
  window.
- Shorter history, from two minutes, is zoomed to the recorded stretch, with
  the slice of the guide it covers; the caption ends `· last 25min`.
- Less than that shows "Collecting history".

### Projected run-out

When a window is on track to empty before it resets, its row says when:
`Out ~14:20`, or with a date when that is more than a day away. Like a car's
range estimate, it extrapolates the current rate: the spending since the
window last refilled, so an earlier burst before a reset does not count. It
needs at least half an hour of spending, and nothing is shown when the window
would last to its reset.

### Panel modes

The panel can show every provider's values (the default), only the provider
closest to running out — the one window with the lowest share left — each
provider's icon with a single level bar, or each provider's icon with
monochrome, LCD-style segment meters (one column per percentage, keeping reset
countdowns and prepaid balances as text). The popup is not affected.

### Notifications

After each refresh the widget compares every window with the previous
refresh and sends a desktop notification when a window falls to the warning
threshold (10% by default), when it runs out, and when it is usable again.
Starting the widget announces nothing; providers switched off in settings
stay quiet; and a failed read is not a change, so it neither notifies nor
resets what the next read is compared with.

### Status incidents

For providers with a public status page — Statuspage.io pages, and Google
Workspace's incident feed for Gemini and Antigravity — the collector checks for incidents on
each refresh, reusing an answer for four minutes. An incident puts a badge
next to the provider's name: a warning sign for degraded service or
maintenance, an error sign for a major outage. Hover it for the description;
click it to open the status page. A check that fails keeps the last answer
rather than claiming an outage or an all-clear it never saw. Only providers
you have set up are checked, and the requests carry no credentials.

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
- **Mistral Vibe:** the helper reads the plan's monthly API and Vibe Code
  allowances from the `admin.mistral.ai` subscription page, using a browser
  session you paste as a Cookie header. Mistral offers no API-key route to
  these numbers (the billing endpoints answer 404 to a key), the page is not a
  public API, and the session expires, so the cookie has to be re-pasted.

The popup links to each provider's official usage page. See
[`docs/provider-support.md`](docs/provider-support.md) for the support matrix
and endpoint details.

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
- Further providers send their key or session only to that provider's own
  API, over HTTPS (or plain HTTP to a self-hosted gateway on your own
  network). Browser cookies are read only when you enable it, from the local
  profile, decrypted in memory, and never stored.
- Status checks fetch the providers' public status pages; they carry no
  credentials. Usage history — remaining shares and times, nothing else —
  stays in `~/.local/state/limit-widget/history.json` for eight days.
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

- **Add a provider.** Each provider is one module in
  `package/contents/tools/providers/` with a fixture-backed test; `AGENTS.md` and
  `openrouter.py` show the shape.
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
their owners — OpenAI, Anthropic, GitHub, Mistral AI, and the others listed in
`TRADEMARKS.md` — used only to identify which service each row refers to, and excluded as an additional term under GPL-3.0 section
7(e). See [`TRADEMARKS.md`](TRADEMARKS.md) for the notice and
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for each file's origin.

This project is not affiliated with, endorsed by, or sponsored by OpenAI,
Anthropic, GitHub, Mistral AI, or any other provider it reads.
