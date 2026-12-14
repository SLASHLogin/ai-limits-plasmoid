# Changelog

## 1.7.0

- Fixed: the tooltip still listed providers that were switched off or hidden
  by "Show unavailable providers".
- Fixed: when no provider qualifies for the panel (for example with every
  provider hidden or untouched), the widget now shows its icon in a square
  clickable button instead of shrinking to an empty 8 px strip.
- Fixed: "Show unavailable providers" now applies to the panel too. Providers
  with a failed read stay visible in both the panel and the popup, where their
  error is explained.
- New: a "Show usage as used instead of remaining" setting. It applies to the
  panel (text, level bars, and segment meters), tooltip, notifications, and
  popup text, bars, pace notches, and charts. Where the panel picks one of
  several limits, such as the tightest weekly cap, it shows the most consumed
  one, so the tightest limit stays visible. An exhausted rolling window still
  shows only the time until reset unless "Keep showing the remaining percentage
  in the panel" is on.
- New: in used mode an unlimited plan reads `—`, because its consumption is
  unknown. "Hide providers with no usage yet" still does not treat it as empty.
- Fixed: the available count still included providers that were switched
  off or hidden by "Show unavailable providers".
- Fixed: Copilot keeps showing its allowance once usage passes the plan limit.
  GitHub reports spending past the allowance as a negative balance, which the
  collector rejected as unreadable, so the row went blank. It now shows 0 left.
- Fixed: Copilot came and went when GitHub CLI held several logins, because
  it followed `gh`'s active account. Pin one with
  `{"providers": {"copilot": {"user": "octocat"}}}` in `providers.json`; its
  token is used without switching `gh`. An account with no Copilot is now named
  as such instead of "no premium-request quota".
- Changed: "Hide providers with no usage yet" also hides them from the taskbar
  tooltip.
- New: a setting, "Keep showing the remaining percentage in the panel", keeps
  an exhausted window's `0%` in the panel and tooltip instead of the time
  until its reset. The reset stays in the popup's R hint. Off by default.
- New: a fourth panel display mode, "Icons with segment meters" (`segments`),
  draws each provider's percentages as monochrome, LCD-style segment columns
  (one column per percentage the text would show, so Claude and ChatGPT get
  two and Copilot gets one). Segments fill from the bottom with unlit segments
  ghosted; exhausted rolling-window resets and prepaid balances stay text.

## 1.6.0

- Docs: split `README.md` into how-to guides + [`docs/reference.md`](docs/reference.md),
  refresh [`docs/feature-parity.md`](docs/feature-parity.md),
  [`docs/alternatives.md`](docs/alternatives.md), and [`CONTRIBUTING.md`](CONTRIBUTING.md)
  for the unified 118-provider architecture, and update dark & light gallery
  screenshots.
- New: 29 media, audio, 3D, search, evaluation, and specialized AI app provider
  modules (`abacus`, `aiand`, `aixy`, `cosmic`, `deepgram`, `elevenlabs`,
  `exa`, `fal`, `flora`, `futureagi`, `higgsfield`, `langdock`, `linkup`,
  `lithosai`, `meshy`, `morse`, `munito`, `museai`, `neuralwatt`, `opendesign`,
  `parallel`, `replicate`, `sailresearch`, `sofya`, `soniox`, `tavily`,
  `tripo`, `typesafe`, `zoommate`) with symbolic icons, offline tests, and
  generated docs.
- New: 17 regional AI cloud and coding plan provider modules (`alibaba`,
  `alibabatokenplan`, `doubao`, `kimi`, `longcat`, `manus`, `mimo`, `minimax`,
  `moonshot`, `qoder`, `qwencloud`, `sakana`, `siliconflow`, `stepfun`,
  `traecn`, `workbuddy`, `zai`) with symbolic icons, offline tests, and
  generated docs.
- New: 21 router, gateway, proxy, and inference aggregator provider modules
  (`abliteration`, `aerostack`, `atlascloud`, `bifrost`, `chatbox`, `chutes`,
  `clawrouter`, `deepinfra`, `hyper`, `litellm`, `llmproxy`, `openrouter`,
  `sub2api`, `synthetic`, `tinyapi`, `trustedrouter`, `venice`, `vercel`,
  `xapi`, `xkiro`, `zenmux`) with symbolic icons, offline tests, and generated
  docs.
- New: 22 major LLM lab, cloud AI, and assistant provider modules
  (`azureopenai`, `bedrock`, `claudeplatform`, `deepseek`, `fireworks`,
  `gemini`, `googleaiultra`, `googledeveloper`, `grok`, `groq`, `huggingface`,
  `notion`, `nous`, `ollama`, `openai`, `perplexity`, `poe`, `raycast`,
  `t3chat`, `v0`, `vertexai`, `xai`) with symbolic icons, offline tests, and
  generated docs.
- New: 24 IDE, CLI, coding agent, and local provider modules (`amp`, `augment`,
  `clinepass`, `codebuff`, `coderabbit`, `commandcode`, `cursor`, `devin`,
  `devpass`, `factory`, `gitkraken`, `helmcode`, `ibmbob`, `jetbrains`, `kilo`,
  `kiro`, `llmman`, `muse`, `opencode`, `opencodego`, `warp`, `wayfinder`,
  `windsurf`, `zed`) with symbolic icons, offline tests, and generated docs.
- New: usage history & burndown charts. The collector records remaining-share
  history (8 days, mode `0600` under `$XDG_STATE_HOME/limit-widget/history.json`),
  projects `Out ~HH:MM` when spending outpaces the reset, and clicking a popup
  row opens per-window burndown charts against an even-use guide with a
  dedicated scrollbar gutter.
- New: desktop notifications via KNotification when a window falls to the
  configured threshold (10% by default, or Off), runs out, or becomes usable
  again, with the reset time. Hidden providers stay quiet, startup records a
  baseline without firing, and failed or unmeasured reads are not announced.
- New: panel display modes (`all`, `tightest` provider only, or icons with
  vertical level `bars`) in General settings, and reactive ComboBox binding for
  both panel mode and popup reset text format across Defaults/Reset.
- New: service status incidents from Statuspage.io and Google Workspace feeds
  (cached 4 minutes, opt out with `{"status": {"enabled": false}}`). Degraded
  service shows a muted monochrome warning icon beside the provider name in the
  popup; major/critical outages show a full-contrast monochrome error icon,
  mark the provider's panel icon, and include the incident summary in the tooltip.
- New: Providers settings page (`ConfigProviders.qml`) listing every supported
  provider from `--list-providers --json`, searchable, active providers first,
  with copyable setup instructions and links to each usage page.
- New: each usage bar marks the even-use pace — a 2 px notch where the fill
  would end had the allowance been spent evenly since the window opened. Switch
  it off in the settings' Display section.
- New: prepaid balances render as an amount (`$37.8` in the panel, `Credits
  $37.75` in the popup, with overdraft minus signs ahead of currency symbols),
  currency-denominated allowances render with their currency symbol, balance-only
  providers count as available in the popup header, and exhausted monthly
  windows stay at `0%` via collector `period: "month"` metadata instead of
  hardcoded provider ids.
- New: shared provider helper modules (`_web.py` for web-session/cURL cookie
  parsing, `_aliyun.py` for Alibaba Cloud console gateways, and `_opencode.py`
  for read-only reuse of API keys stored by OpenCode).
- New: opt-in browser cookie import for web-session providers, supporting
  Firefox and Chromium-family browsers (Chrome, Chromium, Brave, Edge,
  Vivaldi, Opera) via KWallet or Secret Service (`browserCookies.enabled: true`
  in `providers.json`; a pasted cookie always wins).
- New: `limit-widget-helper --text` prints the snapshot for a terminal: each
  provider's windows, balances, resets, and incidents.
- Changed: migrated all five providers (Codex/ChatGPT, Claude Code, GitHub
  Copilot, Mistral Vibe, and Antigravity) into self-contained modules under
  `contents/tools/providers/` and removed the legacy built-in collector
  scaffolding and duplicate HTTP transport from `limit-widget-helper`.
  Antigravity leaves no empty row on machines without it, and QML checks
  `independentPools` metadata instead of hardcoding the provider id.
- New: generic provider module abstraction under `contents/tools/providers/`,
  one file per provider sharing a stdlib toolkit (`_sdk.py`) for credentials,
  requests, loopback RPC, file locks, subprocesses, and normalized records.
  Modules run in parallel; optional providers return `None` when not set up,
  and core providers can declare `alwaysShow` and `order` as they migrate into
  the same architecture. `limit-widget-helper --list-providers` (`--json`
  optional) lists supported providers with their setup.
- Hardened: HTTP redirects keep credentials on their original origin and never
  downgrade from HTTPS; configured usage URLs must be `http://` or `https://`;
  non-finite numbers (`NaN`/`Inf`) are treated as unknown; token/cache writes
  use unique private temporary files.

## 1.5.1

- Fixed: removed the duplicate "Providers:" label from "Hide providers with
  no usage yet in the panel" on the General settings page so both provider
  options share a single form label.

## 1.5.0

- New: Antigravity. The collector asks the running Antigravity app's local
  language server for the model quota its model picker shows, using the port
  and request token the app records in `~/.gemini/antigravity/daemon/`.
  Models are folded into one window per vendor — Gemini and Claude — at the
  tightest model of each, with the plan tier as the row's detail. The row is
  blank while the app is closed.
- Antigravity's windows are independent model pools, so one running out
  does not stop the other. The panel keeps both values while either pool
  has quota left, and shows only the time until the closest reset once
  every pool is exhausted. The popup's `R` hint follows the same rule; the
  row's reset line already carries each pool's reset.
- The popup is wider (530 px) so an Antigravity row with both pools
  exhausted and a long reset hint no longer elides, and its height cap is
  raised so five rows fit without scrolling.

## 1.4.1

- Fixed: a Codex login whose refresh token CLIProxyAPI had already rotated
  was reported as expired even when CLIProxyAPI still held a live token. The
  collector now tries the OAuth copies in `~/.cli-proxy-api` and
  EasyCLIProxyAPI's `oauth` directory too, and refreshes the copy it read.

## 1.4.0

- New: the popup's header and the settings page's General entry carry
  the product's own mark — the bars over the gauge track, the same
  shapes as the store logo and hero — instead of the stock
  view-statistics icon.
- Fixed: the settings page's first option sat flush against the top edge.
  The page root is a KCM.SimpleKCM now, the same as the settings pages of
  Plasma's own widgets, which brings the standard margins — and scrolling,
  should the page ever outgrow the dialog.
- Fixed: the popup's Refresh button no longer matched the provider rows'
  Usage buttons. Its 28×28 size was set through width and height, which a
  RowLayout ignores — its children size through the attached Layout
  properties — so it rendered at the style's implicit size, larger and with
  its centre off the Usage buttons' line. Both are 28×28 again, sharing one
  centre line.
- Fixed: a provider with more than one usage bar showed its values in a
  smaller font than a single-bar provider, so rows read as if the widget
  shrank them — Claude Code next to GitHub Copilot. Every row now uses the
  same size, and a summary too wide for its row still elides from the left.
- New: providers can be reordered. Each row in the settings' provider list
  carries an up and a down button, and the saved order applies to the panel,
  the popup, and the tooltip alike. A newly supported provider appears at
  the end until it is moved.
- New: "Hide providers with no usage yet" now applies to the panel alone and
  also treats an untouched allowance as no usage — a provider whose every
  window sits at its full 100% hides alongside signed-out and allowance-less
  ones. The popup keeps listing every row. A window that carries no numbers
  (an unlimited plan, whose usage cannot be measured) keeps its provider
  visible, as do transient error rows. The panel also shrinks to fit what it
  still shows instead of stretching the remaining rows across the space the
  hidden ones used to take. The widget's width now mirrors the drawn content
  exactly, so its edges are equidistant from the first and last element
  rather than leaving a wider gap on the right.
- Fixed: the settings dialog came up empty, or kept whatever page was shown
  before, instead of the widget's own settings. The General category's source
  in `config.qml` is resolved against `contents/ui`, so the
  `ui/config/ConfigGeneral.qml` path pointed at `contents/ui/ui/config/…`,
  a file that does not exist — Plasma then silently created an empty page.
  The source is now `config/ConfigGeneral.qml`, the form Plasma's own
  widgets use.

## 1.3.1

- Fixed: the Mistral row reported frozen values with false thresholds. A
  `limits.json` snapshot entry shadowed the live collector forever; a snapshot
  is now the fallback only when a provider has no live sign-in.
- Fixed: Mistral values are read from the Admin console's subscription page
  with the opt-in pasted cookie — the only place Mistral exposes a plan's
  allowances. Both allowances the page carries are shown as counted EUR
  windows: the included **API** allowance and the **Vibe Code** allowance.
  The `api.mistral.ai/v1/billing/*` endpoints the 1.3.0 collector called do
  not exist (they answer 404), so the API-key path never produced a value and
  is removed; the Vibe CLI's key is no longer consulted.
- Fixed: the popup's long multi-window value label overflowed its row and
  painted over the Usage button, and the popup was too short for the rows it
  lists, cutting the last row's Usage button off. Values now elide within
  their row, and the popup sizes itself to the rows it shows (further rows
  scroll). The horizontal scrollbar is off: the rows' width is bound to the
  popup's width, so it could never scroll.
- New: a settings toggle hides providers with no usage yet — no sign-in, or a
  plan without an allowance. Transient error rows stay visible.
- New: a settings toggle (on by default) shows the closest reset time when a
  rolling 5h/weekly window runs out, in the panel and the popup. Monthly
  allowances — Mistral's EUR windows and Copilot's premium interactions — are
  excluded, since their rows already carry their reset time.

## 1.3.0

- New: Mistral Vibe support. The collector reuses the API key the Vibe CLI
  stores (`MISTRAL_API_KEY` or `~/.vibe/.env`, `$VIBE_HOME` aware) and reads
  the subscription's monthly allowance from Mistral's billing endpoints — the
  one monthly usage pool shared across Studio, the API, and Vibe Code. The row
  shows a monthly EUR window with the plan and credit balance in its detail;
  pay-as-you-go accounts without a monthly budget show the balance only.
- The Vibe Code monthly-plan window is read too, as a second window on the
  Mistral row. It is only exposed to a browser session, so it is opt-in:
  paste the Cookie header from admin.mistral.ai into
  `{"providers": {"mistral": {"cookie": "…"}}}` in `providers.json` (keep the
  file `0600`). The helper extracts the budget from the Admin subscription
  page's embedded payload and falls back to the console's `billing.vibeUsage`
  route, forwarding only the `csrftoken` and `ory_session_*` cookies. Session
  cookies expire; the row notes it and the monthly window keeps showing.
- The panel shows both Mistral windows side by side, as it shows Codex's and
  Claude's session and weekly values.

## 1.2.1

- Fixed: a Codex login kept in CLIProxyAPI was reported as signed out. The
  collector now reads that layout too, and token refreshes keep it in sync.
- The panel shows Codex's weekly limit next to its session limit, as it does
  for Claude.

## 1.2.0

- New: choose which providers the widget shows, in its settings. The list is
  built from whatever the collector last reported, so providers that exist only
  through CodexBar can be switched off too. Stored as ids to hide, so a newly
  supported provider appears by default instead of being silently absent from
  an existing configuration.
- New: a CodexBar CLI path setting, for installs that are not on `PATH`.
- Added `docs/feature-parity.md` comparing this widget against the others in
  its category, including what is still missing.

## 1.1.0

- New: providers from the [CodexBar](https://github.com/steipete/CodexBar) CLI
  (MIT) are picked up when `codexbar` is on `PATH` — Cursor, Gemini, Grok,
  OpenRouter, DeepSeek, Zed, AWS Bedrock and more. It is entirely optional: the
  three built-in collectors still need nothing installed, and they keep their
  own rows. Disable with `{"codexbar": {"enabled": false}}` in `providers.json`.
- CodexBar providers appear in the popup only. The panel grows with every row
  it draws, so dozens of providers would push the rest of the panel off screen.
- Fixed: a provider reporting three or more windows pushed its own name out of
  the popup row, because the value label had no width limit and the name was
  free to elide to nothing.
- Added `docs/alternatives.md` surveying the other widgets in this space.

## 1.0.2

- The Codex row shows OpenAI's mark again, shipped unmodified and used
  nominatively. `codex-generic-symbolic.svg` is bundled alongside it as a
  neutral drop-in for redistributions that would rather not carry a brand
  asset; see `TRADEMARKS.md`.

## 1.0.1

- Fixed: a Codex Spark weekly cap was labelled `7d`, the same as the combined
  weekly window, so the popup showed two rows that could not be told apart. It
  is now labelled `Spark 7d`.
- Vendor responses are now covered by tests using recorded fixtures, and the
  test suite runs with outbound network access blocked.

## 1.0.0

First release.

- Codex/ChatGPT, Claude Code, and GitHub Copilot usage in one monochrome panel
  widget, with a popup showing every window per provider.
- Claude usage is read live from the endpoint behind Claude Code's `/usage`, so
  nothing needs to be running. Includes the 5h and 7d windows plus per-model
  weekly windows on plans that have them.
- The collector ships inside the widget package, so a KDE Store install needs
  nothing on `PATH`.
- Unknown values stay `—` and are never shown as zero.
- Licensed GPL-3.0-or-later. Provider marks are excluded from the grant under
  section 7(e); the Codex glyph is original to this project.
