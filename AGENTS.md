# AGENTS.md — AI Limits (KDE Plasma 6 widget)

Conventions and user preferences learned from this project's history. Follow
them unless the user asks otherwise.

## Project overview

A Plasma 6 panel widget that shows AI service usage limits: ChatGPT, Claude
Code, GitHub Copilot, and Mistral Vibe natively, plus every provider CodexBar
tracks. The panel is compact; the popup has one row per provider. The
collector is Python shipped inside the widget package; the UI is QML.

```
package/contents/
├── tools/limit-widget-helper     # Python collector: entry point, 4 native providers,
│                                 #   status checks, usage history
├── tools/providers/              # One module per further provider (SPEC + fetch)
│   ├── _sdk.py                   # Context, records, HTTP/CLI/cookie access, URL-override
│   │                             #   validation, money formatting, month boundaries
│   ├── _web.py                   # Browser-session helpers: pasted cookie/cURL/token
│   │                             #   parsing, web failure records
│   ├── _aliyun.py                # Alibaba Cloud / Qwen Cloud console gateway
│   ├── _opencode.py              # Keys the OpenCode CLI stores, reused read-only
│   └── _cookies.py               # Opt-in browser cookie import
├── ui/main.qml                   # PlasmoidItem — panel + popup
├── ui/ProviderRow.qml            # One provider row (popup), with its burndown
├── ui/config/ConfigGeneral.qml   # General settings page (KCM.SimpleKCM)
├── ui/config/ConfigProviders.qml # Providers settings page
├── config/config.qml             # Config categories
├── config/main.xml               # Config schema (settings keys)
└── icons/                        # Symbolic SVGs per provider
tools/
├── gen-provider-docs.py          # Writes the provider-module blocks of the docs from SPECs
├── make-store-archive.sh         # Builds the KDE Store archive
└── changelog-section.py          # Extracts a version's CHANGELOG section
tests/
├── run-offline.sh                # Test runner (network blocked)
├── test_helper.py                # Collector unit tests
├── test_vendor_parsing.py        # Vendor response fixture tests
├── providers/                    # testkit.py + test_<id>.py per provider module
└── fixtures/                     # Recorded vendor responses (providers/<id>/ for modules)
```

## Build, test, install

```sh
./tests/run-offline.sh                                  # full test suite, network blocked
python3 tools/gen-provider-docs.py --check              # generated doc blocks are current
kpackagetool6 --type Plasma/Applet --upgrade package    # install/update the widget
plasmawindowed dev.slashlogin.ailimits                  # run standalone for testing
```

`qmllint` is at `/usr/lib/qt6/bin/qmllint`. Tests never make a live request:
vendor responses come from recorded fixtures in `tests/fixtures/`.

### Reloading the installed widget

Do this after QML changes, and whenever the user says "reload my installed
widget". plasmashell caches compiled QML, so clear the cache first. Restart it
through its systemd user unit: a plasmashell started with
`nohup plasmashell --replace &` from an agent's shell dies with that shell and
leaves the user without a panel or desktop.

```sh
kpackagetool6 --type Plasma/Applet --upgrade package
rm -rf ~/.cache/plasmashell/qmlcache
systemctl --user restart plasma-plasmashell.service
systemctl --user is-active plasma-plasmashell.service   # must print "active"
```

## Commit conventions

- One logical change per commit. The user asked: "Keep committing each change
  as minimal change commit."
- Run `./tests/run-offline.sh` before committing.
- Sign off with `git commit -s` (DCO).
- Feature and fix commits add a CHANGELOG entry under a new version heading
  and bump `package/metadata.json` to match. The release itself is just a tag.
- Every source file carries the SPDX header:
  ```
  SPDX-FileCopyrightText: 2026 SLASHLogin
  SPDX-License-Identifier: GPL-3.0-or-later
  ```
- Don't release unless asked. "Commit and push changes, do not release new
  version yet" means push without a tag. Only "release", "make a new release",
  or "let's release" means tag and publish.

## UI/UX preferences

Hard-won from the user's visual reviews; keep them.

### Naming

- Short names: "Codex / ChatGPT" → "ChatGPT", "API Usage" → "API",
  "Vibe Code Usage" → "Vibe Code".
- Panel short names are single letters: C, A, G, M.

### Panel (taskbar)

- A provider with several windows shows every value, e.g. `64%/36%` for
  Mistral's API/Vibe Code, `100%/0%` for Codex's 5h/7d.
- An exhausted rolling window (0%) shows only the time until reset, as a bare
  duration: `5H`, `7D`, `30min`. No percentage, no "resets", no period label.
- Durations use the biggest unit: `3d`, `6h`, `30min`, `15s`.
- Period labels are capitalized: `5h` → `5H`, `7d` → `7D`, `Opus 7D`.
- The panel shrinks when providers are hidden; remaining items don't stretch
  across the freed space.
- Equal margins on the left and right edges.
- Comfortable spacing between providers, not tight.

### Popup

- The reset hint uses "R", not "resets": `R 5H 30min`, `R 5H 14 Oct 12:25`.
- Period labels are capitalized: `5H`, `7D`, `Opus 7D`.
- The popup is wide enough that provider values are not truncated. Long
  provider names and the burndown caption may elide; that is deliberate.
- The reset text format is configurable: short duration, long date, or both.
- The popup lists every visible provider row; "Hide providers with no usage
  yet" does not affect it.
- Multi-window providers use the same font size as single-window ones.
- Refresh and the globe (Usage) button are both 28×28, square, aligned
  horizontally, and share one style (neither flat).
- The popup header and the General settings category use the product logo,
  `icons/ailimits-symbolic.svg`, not the old `view-statistics` icon.

### Settings

- Settings page roots are `KCM.SimpleKCM`, which gives standard top margins.
- `config.qml` resolves `source` relative to `contents/ui/`: use
  `"config/ConfigGeneral.qml"`, not `"ui/config/ConfigGeneral.qml"`. A page
  that renders empty or stale usually means this path is wrong.

### "Hide providers with no usage yet"

- Applies to the panel only; the popup always shows every row.
- A provider at 100% (untouched allowance) counts as "no usage yet" and is
  hidden.
- Signed-out (`unauthenticated`) and allowance-less providers are hidden.
- Error and rate-limited rows stay visible: a failure is not "not started".
- Windows without measurable numbers (unlimited plans) keep their provider
  visible.

### Provider ordering

- Providers are reordered from settings with up/down buttons per row.
- The saved order applies to the panel, popup, and tooltip.
- A newly reported provider appears at the end until moved.

### Screenshots

- Update `screenshots/` when the UI changes significantly, in both light and
  dark themes.

## Collector conventions

- Codex, Claude, Copilot, and Mistral live in `limit-widget-helper`; every
  other provider is one module in `tools/providers/`, written against
  `_sdk.py`.
- A module returns `None` when nothing is set up on the machine; it then gets
  no row. Only providers the user configured appear.
- Module ids are CodexBar's provider ids, so optional CodexBar rows dedupe
  against them.
- Stdlib only. Everything external (network, env, files, subprocesses,
  cookies) goes through the `Context`, which tests replace with fakes.
- `limits.json` is a fallback only: a live sign-in always wins, and a snapshot
  never shadows live values.
- Unknown values stay `—`; never substitute zero.
- Mistral is read from `admin.mistral.ai/subscription` with a pasted browser
  session cookie (opt-in in `providers.json`). The API-key path does not work:
  its endpoints return 404.
- Requests go directly to the provider over HTTPS. The one exception is a
  user-configured self-hosted endpoint on loopback, a private network, or
  `.local`, which may use plain HTTP (`_sdk.plain_http_allowed`).
- Credentials never reach QML; only normalized numbers do.

## Adding a provider

Done means: the module, its icon, and its test are in place, the generated
doc blocks are regenerated, and the tests pass.

- `package/contents/tools/providers/<id>.py` with a `SPEC` and `fetch(ctx)`;
  `openrouter.py` shows the shape. Build windows with `window(...)` and prepaid
  amounts with `balance(...)`. No limit means no window: never invent a number.
- `SPEC` is the provider's single source of documentation: `name`, `url`,
  `auth`, `setup`, `source`, and `values` feed the module table in
  `docs/provider-support.md`, and `icon` (`from`, `license`, `mark`, `owner`)
  feeds `THIRD_PARTY_NOTICES.md` and `TRADEMARKS.md`. Run
  `python3 tools/gen-provider-docs.py` to rewrite the blocks between
  `<!-- BEGIN/END provider-modules -->`; never edit them by hand.
- A symbolic 24px SVG in `package/contents/icons/`: Lobe Icons (MIT) when it
  has the mark. Without one, set `symbol` to `codex-generic-symbolic.svg` and
  omit `icon`.
- `tests/providers/test_<id>.py` using `testkit.ProviderTestCase`, with
  fixtures in `tests/fixtures/providers/<id>/`.
- A status page, if the provider has a Statuspage.io one, in `STATUS_PAGES`
  in `limit-widget-helper`.
- README.md if the provider is worth naming there, and a CHANGELOG entry.

## Release process

When the user asks to release:

1. Verify: `./tests/run-offline.sh`, `./tools/make-store-archive.sh`.
2. The version in `package/metadata.json` is already bumped by the feature
   commits.
3. Tag: `git tag -a "v<version>" -m "AI Limits <version>"` (the `v1.2.1`
   annotated-tag format).
4. Push: `git push origin main && git push origin v<version>`.
5. `.github/workflows/release.yml` verifies, builds and audits the archive,
   and publishes the GitHub release.

## Working with the user

- Instructions are terse, often one-liners. Execute them without asking for
  confirmation.
- "Continue" means keep going.
- The user reviews visually: they install the widget and look. Expect
  follow-ups such as "the margins are off", "too close", "make them the same
  size".
- Keep changes minimal and focused; don't refactor unrelated code.
