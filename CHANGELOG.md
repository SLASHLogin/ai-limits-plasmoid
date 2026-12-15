# Changelog

## 1.5.0

- New: providers beyond the built-in four are modules in
  `contents/tools/providers/`, one file each, sharing a small toolkit for
  credentials, requests, and records. They are read in parallel, and a
  provider with nothing set up on the machine gets no row at all, so
  supporting many providers costs nothing to someone who uses few.
  `limit-widget-helper --list-providers` lists them with their setup.
- New: prepaid balances show as an amount — `$37.8` in the panel,
  `Credits $37.75` in the popup — and allowances measured in money read
  `$74.50 / $100` instead of a bare count.
- New: each usage bar marks the even-use pace — where the fill would be
  now had the allowance been spent evenly since the window opened. A fill
  short of the mark is usage outrunning the refill. Rolling windows read
  their length from the source or label; monthly allowances (Copilot,
  Mistral) run from one calendar month before their reset. Switch it off
  in the settings' Display section.
- New: the collector keeps a short usage history — each window's
  remaining share and its time, nothing else, for eight days in
  `~/.local/state/limit-widget/history.json` — and projects when a window
  will run out at the rate since it last refilled.
- New: click a provider row to open its burndown — a small tile per
  window under the gauges. A shaded wedge is the even-use guide, full at
  the window's start and empty at its reset; the line is what was actually
  left, ending in a dot at now; the caption reads `20% left · pace 36%`. A
  chevron marks rows that open. A window whose history does not yet span
  a visible stretch of it is zoomed to what was recorded, with the slice
  of the guide it covers (`87% left · pace 56% · last 45min`); under two
  minutes of history it says `Collecting history`. Opening a row scrolls
  within the popup rather than resizing it. When a window will run out before it resets,
  the row says so: `Out ~14:20`.
- New: service incidents. Providers with a public status page — OpenAI,
  Anthropic, GitHub, Gemini, Grok Build, and a few more — are checked every
  few minutes; an incident puts a warning beside the provider's name in
  the popup (hover for the description, click for the status page) and
  an outage marks its icon in the panel. Turn it off with
  `{"status": {"enabled": false}}` in providers.json.
- New: notifications. A window falling to 10% left (configurable, or
  off), running out, and becoming usable again each raise a desktop
  notification with the reset time. Hidden providers stay quiet, and a
  failed read is never announced as a change.
- New: panel modes. Besides every provider's values, the panel can show
  only the provider closest to running out, or each provider's icon with
  a level bar of its tightest window.
- New: `limit-widget-helper --text` prints the same snapshot for a
  terminal: each provider's windows, balances, resets, and incidents.
- New: a Providers page in the settings lists every supported provider —
  searchable, the ones in use first — with what it reads and how to set
  it up. It only reads; credentials stay in providers.json.
- New: OpenRouter — the API key's spending cap and the account's credit
  balance, from `apiKey` in providers.json or `OPENROUTER_API_KEY`.
- New: Optionally read web sessions from Firefox instead of pasting
  cookies
- New: Optionally read web sessions from Chrome, Chromium, Brave, Edge,
  Vivaldi and Opera
- Browser cookie import copies each browser's cookie database once per
  refresh, however many providers ask for a session.
- New: Cosmic AI — project input and output tokens against the plan
  allowance, from a Personal Access Token and project ID
  (apiKey/projectId, or COSMIC_TOKEN/COSMIC_PROJECT_ID).
- New: Aerostack — monthly AI tokens against the account allowance, from
  an account JWT (apiKey, or AEROSTACK_TOKEN).
- New: Sail Research — organization credit balance and 30-day spend, from
  an API key (apiKey, or SAIL_API_KEY).
- New: Sofya — available, plan, and purchased credits, from an API key
  (apiKey, or SOFYA_API_KEY).
- New: FLORA — available workspace balance and spend this month, from an
  API key with billing permission and a workspace ID (apiKey/workspaceId,
  or FLORA_API_KEY/FLORA_WORKSPACE_ID).
- New: Munito — spend today and this month against the organization's
  spend limits, from an Admin API key (apiKey, or
  MUNITO_API_KEY/MUNITO_ADMIN_KEY).
- New: Future AGI — AI credits and gateway requests against the free
  allowances, from an API key and secret key (apiKey/secretKey, or
  FI_API_KEY/FI_SECRET_KEY).
- New: IBM Bob — monthly Bobcoins used against the team budgets, from an
  IBM Bob API key (apiKey, or BOBSHELL_API_KEY).
- New: GitKraken AI — weekly AI credits, personal and organization pool,
  from a gitkraken.dev session token (apiKey/orgId, or
  GITKRAKEN_API_TOKEN/GITKRAKEN_ORG_ID).
- New: Morse — the API key's spend limit or the account's prepaid balance
  (USD), from an API key (apiKey, or MORSE_API_KEY).
- New: Meshy — spendable credit balance, from an API key (apiKey, or
  MESHY_API_KEY).
- New: Higgsfield — plan credits left in the selected workspace, from the
  Higgsfield CLI's sign-in (higgsfield auth login, higgsfield workspace
  set <id>).
- New: OpenAI — month-to-date organization spend, or API credit grants for
  legacy keys, from an Admin API key in providers.json or
  OPENAI_ADMIN_KEY.
- New: Azure OpenAI — deployment reachability and model, from an API key,
  endpoint, and deployment in providers.json or AZURE_OPENAI_* variables.
- New: Fireworks — spend over the last 30 days, from an API key in
  providers.json or FIREWORKS_API_KEY.
- New: xAI — prepaid credit (posted and live estimate) and 30-day spend,
  from a Management API key and team ID in providers.json or
  XAI_MANAGEMENT_API_KEY / XAI_TEAM_ID.
- New: Exa — month-to-date spend of one API key, from a Team Management
  service key and the API key ID in providers.json or EXA_SERVICE_KEY /
  EXA_API_KEY_ID.
- New: Deepgram — request count, audio hours, tokens, and TTS characters,
  from an API key with usage:read in providers.json or DEEPGRAM_API_KEY.
- New: Soniox — monthly spend against the organization budget and prepaid
  balance, from an Organization API key in providers.json or
  SONIOX_ORG_API_KEY.
- New: v0 — billing-cycle balance, API rate limit, and on-demand balance,
  from a v0 Platform API key in providers.json or V0_API_KEY.
- New: Hugging Face — Inference Providers charges this month, ZeroGPU
  quota, and prepaid credits, from `hf auth login`, HF_TOKEN, or a token
  in providers.json.
- New: Grok Build (Cursor) — monthly Total/Cursor/Third Party usage or
  request quota, Grok Bot weekly allowance, and on-demand spend cap, from
  the signed-in Cursor app, cursor-agent login, or a pasted cursor.com
  cookie.
- New: Grok — SuperGrok credit usage (7d or Month) with reset, prepaid
  balance and plan, from `grok login` or a pasted GROK_OAUTH_TOKEN.
- New: OpenCode — 5h and weekly quota, or spend and Zen balance for pay-
  as-you-go workspaces, from an opencode.ai cookie (pasted or browser).
- New: OpenCode Go — 5h, weekly and monthly quota plus the Zen prepaid
  balance, from an API key, the OpenCode CLI login, or an opencode.ai
  cookie.
- New: Warp — monthly credits used of the plan limit and add-on credits,
  from a Warp API key (WARP_API_KEY).
- New: Ollama — monthly included credits (or 5h/7d meters) and purchased
  credit balance, from an API key (OLLAMA_API_KEY) or an ollama.com
  session cookie.
- New: Vertex AI — highest quota usage in the project over 24h, from
  gcloud auth application-default login and a gcloud project.
- New: Bedrock — month-to-date Bedrock spend (against an optional budget)
  and 14-day Claude tokens/requests, from AWS keys or an AWS profile.
- New: Nous Portal — daily, weekly, and monthly usage (or the monthly
  credit grant), large-model allowance, top-up and usable credits, from a
  Hermes Agent login (`hermes auth add nous`).
- New: Muse Code — 5-hour and weekly subscription usage, from
  `TBH_CREDENTIAL_BACKEND=file muse login` or a pasted dca: token.
- New: CodeRabbit — reviews this billing period and its reset date, from
  the signed-in coderabbit CLI.
- New: Google AI Ultra — the shared monthly coding-agent allowance and its
  reset, from Hermes Agent signed in to Google AI Ultra.
- New: DeepSeek — prepaid balance (paid and granted split), from an API
  key (apiKey or DEEPSEEK_API_KEY) or a pasted platformToken.
- New: DeepInfra — prepaid balance, billing-cycle spend against the
  spending limit, and this month's spend, from an API key (apiKey or
  DEEPINFRA_API_KEY).
- New: Venice — DIEM epoch allocation and DIEM/USD balances, from an API
  key (apiKey or VENICE_API_KEY).
- New: Synthetic — weekly plan quota (or legacy 5h/weekly lanes) and
  hourly search quota, from an API key (apiKey or SYNTHETIC_API_KEY).
- New: ElevenLabs — character credits with reset, voice and professional
  voice slots, from an API key (apiKey or ELEVENLABS_API_KEY).
- New: Poe — point balance, from an API key (apiKey or POE_API_KEY).
- New: Chutes — rolling 4h and monthly subscription quotas (or pay-as-you-
  go chute quotas), from an API key (apiKey or CHUTES_API_KEY).
- New: Neuralwatt — subscription kWh allowance, key spending allowance,
  prepaid credit balance, and month's spend, from an API key (apiKey or
  NEURALWATT_API_KEY).
- New: Atlas Cloud — account balance (USD), from an API key (apiKey or
  ATLASCLOUD_API_KEY).
- New: Linkup — credit balance (USD), from an API key (apiKey or
  LINKUP_API_KEY).
- New: Tavily — account plan credits and API key credits, from an API key
  (apiKey or TAVILY_API_KEY).
- New: fal — credit balance, from an API key with billing read access
  (apiKey or FAL_KEY).
- New: Tripo — available credits and reserved credits, from an API key
  (apiKey or TRIPO_API_KEY).
- New: abliteration.ai — prepaid credit balance (USD) and credits used,
  from an API key (apiKey or ABLITERATION_API_KEY).
- New: Replicate — spend this month and prepaid credit balance, from a
  pasted replicate.com Cookie header (or browser cookies).
- New: Raycast — monthly AI credits left and renewal date, from a pasted
  www.raycast.com Cookie header (or browser cookies).
- New: TypeSafe — credit balance and spend this billing cycle, from a
  pasted console.typesafe.ai Cookie header (or browser cookies).
- New: Charm Hyper — Hypercredit balance, from an API key (HYPER_API_KEY)
  or a pasted hyper.charm.land Cookie header.
- New: Muse (muse.ai) — weekly token allowance used and top-up tokens
  used, from a pasted muse.ai Cookie header (or browser cookies).
- New: LithosAI — prepaid balance and spend this month, from a pasted
  console.lithosai.cloud Cookie header (or browser cookies).
- New: TinyApi — available credits, from a pasted tinyapi.rest Cookie
  header (or browser cookies).
- New: Parallel — prepaid credit balance and pending debit, from a pasted
  platform.parallel.ai Cookie header (or browser cookies).
- New: Claude Platform — Console API credit balance, subscription and
  purchased credit grants, and spend this month, from a pasted
  platform.claude.com Cookie header (or browser cookies).
- New: OpenDesign — five-hour and weekly subscription windows, from a
  pasted amr-api.open-design.ai Cookie header (or browser cookies).
- New: Google Developer Program — monthly Gen AI & Cloud credit left of
  the grant, with its expiry, from a pasted me.developers.google.com
  Cookie header (or browser cookies).
- New: ai& — organization spend over the last 30 days, from an API key
  (AIAND_API_KEY).
- New: LiteLLM — personal and team budgets (USD) with reset, or month-to-
  date spend, from apiKey and baseUrl in providers.json (LITELLM_API_KEY,
  LITELLM_BASE_URL).
- New: Bifrost — virtual-key budgets (USD) and token/request rate limits,
  from apiKey and baseUrl in providers.json (BIFROST_API_KEY,
  BIFROST_BASE_URL).
- New: LLM Proxy — lowest remaining quota group (%) with reset, requests
  and approx. spend, from apiKey and baseUrl in providers.json
  (LLM_PROXY_API_KEY, LLM_PROXY_BASE_URL).
- New: ClawRouter — monthly policy budget (USD) with reset and request
  count, from apiKey in providers.json (CLAWROUTER_API_KEY).
- New: sub2api — key quota and 5h/1d/7d rate limits, or subscription
  day/week/month limits (USD), and wallet balance, from apiKey and baseUrl
  in providers.json (SUB2API_API_KEY, SUB2API_BASE_URL).
- New: Aixy — applicable key/user/team/project/org budgets (USD) with
  reset and 7-day key spend, from apiKey in providers.json (AIXY_API_KEY;
  optional baseUrl).
- New: Wayfinder — local router health, 30-day requests and savings
  (detail only), from wayfinder-router on PATH or baseUrl in
  providers.json (WAYFINDER_GATEWAY_URL).
- New: llmman — model memory used by loaded models (%), from llmman on
  PATH or baseUrl in providers.json (LLMMAN_HOST; optional
  apiKey/LLMMAN_API_KEY).
- New: ZenMux — rolling 5h and 7d quotas with reset and PAYG balance
  (USD), from a Management API key as apiKey in providers.json
  (ZENMUX_MANAGEMENT_API_KEY).
- New: TrustedRouter — key spending limit (USD) and monthly spend, from
  apiKey in providers.json (TRUSTEDROUTER_API_KEY).
- New: Vercel AI Gateway — team credit balance (USD), or a personal budget
  (USD) with reset, from apiKey in providers.json (AI_GATEWAY_API_KEY), or
  accessToken and teamId (VERCEL_ACCESS_TOKEN, VERCEL_TEAM_ID).
- New: DevPass — plan cycle credits and premium 7d allowance (USD), from
  an LLM Gateway key as apiKey in providers.json (DEVPASS_API_KEY).
- New: xKiro — daily free-token allowance with reset and wallet balance
  (USD), from apiKey in providers.json (XKIRO_API_KEY).
- New: Chatbox AI — plan quota with reset, reward and top-up credits,
  image generations, from a License Key as apiKey in providers.json
  (CHATBOX_LICENSE_KEY).
- New: Perplexity — recurring, bonus, purchased and organization credits,
  or API Console balances, from a pasted Cookie header/session token or
  browser cookies.
- New: Manus — refresh credits, monthly credits and the credit balance,
  from a pasted session_id cookie/token or browser cookies.
- New: T3 Chat — 4-hour base usage and monthly overage, from a pasted
  Cookie header or cURL capture, or browser cookies.
- New: Sakana AI — 5-hour and weekly quotas and the pay-as-you-go balance,
  from a pasted console Cookie header (SAKANA_COOKIE).
- New: Abacus AI — monthly ChatLLM/RouteLLM compute credits, from a pasted
  Cookie header or browser cookies.
- New: Command Code — 5-hour and weekly limits, monthly USD credits and
  purchased credits, from an API key (COMMAND_CODE_API_KEY) or a pasted
  session cookie/token or browser cookies.
- New: Qoder — big-model credits and Teams organization balance, from a
  pasted Cookie header/cURL capture or browser cookies (qoder.com and
  qoder.com.cn).
- New: Groq — spend over the last 30 days, from a pasted console Cookie
  header or browser cookies; Enterprise API keys show request and token
  rates.
- New: Helmcode — plan credits or per-model token quotas, and the Cloud
  prepaid balance, from a pasted dashboard Cookie header or browser
  cookies (Helmcode Cloud and NaN Builders).
- New: ZoomMate — credits used against the budget cap, from browser
  cookies, a pasted Zoom Cookie header, or a cURL capture of the
  credits/status request.
- New: X API — the prepaid API credit balance, from a pasted console.x.com
  Cookie header or browser cookies.
- New: Notion AI — Standard and Select monthly AI credits (or the rolling
  and monthly windows) and the Notion Credits balance, from a pasted
  token_v2/Cookie header/cURL capture or browser cookies.
- New: Langdock — 5-hour and weekly included usage, from a pasted
  app.langdock.com Cookie header or browser cookies.
- New: ClinePass — 5-hour, weekly, and monthly limits, from an API key or
  `cline auth`.
- New: Codebuff — credit quota, weekly rate limit, and plan tier, from an
  API key or `codebuff login`.
- New: Zed — edit predictions, token spend, and plan, from the Zed editor
  sign-in or a zed.dev cookie.
- New: Kilo — credit balance, Kilo Pass allowance, plan and auto top-up,
  from an API key or `kilo auth login`.
- New: Amp — Tier agent dollars and orb hours, Amp Free, individual and
  workspace credits, from the Amp CLI, an access token, or an ampcode.com
  cookie.
- New: Devin — daily and weekly quotas and extra usage balance, from a
  bearer token and organization copied from app.devin.ai.
- New: Windsurf — daily and weekly quotas and plan, from Windsurf's local
  cache or a windsurf.com session bundle.
- New: Augment — billing-cycle credits and plan, from the Auggie CLI or an
  app.augmentcode.com cookie.
- New: Droid (Factory) — 5-hour, weekly, and monthly token limits and
  extra balance, from a Factory API key or an app.factory.ai cookie.
- New: JetBrains AI — monthly AI credits, next refill, and top-up credits,
  read from the IDE's own files.
- New: Kiro — monthly plan credits, overage, and bonus credits, from the
  signed-in kiro-cli.
- New: Gemini — daily Pro, Flash, and Flash Lite quotas and plan, from the
  Gemini CLI's Google sign-in.
- New: Moonshot — available balance (USD/CNY) and cash deficit, from an
  API key (apiKey or MOONSHOT_API_KEY, region for China).
- New: z.ai — Coding Plan 5h and weekly windows, MCP allowance, and the
  BigModel CN balance (CNY), from an API key (apiKey or Z_AI_API_KEY,
  region "bigmodel-cn" for China).
- New: MiniMax — 5h and weekly prompt windows, per-service quotas and
  points balance, from a Coding Plan API key or a platform session cookie.
- New: Kimi Code — 5h rate limit, 7d request quota, monthly total usage
  pool and Code 7d share with plan name, from a Kimi Code API key
  (KIMI_CODE_API_KEY), the kimi CLI login, or a kimi-auth cookie.
- New: Alibaba Coding Plan — 5-hour, weekly, and monthly request quotas
  with the plan name, from a pasted Model Studio / Bailian console cookie
  or a DashScope API key (region "international" or "china").
- New: Alibaba Token Plan — Team credits or Personal 5-hour/weekly/monthly
  usage, from the Bailian CLI (`bl`) or a pasted Bailian console cookie
  (region "intl", "cn", "intl-personal", or "cn-personal").
- New: Qwen Cloud — Team credit pool or Individual 5-hour/weekly/monthly
  usage, from a pasted home.qwencloud.com cookie.
- New: Xiaomi MiMo — Token Plan credits and console balance with plan
  name, from a Token Plan API key (MIMO_API_KEY, region cn/sgp) or a
  mimo.mi.com session cookie.
- New: Doubao — Coding Plan and Agent Plan 5h, weekly and monthly windows
  (or the Ark key's request limit), from arkcli auth login, Volcengine
  access keys, or an Ark API key.
- New: StepFun — 5h and 7d Step Plan rate limits, or the credit balance on
  credit plans, with plan name, from a pasted Oasis-Token (STEPFUN_TOKEN)
  or username and password (STEPFUN_USERNAME/STEPFUN_PASSWORD).
- New: LongCat — token pack used/total and pending fuel packs, from a
  pasted longcat.chat cookie (LONGCAT_MANUAL_COOKIE) or browser cookie
  import.
- New: SiliconFlow — account balance (CNY or USD), from a
  cloud.siliconflow.cn cookie (China) or an API key with region
  "international" (SILICONFLOW_API_KEY).
- New: Trae CN — credits used of the total with plan name, from a pasted
  trae.cn cookie or browser cookie import.
- New: WorkBuddy — credits left with cycle reset, reward credits, and plan
  name, from a pasted www.workbuddy.cn cookie (plus userAgent for non-
  Chrome sessions) or browser cookie import.
- New: OpenRouter and DeepSeek reuse the API key OpenCode already stores
  (`~/.local/share/opencode/opencode.db`), read-only, so connecting them
  in OpenCode is enough.
- New: OpenRouter's daily and monthly key caps carry their midnight-UTC
  reset, so they get a reset time, the pace mark, and a burndown.
- Kiro's fallback to `kiro-cli`'s `/usage` report runs only with
  `"cliReport": true`: it is a chat session the CLI may keep, and one
  every refresh is not something to start unasked.
- Security: a redirect no longer carries an API key or session cookie
  to another host. urllib copied every header onto the redirected
  request, so an expired session bounced to a sign-in page handed it the
  user's cookie. Redirects now keep credentials only on the same origin,
  never leave HTTPS, and plain HTTP goes only to loopback and
  local-network hosts.
- Security: every endpoint override (a `baseUrl` or `*_API_URL`) is
  checked by one rule — HTTPS, plain HTTP only to local hosts where the
  provider allows it, no user info — and a refused override is an
  error. Before, a refused Nous Portal override quietly sent the token to
  the default portal, and a few modules accepted user info or malformed
  ports.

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
