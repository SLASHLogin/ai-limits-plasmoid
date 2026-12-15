# Provider support

What each provider reads and shows, the JSON a source returns, and how
browser sessions are imported. Setup steps are in the
[README's how-to guides](../README.md#how-to-guides); files, commands, and
settings are in [`reference.md`](reference.md).

**Reference**

- [Native providers](#native-providers)
- [Provider modules](#provider-modules)
- [Official usage pages](#official-usage-pages)
- [Normalized source contract](#normalized-source-contract)

**How-to**

- [Import browser cookies](#import-browser-cookies)

**Explanation**

- [How Claude Code is read](#how-claude-code-is-read)
- [How Mistral Vibe is read](#how-mistral-vibe-is-read)

## Native providers

The helper collects these four best-effort, using the same local sign-ins as
the provider CLIs. It never prints or sends credentials to QML. A provider may
expose more than one window; Claude and Codex report a rolling five-hour
window plus a seven-day window where available.

| Provider | Automatic source | Values shown | Caveat |
| --- | --- | --- | --- |
| ChatGPT | `~/.codex/auth.json` / `$CODEX_HOME`, then CLIProxyAPI's `codex-*.json` OAuth copies, then `GET https://chatgpt.com/backend-api/wham/usage` | 5h, 7d, and Codex Spark windows when returned | This is a Codex client endpoint, not a stable public third-party API. |
| Claude Code | `~/.claude/.credentials.json` (or `$CLAUDE_CONFIG_DIR`), then `GET https://api.anthropic.com/api/oauth/usage` | 5h and 7d percentage remaining, plus per-model weekly windows and reset times | This is the endpoint behind Claude Code's own `/usage`, not a documented public API. Falls back to the status-line cache, labelled stale. |
| GitHub Copilot | `gh api copilot_internal/user`, using GitHub CLI's credential store | Premium-interaction remaining / entitlement and monthly reset | `copilot_internal/user` is used by current clients but is not documented as a public REST endpoint. |
| Mistral Vibe | Opt-in Cookie header in `providers.json`, then `GET https://admin.mistral.ai/subscription`, with the console's `billing.vibeUsage` route as fallback | Both monthly allowances a plan includes — API and Vibe Code — remaining / budget in EUR | The allowances answer a browser session only; the pasted cookie expires. |

## Provider modules

Every other provider is a module in `package/contents/tools/providers/`. A
module whose credential is not found gets no row at all, so only the
providers you set up appear. Credentials go in
`~/.config/limit-widget/providers.json` (keep it `0600`) under the provider's
id, or in the listed environment variable:

```json
{ "providers": { "openrouter": { "apiKey": "sk-or-…" } } }
```

`limit-widget-helper --list-providers` prints every supported provider with
its setup. A provider can be switched off with `"enabled": false`.

<!-- BEGIN provider-modules -->
| Provider | Sign-in | Values shown | Setup | Source |
| --- | --- | --- | --- | --- |
| [Abacus AI](https://apps.abacus.ai/chatllm/admin/compute-points-usage) | Browser session | Monthly compute credits | cookie in providers.json (Cookie header from apps.abacus.ai), or browser cookies | GET https://apps.abacus.ai/api/_getOrganizationComputePoints and POST /api/_getBillingInfo |
| [abliteration.ai](https://abliteration.ai) | API key | Prepaid credit balance (USD) and credits used | apiKey in providers.json, or ABLITERATION_API_KEY | GET https://api.abliteration.ai/v1/credits |
| [Aerostack](https://app.aerostack.dev) | API key | Monthly AI tokens against the account allowance | apiKey (account JWT) in providers.json, or AEROSTACK_TOKEN | GET https://api.aerostack.dev/api/billing/usage |
| [ai&](https://console.aiand.com) | API key | Organization spend over the last 30 days | apiKey in providers.json, or AIAND_API_KEY | GET https://api.aiand.com/logs?range=30days (paginated, costs summed) |
| [Aixy](https://aixy-gateway.com) | API key | Applicable key/user/team/project/org budgets (USD) with reset; 7-day key spend | apiKey in providers.json, or AIXY_API_KEY; optional baseUrl or AIXY_BASE_URL for a self-hosted gateway | GET https://api.aixy-gateway.com/v1/usage |
| [Alibaba](https://modelstudio.console.alibabacloud.com/ap-southeast-1/?tab=coding-plan#/efm/coding_plan) | Browser session | Coding Plan requests used in the 5-hour, weekly, and billing-month windows; plan name | cookie in providers.json (Model Studio / Bailian console), or ALIBABA_CODING_PLAN_COOKIE; fallback apiKey, or ALIBABA_CODING_PLAN_API_KEY / ALIBABA_QWEN_API_KEY / DASHSCOPE_API_KEY; region "international" (default) or "china" | POST /data/api.json queryCodingPlanInstanceInfoV2 on bailian-singapore-cs.alibabacloud.com (bailian-cs.console.aliyun.com for China) |
| [Alibaba Token Plan](https://modelstudio.console.alibabacloud.com/ap-southeast-1/?tab=plan#/efm/subscription/token-plan) | CLI | Team: credits used of the pool with the cycle reset; Personal: 5-hour, weekly, and monthly usage | region "intl" (default), "cn", "intl-personal", or "cn-personal"; the Bailian CLI `bl` (Team: bl auth login --open-api with read-only AK/SK; Personal: bl auth login --oauth), or cookie in providers.json / ALIBABA_TOKEN_PLAN_COOKIE; source "auto" (default), "cli", or "web" | bl token-plan list-seats / bl console call; or POST /data/api.json GetSubscriptionSummary (Team) and tokenplan/personal/api/v2/usage (Personal) on the Bailian console |
| [Amp](https://ampcode.com/settings/usage) | CLI | Tier agent dollars and orb hours, Amp Free, individual and workspace credits (USD) | the signed-in `amp` CLI, or apiKey in providers.json / AMP_API_KEY (an Amp access token), or an ampcode.com cookie (session) | `amp usage`, POST https://ampcode.com/api/internal?userDisplayBalanceInfo, or the ampcode.com/settings page |
| [Atlas Cloud](https://www.atlascloud.ai/console) | API key | Account balance (USD) | apiKey in providers.json, or ATLASCLOUD_API_KEY | GET https://api.atlascloud.ai/public/v1/balance |
| [Augment](https://app.augmentcode.com/account/subscription) | CLI | Credits used of the billing cycle's allowance, cycle end, plan | the signed-in `auggie` CLI (auggie login), or an app.augmentcode.com cookie in providers.json | `auggie account status`, or GET https://app.augmentcode.com/api/credits and /api/subscription |
| [Azure OpenAI](https://ai.azure.com) | API key | Deployment status and model; no quota is exposed | apiKey, endpoint (https://<resource>.openai.azure.com), deployment, optional apiVersion in providers.json, or AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT_NAME, AZURE_OPENAI_API_VERSION | POST <endpoint>/openai/deployments/<deployment>/chat/completions (a one-token validation request) |
| [Bedrock](https://console.aws.amazon.com/bedrock) | API key | Month-to-date Bedrock spend (against a budget when set), Claude tokens and requests over 14 days | accessKeyId + secretAccessKey (+ sessionToken), or profile, in providers.json; or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN, or AWS_PROFILE; region / AWS_REGION; optional budget (USD) or CODEXBAR_BEDROCK_BUDGET. Each Cost Explorer request costs $0.01; spend is cached for 6h | POST https://ce.us-east-1.amazonaws.com GetCostAndUsage; CloudWatch GetMetricData (AWS/Bedrock) |
| [Bifrost](https://docs.getbifrost.ai/features/governance/virtual-keys) | API key | Virtual-key budgets (USD) and token/request rate limits | apiKey (virtual key) and baseUrl in providers.json, or BIFROST_API_KEY and BIFROST_BASE_URL | GET {baseUrl}/api/governance/virtual-keys/quota |
| [Charm Hyper](https://hyper.charm.land/) | API key | Hypercredit balance | apiKey in providers.json, or HYPER_API_KEY; or cookie (a hyper.charm.land Cookie header), or browser cookies | GET https://hyper.charm.land/ (team dashboard, session) or /v1/credits (API key) |
| [Chatbox AI](https://chatboxai.app) | API key | Plan quota with reset, reward credits, top-up credits, image generations (counts) | apiKey (License Key) in providers.json, or CHATBOX_LICENSE_KEY | GET https://api.chatboxai.app/api/license/detail/realtime |
| [Chutes](https://chutes.ai) | API key | Rolling 4h quota and monthly subscription quota (or pay-as-you-go chute quotas) | apiKey in providers.json, or CHUTES_API_KEY; optional baseUrl or CHUTES_API_URL (HTTPS) | GET https://api.chutes.ai/users/me/subscription_usage, then /users/me/quotas and /users/me/quota_usage/{chute_id} when a window is missing |
| [Claude Platform](https://platform.claude.com/settings/billing) | Browser session | API credit balance, subscription and purchased credit grants, spend this month | cookie in providers.json (a platform.claude.com Cookie header with sessionKey), or browser cookies | GET https://platform.claude.com/api/organizations, /api/organizations/{id}/prepaid/credits and /current_spend |
| [ClawRouter](https://clawrouter.openclaw.ai) | API key | Monthly policy budget (USD) with reset; requests and spend | apiKey in providers.json, or CLAWROUTER_API_KEY; optional baseUrl (HTTPS) or CLAWROUTER_BASE_URL | GET https://clawrouter.openclaw.ai/v1/usage |
| [ClinePass](https://app.cline.bot/dashboard/subscription?personal=true) | API key | 5-hour, weekly, and monthly subscription limits (percent used) | apiKey in providers.json, or CLINE_API_KEY / CLINEPASS_API_KEY, or sign in with `cline auth` (~/.cline/data/settings/providers.json) | GET https://api.cline.bot/api/v1/users/me/plan/usage-limits |
| [Codebuff](https://www.codebuff.com/usage) | API key | Credit quota with its reset, weekly rate limit (CLI login), plan tier | apiKey in providers.json, or CODEBUFF_API_KEY, or `codebuff login` (~/.config/manicode/credentials.json) | POST https://www.codebuff.com/api/v1/usage and GET /api/user/subscription |
| [CodeRabbit](https://app.coderabbit.ai) | CLI | Reviews this billing period and the period reset date (no quota) | coderabbit CLI on PATH (or cliPath / CODERABBIT_CLI_PATH), signed in with coderabbit auth login | coderabbit usage |
| [Command Code](https://commandcode.ai/settings/billing) | Browser session | 5-hour and weekly limits (percent), monthly credits (USD), purchased credits | apiKey in providers.json or COMMAND_CODE_API_KEY; or cookie (Cookie header, cURL capture, or the session-token value) or browser cookies. source: "web" prefers the cookie | GET https://api.commandcode.ai/alpha/billing/credits (API key) or /internal/billing/credits (session), plus /billing/subscriptions |
| [Cosmic AI](https://app.cosmicjs.com) | API key | Project AI input and output tokens against the plan allowance | apiKey (Personal Access Token) and projectId in providers.json, or COSMIC_TOKEN and COSMIC_PROJECT_ID | GET https://dapi.cosmicjs.com/v3/projects/usage?project_id=… |
| [Deepgram](https://console.deepgram.com/project/) | API key | Requests and audio hours across the reported usage period | apiKey in providers.json, or DEEPGRAM_API_KEY (needs usage:read); optional projectId (DEEPGRAM_PROJECT_ID) and apiUrl (DEEPGRAM_API_URL, HTTPS) | GET https://api.deepgram.com/v1/projects and /v1/projects/<id>/usage/breakdown |
| [DeepInfra](https://deepinfra.com/dash/billing) | API key | Prepaid balance (USD), billing-cycle spend against the spending limit, month's spend | apiKey in providers.json, or DEEPINFRA_API_KEY / DEEPINFRA_TOKEN | GET https://api.deepinfra.com/payment/checklist?compute_owed=true and /payment/usage?from=current |
| [DeepSeek](https://platform.deepseek.com/usage) | API key | Prepaid credit balance (USD or CNY) | apiKey in providers.json, or DEEPSEEK_API_KEY / DEEPSEEK_KEY, or the key OpenCode stores; without a key, platformToken (the platform.deepseek.com userToken), or DEEPSEEK_PLATFORM_TOKEN / DEEPSEEK_USER_TOKEN | GET https://api.deepseek.com/user/balance, or https://platform.deepseek.com/api/v0/users/get_user_summary |
| [Devin](https://app.devin.ai) | Browser session | Daily and weekly quota (percent used), extra usage balance (USD), plan | bearerToken + organization in providers.json (the Authorization and x-cog-org-id of a billing/quota/usage request), or DEVIN_BEARER_TOKEN / DEVIN_AUTHORIZATION and DEVIN_ORGANIZATION / DEVIN_ORG | GET https://app.devin.ai/api/<organization>/billing/quota/usage |
| [DevPass](https://llmgateway.io/dashboard) | API key | Plan cycle credits and premium 7d allowance (USD); key spending limit | apiKey in providers.json, or DEVPASS_API_KEY | GET https://api.llmgateway.io/v1/key |
| [Doubao](https://console.volcengine.com/ark/region:ark+cn-beijing/openManagement?LLM=%7B%7D&advancedActiveKey=subscribe) | CLI | Coding Plan 5h / weekly / monthly, Agent Plan and team windows; Ark key: request limit | arkcli auth login (ARKCLI_PATH to locate it); or apiKey = Volcengine access key ID (AKLT…) plus secretKey, or VOLCENGINE_ACCESS_KEY_ID / VOLCENGINE_SECRET_ACCESS_KEY; or apiKey = Ark API key, or ARK_API_KEY / VOLCENGINE_API_KEY / DOUBAO_API_KEY (arkApiKey next to an access key pair); optional region (default cn-beijing) | arkcli usage plan --format json; signed POST https://open.volcengineapi.com/?Action=GetCodingPlanUsage and GetAFPUsage; Ark key: one-token POST /api/coding/v3/chat/completions rate-limit headers |
| [Droid](https://app.factory.ai/settings/billing) | API key | 5-hour, weekly, and monthly token limits (and Core pools), extra usage balance (USD); or Standard and Premium token usage on legacy plans | apiKey in providers.json, or FACTORY_API_KEY, or FACTORY_API_KEY in ~/.factory/.env; or an app.factory.ai cookie (wos-session / access-token) | GET https://api.factory.ai/api/app/auth/me, /api/billing/limits, and /api/organization/subscription/usage |
| [ElevenLabs](https://elevenlabs.io/app/subscription) | API key | Character credits this period, voice slots, professional voice slots | apiKey in providers.json, or ELEVENLABS_API_KEY / XI_API_KEY (needs user_read); optional baseUrl or ELEVENLABS_API_URL (HTTPS) | GET https://api.elevenlabs.io/v1/user/subscription |
| [Exa](https://dashboard.exa.ai/api-keys) | API key | Month-to-date spend of the selected API key (USD) | apiKey (a Team Management service key) and apiKeyId (the watched key's ID) in providers.json, or EXA_SERVICE_KEY and EXA_API_KEY_ID | GET https://admin-api.exa.ai/team-management/api-keys/<id>/usage |
| [fal](https://fal.ai/dashboard/billing) | API key | Credit balance | apiKey in providers.json, or FAL_KEY (needs billing:usage:read) | GET https://api.fal.ai/v1/account/billing?expand=credits |
| [Fireworks](https://app.fireworks.ai) | API key | Rated spend over the last 30 days | apiKey in providers.json, or FIREWORKS_API_KEY; optional accountId (FIREWORKS_ACCOUNT_SLUG) when the key sees several accounts | GET https://api.fireworks.ai/v1/accounts and /v1/accounts/<id>/billing/summary |
| [FLORA](https://app.flora.ai) | API key | Available workspace balance and spend this month | apiKey (with billing permission) and workspaceId (ws_…) in providers.json, or FLORA_API_KEY and FLORA_WORKSPACE_ID | GET https://app.flora.ai/api/v1/workspaces/{id}/usage |
| [Future AGI](https://app.futureagi.com) | API key | AI credits and gateway requests against the free allowances, per billing period | apiKey and secretKey in providers.json, or FI_API_KEY and FI_SECRET_KEY | GET https://api.futureagi.com/usage/v2/usage-overview/ |
| [Gemini](https://gemini.google.com) | OAuth login | Daily quota (percent used) for Pro, Flash, and Flash Lite models; plan | sign in to Gemini CLI with Google (~/.gemini/oauth_creds.json); token refresh uses the installed CLI's OAuth client, or GEMINI_OAUTH_CLIENT_ID / GEMINI_OAUTH_CLIENT_SECRET / GEMINI_OAUTH2_JS_PATH | POST https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist and :retrieveUserQuota |
| [GitKraken AI](https://gitkraken.dev/account#ai-usage) | API key | Weekly AI credits, personal and the organization's shared pool | apiKey (session access token from gitkraken.dev) and optional orgId in providers.json, or GITKRAKEN_API_TOKEN and GITKRAKEN_ORG_ID | GET https://api.gitkraken.dev/v1/ai-tasks/usage |
| [Google AI Ultra](https://aistudio.google.com/docs/google-ai-plan-in-other-apps) | CLI | Monthly coding-agent allowance used, with its reset | Hermes Agent with its Google plugin, signed in to Google AI Ultra (hermes on PATH, cliPath in providers.json, or HERMES_CLI_PATH) | hermes usage --provider google-ai-ultra --json |
| [Google Developer](https://me.developers.google.com/benefits) | Browser session | Monthly Gen AI & Cloud credit left of the grant, with its expiry | cookie in providers.json (a Cookie header from a signed-in me.developers.google.com request), or browser cookies | GET https://me.developers.google.com/benefits, then POST /_/GoogleDeveloperProfile/data/batchexecute (rpc Ro0AYc) |
| [Grok](https://grok.com/?_s=usage) | OAuth login | SuperGrok credit usage (weekly or monthly) with reset, prepaid balance (USD), plan | `grok login` (~/.grok/auth.json, or $GROK_HOME/auth.json); or token in providers.json, or GROK_OAUTH_TOKEN | GET https://cli-chat-proxy.grok.com/v1/billing?format=credits and /v1/settings; `grok usage --json` fallback |
| [Grok Build](https://cursor.com/dashboard?tab=usage) | Browser session | Monthly Total / Cursor / Third Party plan usage or legacy request quota, Grok Bot weekly allowance, on-demand spend cap (USD) | Signed-in Cursor app or cursor-agent login (read automatically), or cookie (a cursor.com Cookie header) in providers.json | GET https://cursor.com/api/usage-summary, /api/usage, /api/dashboard/v2/usage-status; POST /api/dashboard/get-sand-usage-status |
| [Groq](https://console.groq.com/dashboard/usage) | Browser session | Spend over the last 30 days (USD); Enterprise: requests and tokens per minute | cookie in providers.json (Cookie header with stytch_session), GROQ_SESSION_TOKEN or GROQ_SESSION_JWT, or browser cookies; Enterprise: apiKey or GROQ_API_KEY. source: "web" or "api" pins one | Stytch session refresh, then GET https://api.groq.com/platform/v1/organizations/{org}/activity; or GET https://api.groq.com/v1/metrics/prometheus/api/v1/query |
| [Helmcode](https://cloud.helmcode.com/dashboard) | Browser session | Plan credits, or per-model token quotas; Cloud prepaid balance | cookie in providers.json (dashboard Cookie header) with region "helmcode" (default) or "nanBuilders", or browser cookies (Cloud first, then NaN) | GET https://cloud-api.helmcode.com/api/usage/credits, /api/usage/quota, /api/billing (or cloud-api.nan.builders) |
| [Higgsfield](https://higgsfield.ai/me/settings) | CLI | Plan credits left in the selected workspace | higgsfield auth login, then higgsfield workspace set <id> (reads ~/.config/higgsfield); workspaceId in providers.json or HIGGSFIELD_WORKSPACE_ID overrides the workspace | GET https://fnf-api-gw.higgsfield.ai/fnf/developer/v2alpha/account/balance |
| [Hugging Face](https://huggingface.co/settings/billing) | API key | Inference Providers charges this month (USD, against the spending limit if set), ZeroGPU quota, prepaid credits | apiKey in providers.json, HF_TOKEN / HUGGING_FACE_HUB_TOKEN, or the token `hf auth login` saved (~/.cache/huggingface/token); a fine-grained token needs Billing read. Optional huggingface.co cookie for the prepaid credit balance | GET https://huggingface.co/api/settings/billing/usage-v2 and /api/spaces/zero-gpu/quota; /settings/billing with a session cookie for credits |
| [IBM Bob](https://bob.ibm.com) | API key | Monthly Bobcoins used against the team budgets | apiKey in providers.json, or BOBSHELL_API_KEY | GET https://api.us-east.bob.ibm.com/admin/v1/profile and the regional /admin/v1/teams/{team}/users/{user} |
| [JetBrains AI](https://account.jetbrains.com/licenses) | Local files | Monthly AI credits used of the tariff allowance, next refill, remaining top-up credits | automatic: a JetBrains IDE with AI Assistant (options/AIAssistantQuotaManager2.xml under ~/.config/JetBrains); optional ideBasePath in providers.json to pick one IDE | AIAssistantQuotaManager2.xml and the IDE's idea.log |
| [Kilo](https://app.kilo.ai/usage) | API key | Credit balance against the credits bought (USD), Kilo Pass allowance with its renewal, plan | apiKey in providers.json, or KILO_API_KEY, or `kilo auth login` (~/.local/share/kilo/auth.json); optional organizationId | GET https://app.kilo.ai/api/trpc/user.getCreditBlocks,kiloPass.getState,user.getAutoTopUpPaymentMethod (tRPC batch) |
| [Kimi Code](https://www.kimi.com/code/console) | API key | 5h rate limit, 7d request quota, monthly total usage pool, Code 7d share; plan name | apiKey in providers.json, or KIMI_CODE_API_KEY; else a fresh Kimi Code CLI login (~/.kimi-code, KIMI_CODE_HOME); else cookie (kimi-auth token or Cookie header), KIMI_AUTH_TOKEN, or browser cookies; region "china" (default, kimi.com) or "international" (kimi.ai) | GET https://api.kimi.com/coding/v1/usages; web: POST https://www.kimi.com/apiv2/kimi.gateway.billing.v1.BillingService/GetUsages and MembershipService/GetSubscriptionStats |
| [Kiro](https://app.kiro.dev/account/usage) | CLI | Monthly plan credits, overage credits against the overage cap, bonus credits, plan | `kiro-cli login` (reads ~/.local/share/kiro-cli/data.sqlite3, or KIRO_DATA_DIR); cliReport: true allows the /usage chat report as a fallback | POST GetUsageLimits on codewhisperer.us-east-1.amazonaws.com (or q.eu-central-1), else, opted in, `kiro-cli chat --no-interactive /usage --v2` |
| [Langdock](https://app.langdock.com/settings/account/usage) | Browser session | 5-hour and weekly included usage (percent) | cookie in providers.json (app.langdock.com Cookie header with auth_token), or browser cookies | GET https://app.langdock.com/api/trpc/usageSettings.getPersonalUsage |
| [Linkup](https://app.linkup.so/organization/billing) | API key | Credit balance (USD) | apiKey in providers.json, or LINKUP_API_KEY | GET https://api.linkup.so/v1/credits/balance |
| [LiteLLM](https://docs.litellm.ai/docs/proxy/users) | API key | Personal and team budgets (USD) with reset; month-to-date spend | apiKey and baseUrl in providers.json, or LITELLM_API_KEY and LITELLM_BASE_URL | GET {baseUrl}/key/info, /user/info, /team/info; spend report fallback |
| [LithosAI](https://console.lithosai.cloud) | Browser session | Prepaid balance (USD) and spend this month (UTC) | cookie in providers.json (a console.lithosai.cloud Cookie header with __Host-console_session and __Host-console_csrf), or browser cookies | GET https://console.lithosai.cloud/api/me, /api/billing and /api/billing/spend |
| [LLM Proxy](https://github.com/Mirrowel/LLM-API-Key-Proxy) | API key | Lowest remaining quota group (%) with reset; requests and approx. spend | apiKey and baseUrl in providers.json, or LLM_PROXY_API_KEY and LLM_PROXY_BASE_URL | GET {baseUrl}/v1/quota-stats |
| [llmman](https://github.com/llmmanorg/llmman) | Local files | Model memory used by loaded models (%); loaded model count and size | llmman on PATH, or baseUrl in providers.json (or LLMMAN_HOST); default http://127.0.0.1:17434; apiKey or LLMMAN_API_KEY if the daemon requires keys | GET {daemon}/llmman/node |
| [LongCat](https://longcat.chat/platform/usage) | Browser session | Token pack used/total and pending fuel packs with nearest expiry | cookie in providers.json (longcat.chat Cookie header), or LONGCAT_MANUAL_COOKIE, or browser cookie import | longcat.chat /api/v1/user-current, token-packs/summary, tokenUsage, pending-fuel-packages |
| [Manus](https://manus.im/app) | Browser session | Refresh credits, monthly credits and the credit balance | cookie (Cookie header with session_id, or its value) or sessionToken in providers.json, MANUS_SESSION_TOKEN or MANUS_COOKIE, or browser cookies | POST https://api.manus.im/user.v1.UserService/GetAvailableCredits |
| [Meshy](https://www.meshy.ai/settings/subscription) | API key | Spendable credit balance | apiKey in providers.json, or MESHY_API_KEY | GET https://api.meshy.ai/openapi/v2/balance |
| [MiniMax](https://platform.minimax.io/user-center/payment/coding-plan?cycle_type=3) | API key | Prompt windows (5h, weekly, per-service daily), plan name, points balance | apiKey (Coding Plan sk-cp- key) in providers.json, or MINIMAX_CODING_API_KEY / MINIMAX_API_KEY; or cookie (platform.minimax.io Cookie header or "Copy as cURL"), or MINIMAX_COOKIE / MINIMAX_COOKIE_HEADER; optional groupId; region "global" (default) or "cn" | GET https://api.minimax.io/v1/token_plan/remains (key), or the Coding Plan page and /v1/api/openplatform/coding_plan/remains (cookie); minimaxi.com / minimax.cn hosts for China |
| [Moonshot](https://platform.moonshot.ai/console/account) | API key | Available balance (USD, or CNY in China); cash deficit when negative | apiKey in providers.json, or MOONSHOT_API_KEY / MOONSHOT_KEY; region "international" (default) or "china", or MOONSHOT_REGION | GET https://api.moonshot.ai/v1/users/me/balance (api.moonshot.cn for China) |
| [Morse](https://console.trymorse.ai/keys) | API key | Key spend limit (USD) or the account's prepaid balance | apiKey in providers.json, or MORSE_API_KEY | GET https://inference.trymorse.ai/v1/key |
| [Munito](https://console.munito.ai) | API key | Spend today and this month against the organization's spend limits (USD) | apiKey (Admin API key with Read account data) in providers.json, or MUNITO_API_KEY / MUNITO_ADMIN_KEY | GET https://api.munito.ai/admin/v1/limits (and /organization for the tier) |
| [Muse](https://muse.ai) | Browser session | Weekly token allowance used (%), top-up tokens used (%) | cookie in providers.json (a Cookie header from a signed-in muse.ai request), or browser cookies | POST https://muse.ai/ (Next.js server action fetchSubscriptionAction, discovered from the page's chunks) |
| [Muse Code](https://dev.meta.ai) | CLI | 5-hour and weekly subscription windows | `TBH_CREDENTIAL_BACKEND=file muse login` (reads ~/.config/muse/auth.json or MUSE_AUTH_PATH), or accessToken (the dca: token) in providers.json; optional teamId plus a dev.meta.ai cookie for the team quota when the login omits it | POST https://api.meta.ai/muse-code/key; optional dev.meta.ai team subscription-quota |
| [Neuralwatt](https://portal.neuralwatt.com/dashboard) | API key | Subscription kWh allowance, key spending allowance, prepaid credit balance (USD), month's spend | apiKey in providers.json, or NEURALWATT_API_KEY; optional baseUrl or NEURALWATT_API_URL (HTTPS) | GET https://api.neuralwatt.com/v1/quota |
| [Notion AI](https://www.notion.so/settings/ai) | Browser session | Standard and Select monthly AI credits (or rolling and monthly windows), Notion Credits balance | cookie in providers.json (token_v2 value, Cookie header, or cURL capture), optional workspaceId, or browser cookies | POST https://app.notion.com/api/v3/getSpaces and /getCreditRateLimitStatus |
| [Nous Portal](https://portal.nousresearch.com/usage) | OAuth login | Daily, weekly, and monthly usage windows (or the legacy monthly credit grant), large-model allowance, top-up and total usable credits | Sign in with `hermes auth add nous` (reads ~/.hermes/auth.json, or $HERMES_HOME/auth.json); or accessToken in providers.json / NOUS_PORTAL_ACCESS_TOKEN | GET https://portal.nousresearch.com/api/oauth/account |
| [Ollama](https://ollama.com/settings) | API key | Monthly included credits (or legacy 5h/7d meters) and purchased credit balance | apiKey in providers.json, or OLLAMA_API_KEY; or an ollama.com cookie (pasted or browser import) | GET https://ollama.com/api/balance (API key), or the https://ollama.com/settings page (cookie) |
| [OpenAI](https://platform.openai.com/usage) | API key | Month-to-date organization spend (USD); legacy keys: API credit grants | apiKey (an Admin key, sk-admin-…) in providers.json, or OPENAI_ADMIN_KEY / OPENAI_API_KEY; optional projectId (OPENAI_PROJECT_ID) and organizationId (OPENAI_ORGANIZATION_ID) | GET https://api.openai.com/v1/organization/costs; fallback GET /v1/dashboard/billing/credit_grants |
| [OpenCode](https://opencode.ai/auth) | Browser session | 5h and weekly quota; pay-as-you-go workspaces show spend and the Zen balance | cookie (opencode.ai Cookie header with auth or __Host-console_session) in providers.json, or browser cookies; optional workspaceId or CODEXBAR_OPENCODE_WORKSPACE_ID | GET https://opencode.ai/console/api/go/status (Console), else the legacy /_server functions |
| [OpenCode Go](https://opencode.ai/auth) | API key | 5h, weekly and monthly quota; Zen prepaid balance with a browser session | apiKey in providers.json, or OPENCODE_API_KEY; else the OpenCode CLI login (~/.local/share/opencode/opencode.db or auth.json); else cookie (opencode.ai) in providers.json or browser cookies, optional workspaceId or CODEXBAR_OPENCODEGO_WORKSPACE_ID | GET https://opencode.ai/zen/go/v1/usage, or the Console's /console/api/go/status with a session cookie |
| [OpenDesign](https://open-design.ai/cloud/dashboard) | Browser session | Five-hour and weekly subscription credit windows | cookie in providers.json (the Cookie header of the website's quota request to amr-api.open-design.ai, with __Secure-better-auth.session_token), or browser cookies | GET https://amr-api.open-design.ai/api/v1/workspaces/current and /{workspaceId}/billing/coding-plan-usage |
| [OpenRouter](https://openrouter.ai/settings/credits) | API key | Key spending cap (USD) and account credit balance | apiKey in providers.json, or OPENROUTER_API_KEY, or the key OpenCode stores | GET https://openrouter.ai/api/v1/key and /api/v1/credits |
| [Parallel](https://platform.parallel.ai) | Browser session | Prepaid credit balance (USD) and pending debit | cookie in providers.json (a Cookie header from a signed-in platform.parallel.ai request), or browser cookies | POST https://platform.parallel.ai/api/rpc/billing/payments/refresh-balance |
| [Perplexity](https://www.perplexity.ai/account/usage) | Browser session | Recurring, bonus, purchased and organization credits; API Console balances (USD) | cookie (Cookie header or the session-token value) or sessionToken in providers.json, PERPLEXITY_COOKIE or PERPLEXITY_SESSION_TOKEN, or browser cookies; consoleCookie for API Console balances | GET https://www.perplexity.ai/rest/billing/credits; console.perplexity.ai/rest/pplx-api/v2/groups for API-only accounts |
| [Poe](https://poe.com/api/keys) | API key | Point balance | apiKey in providers.json, or POE_API_KEY | GET https://api.poe.com/usage/current_balance |
| [Qoder](https://qoder.com/account/usage) | Browser session | Big-model credits; Teams organization balance | cookie in providers.json (Cookie header, or a cURL capture whose URL picks qoder.com.cn), region: "cn" for qoder.com.cn, or browser cookies | GET https://qoder.com/api/v2/me/usages/big_model_credits (or qoder.com.cn), plus /sash/api/v2/me/usage for Teams |
| [Qwen Cloud](https://home.qwencloud.com/billing/subscription/token-plan-individual) | Browser session | Team: credits used of the pool with the cycle reset; Individual: 5-hour, weekly, and monthly usage | cookie in providers.json (from home.qwencloud.com), or QWEN_CLOUD_COOKIE | POST https://home.qwencloud.com/data/api.json GetSeatSubscriptionSummary (Team), https://cs-data.qwencloud.com/data/api.json tokenplan/personal/api/v2/usage (Individual) |
| [Raycast](https://www.raycast.com/settings) | Browser session | Monthly AI credits left, with the renewal date | cookie in providers.json (a Cookie header with __raycast_session from www.raycast.com), or browser cookies | GET https://www.raycast.com/frontend_api/current_user/ai_credits |
| [Replicate](https://replicate.com/account/billing) | Browser session | Spend this month (USD) and prepaid credit balance | cookie in providers.json (a Cookie header with sessionid from replicate.com/account/billing), or browser cookies | GET https://replicate.com/account/billing, then /api/{users\|organizations}/{name}/invoices and /unused-credit |
| [Sail Research](https://www.sailresearch.com) | API key | Organization credit balance (USD) and spend over the last 30 days | apiKey in providers.json, or SAIL_API_KEY | GET https://api.sailresearch.com/v2/usage/summary?range=30d |
| [Sakana AI](https://console.sakana.ai/billing) | Browser session | 5-hour and weekly quota (percent), pay-as-you-go credit balance (USD) | cookie in providers.json (Cookie header from console.sakana.ai/billing), or SAKANA_COOKIE | GET https://console.sakana.ai/billing (HTML) and ?tab=payAsYouGo |
| [SiliconFlow](https://cloud.siliconflow.cn/me/expensebill) | Browser session | Account balance (CNY in China, USD International) | region "cn" (default): cookie in providers.json from a signed-in cloud.siliconflow.cn request, or browser cookie import. region "international": apiKey in providers.json, or SILICONFLOW_API_KEY. SILICONFLOW_BASE_URL also selects the region | cloud.siliconflow.cn /me/expensebill + walletd-server profile/peek (China); GET https://api.siliconflow.com/v1/user/info (International) |
| [Sofya](https://sofya.co) | API key | Available, plan, and purchased credits | apiKey in providers.json, or SOFYA_API_KEY | GET https://sofya.co/v1/auth/me |
| [Soniox](https://console.soniox.com) | API key | Monthly spend against the organization budget (USD) and prepaid balance | apiKey (an Organization API key with Balance and spend, Usage and limits) in providers.json, or SONIOX_ORG_API_KEY | GET https://api.soniox.com/v1/organization/balance and /v1/organization/usage/monthly |
| [StepFun](https://platform.stepfun.com/plan-usage) | Browser session | 5h and 7d Step Plan rate limits, or the credit balance on credit plans; plan name | token (Oasis-Token value or Cookie header) in providers.json, or username + password; env STEPFUN_TOKEN, or STEPFUN_USERNAME + STEPFUN_PASSWORD | POST https://platform.stepfun.com/api/step.openapi.devcenter.Dashboard/QueryStepPlanRateLimit and GetStepPlanStatus |
| [sub2api](https://github.com/Wei-Shaw/sub2api) | API key | Key quota and 5h/1d/7d rate limits, or subscription day/week/month limits (USD); wallet balance | apiKey and baseUrl in providers.json, or SUB2API_API_KEY and SUB2API_BASE_URL | GET {baseUrl}/v1/usage |
| [Synthetic](https://synthetic.new) | API key | Weekly plan quota (or legacy 5h and weekly lanes) and hourly search quota | apiKey in providers.json, or SYNTHETIC_API_KEY | GET https://api.synthetic.new/v2/quotas |
| [T3 Chat](https://t3.chat/settings/customization) | Browser session | 4-hour base usage and monthly overage (percent) | cookie in providers.json (Cookie header or a cURL capture of getCustomerData), or browser cookies | GET https://t3.chat/api/trpc/getCustomerData |
| [Tavily](https://app.tavily.com) | API key | Account plan credits, API key credits, pay-as-you-go credits used | apiKey in providers.json, or TAVILY_API_KEY | GET https://api.tavily.com/usage |
| [TinyApi](https://tinyapi.rest/dashboard) | Browser session | Available credits | cookie in providers.json (a tinyapi.rest Cookie header with __Secure-authjs.session-token), or browser cookies | GET https://tinyapi.rest/api/user/credits |
| [Trae CN](https://www.trae.cn/dashboard#usage) | Browser session | Credits used of the total across all credit packs, with plan name | cookie in providers.json (Cookie header from an api.trae.cn dashboard request), or browser cookie import | POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken, then /trae/api/v2/pay/user_current_entitlement_list |
| [Tripo](https://developers.tripo3d.ai/en/billing) | API key | Available credits, reserved credits | apiKey in providers.json, or TRIPO_API_KEY | GET https://openapi.tripo3d.ai/v3/account/balance |
| [TrustedRouter](https://trustedrouter.com/console/api-keys) | API key | Key spending limit (USD); monthly spend | apiKey in providers.json, or TRUSTEDROUTER_API_KEY | GET https://api.trustedrouter.com/v1/key |
| [TypeSafe](https://console.typesafe.ai/billing) | Browser session | Credit balance (USD) and spend this billing cycle | cookie in providers.json (the Cookie header of the /api/billing/overview request on console.typesafe.ai/billing), or browser cookies | GET https://console.typesafe.ai/api/billing/overview |
| [v0](https://v0.app/settings/billing) | API key | Billing-cycle balance or allowance, API rate limit, on-demand balance | apiKey in providers.json, or V0_API_KEY; optional scope (a project ID or slug, V0_SCOPE) | GET https://api.v0.dev/v1/user/billing and /v1/rate-limits |
| [Venice](https://venice.ai/settings/api) | API key | DIEM epoch allocation, DIEM and USD balances | apiKey in providers.json, or VENICE_API_KEY / VENICE_KEY | GET https://api.venice.ai/api/v1/billing/balance, or /api/v1/api_keys/rate_limits for non-admin keys |
| [Vercel AI Gateway](https://vercel.com/dashboard/ai-gateway) | API key | Team credit balance (USD), or personal budget (USD) with reset | apiKey in providers.json, or AI_GATEWAY_API_KEY; for a personal budget, accessToken and teamId (VERCEL_ACCESS_TOKEN, VERCEL_TEAM_ID) | GET https://ai-gateway.vercel.sh/v1/credits, or api.vercel.com /v2/user and /ai-gateway/budgets/list |
| [Vertex AI](https://console.cloud.google.com/vertex-ai) | OAuth login | Highest Vertex AI quota usage in the project over the last 24 hours | gcloud auth application-default login and gcloud config set project PROJECT_ID; projectId in providers.json, or GOOGLE_CLOUD_PROJECT, overrides the project | Cloud Monitoring timeSeries for serviceruntime.googleapis.com/quota/allocation/usage and quota/limit (aiplatform.googleapis.com consumer_quota) |
| [Warp](https://app.warp.dev/settings/billing) | API key | Monthly credits used of the plan limit, and add-on credits remaining | apiKey in providers.json (Warp → Settings → Platform → API Keys), or WARP_API_KEY / WARP_TOKEN | POST https://app.warp.dev/graphql/v2?op=GetRequestLimitInfo |
| [Wayfinder](https://github.com/itsthelore/wayfinder-router) | Local files | Gateway health, 30-day requests and savings vs the dearest route (detail only; no quota) | wayfinder-router on PATH, or baseUrl in providers.json (or WAYFINDER_GATEWAY_URL); default http://127.0.0.1:8088 | GET {gateway}/healthz, /router/models, /v1/savings?period=30d |
| [Windsurf](https://windsurf.com/subscription/usage) | Local files | Daily and weekly quota (percent used); cached message and flow-action counts on older plans; plan | Windsurf's own cache (~/.config/Windsurf/User/globalStorage/state.vscdb), or session in providers.json: the JSON bundle of devin_session_token, devin_auth1_token, devin_account_id, devin_primary_org_id from windsurf.com's localStorage | POST https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/GetPlanStatus, or windsurf.settings.cachedPlanInfo in state.vscdb |
| [WorkBuddy](https://www.workbuddy.cn/profile/plans-usage) | Browser session | Credits left of the cycle allowance with reset, reward credits, plan name | cookie in providers.json (Cookie header from www.workbuddy.cn/profile/plans-usage) and, for a non-Chrome session, userAgent from the same request; or browser cookie import | POST https://www.workbuddy.cn/billing/meter/get-user-resource-summary, plus the paid/free package listings for the cycle end |
| [X API](https://console.x.com) | Browser session | Prepaid API credit balance (USD) | cookie in providers.json (console.x.com Cookie header with auth_token and ct0), or browser cookies | GET https://console.x.com/api/me and /api/accounts/{id}/credits |
| [xAI](https://console.x.ai) | API key | Prepaid credit (posted and live estimate, USD) and 30-day spend | apiKey (a Management API key) and teamId in providers.json, or XAI_MANAGEMENT_API_KEY and XAI_TEAM_ID | GET https://management-api.x.ai/v1/billing/teams/<team>/prepaid/balance, /postpaid/invoice/preview, and POST /usage |
| [Xiaomi MiMo](https://mimo.mi.com/platform/console/balance) | API key | Token Plan credits used of the period's allowance; console balance; plan name | apiKey (Token Plan tp- key) in providers.json, or MIMO_API_KEY; region "cn" (default) or "sgp", or MIMO_TOKEN_PLAN_REGION; else cookie (mimo-mi-st_serviceToken and userId) or browser cookies; local fallback ~/.codexbar/mimo-local-usage.json (MIMO_LOCAL_USAGE_PATH) | GET https://token-plan-{cn\|sgp}.xiaomimimo.com/v1/platform/token_plan; web: GET https://mimo.mi.com/api/v1/balance, tokenPlan/detail, tokenPlan/usage |
| [xKiro](https://docs.xkiro.com/api/usage/) | API key | Daily free-token allowance with 00:00 UTC reset; wallet balance (USD) | apiKey in providers.json, or XKIRO_API_KEY | GET https://api.xkiro.com/v1/usage |
| [z.ai](https://z.ai/manage-apikey/coding-plan/personal/my-plan) | API key | Coding Plan 5h and weekly token/credit windows, MCP allowance, CN prepaid balance (CNY) | apiKey in providers.json, or Z_AI_API_KEY; region "global" (default) or "bigmodel-cn". BigModel CN also reads BIGMODEL_API_KEY / ZHIPU_API_KEY / ZHIPUAI_API_KEY / GLM_API_KEY and ~/.config/bigmodel/api_key. Team: usageScope "team" with organizationId and projectId | GET https://api.z.ai/api/monitor/usage/quota/limit (open.bigmodel.cn for BigModel CN), plus www.bigmodel.cn account report for the CN balance |
| [Zed](https://zed.dev/account) | OAuth login | Edit predictions used of the plan's limit, token spend against its limit (browser session), plan | Zed editor sign-in (Secret Service, read with secret-tool), or userId + accessToken in providers.json; or a zed.dev cookie (zed.session) for token spend | GET https://cloud.zed.dev/client/users/me (editor) or /frontend/billing/usage (browser session) |
| [ZenMux](https://zenmux.ai/platform/management) | API key | Rolling 5h and 7d quotas (%) with reset; PAYG balance (USD) | apiKey (Management API key) in providers.json, or ZENMUX_MANAGEMENT_API_KEY | GET https://zenmux.ai/api/v1/management/subscription/detail and /payg/balance |
| [ZoomMate](https://zoommate.zoom.us/#/?settings=credit-usage) | Browser session | Credits used against the budget cap | cookie in providers.json (Zoom Cookie header, or a cURL capture of the credits/status request), or browser cookies | GET https://ai.zoom.us/ai-computer/api/v1/login/ (token mint), then /credits/status |
<!-- END provider-modules -->

## Official usage pages

Each popup row's Usage button opens the provider's own page. For the native
providers:

- [ChatGPT usage](https://chatgpt.com/settings/usage)
- [Claude usage](https://claude.ai/settings/usage)
- [Copilot usage limits](https://docs.github.com/en/copilot/concepts/usage-limits)
- [Mistral subscriptions and billing](https://admin.mistral.ai/subscriptions)

## Normalized source contract

A custom source in `providers.json` (`"command": [...]`) may print one JSON
object:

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

### Source fields

Top level:

| Field | Type | Meaning |
| --- | --- | --- |
| `windows` | array | Allowances that refill; see the window fields below. |
| `balances` | array | Prepaid amounts with no allowance to divide them by. |
| `state` | string | `ok`, `stale`, `rateLimited`, `unknown`, `unsupported`, `unauthenticated`, `forbidden`, or `error`. A row with a window or balance can only be `ok`, `stale`, or `rateLimited`; anything else becomes `ok`. |
| `detail` | string | The row's note. A source that reads fine but has nothing to measure — spend without an allowance, or a plan with no metered limit — sends `"state": "ok"` with a non-empty `detail` and no windows: a detail-only `ok` row. |
| `sourceUrl` | string | An `https://` or `http://` page that replaces the provider's default usage link. A `url` in the provider's `providers.json` entry wins over it. |
| `fetchedAt` | string | ISO time of the read; defaults to now. |

Window fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `id`, `label` | string | Stable id and display label. |
| `remaining`, `limit`, `used` | number | The quota; see above. |
| `usedPercentage` | number | 0–100 used; also read as `used_percentage` or `used_percent`. |
| `unit` | string | `percent` or `count`. |
| `resetAt` | string | ISO reset time; `reset_at` as Unix seconds is also accepted. |
| `windowMinutes` | number | The window's length, which places the [pace notch](../README.md#the-pace-notch). Also read as `window_minutes` or `limit_window_seconds`, or from a label ending in a duration (`5h`, `7d`, `Opus 7d`, `30m`). |
| `period` | string | `month` for a calendar-month allowance, which starts one month before its reset. Also inferred from a label or id containing "month". Ignored when `windowMinutes` is known. |
| `currency` | string | ISO 4217 code (`USD`, `EUR`) for a `count` window measured in money, rendered as `$4.20 / $10`. |

Balance fields: `amount` (number, required), `label` (default `Balance`),
`id`, `currency` (ISO 4217), and `unit` (a label such as `points`, up to 24
characters).

### Added by the collector

`limit-widget-helper --json` prints `{"version", "fetchedAt", "providers"}`.
Each provider row carries the source fields above plus `id`, `name`,
`shortName`, `symbol`, and `url`; its top-level `remaining`, `limit`, `used`,
`usedPercentage`, `unit`, and `resetAt` repeat the first window. The collector
also adds, never taking them from a source:

| Field | Where | Meaning |
| --- | --- | --- |
| `history` | window | Up to 48 `[unixSeconds, percentLeft]` samples since the window's start (or of the last eight days when the start is unknown), from `$XDG_STATE_HOME/limit-widget/history.json`. Present once there are two samples. |
| `runsOutAt` | window | ISO time the window empties at the rate since it last refilled, when that is before its reset. Needs at least half an hour of spending. |
| `status` | provider | `{"indicator", "description", "url"}` from the provider's status page. `indicator` is `none`, `unknown`, `maintenance`, `minor`, `major`, or `critical`. Only for providers with a known status page, on rows that are `ok`, `stale`, `rateLimited`, or `error`; cached for four minutes. |

## Import browser cookies

Providers that only answer a signed-in browser session normally need a
`Cookie` header pasted into their `providers.json` entry (`"cookie": "…"`).
Instead, you can let the collector read the session from a browser you are
already signed in with. This is off by default. To opt in, add a top-level
`browserCookies` object:

```json
{
  "browserCookies": {
    "enabled": true,
    "browsers": ["firefox", "chrome"],
    "profile": "Default"
  },
  "providers": { }
}
```

- `enabled` must be `true`. Anything else leaves the feature off.
- `browsers` sets the order in which browsers are tried. The default is
  `firefox`, `chrome`, `chromium`, `brave`, `edge`, `vivaldi`, `opera`. The
  first browser and profile holding the provider's session cookie is used.
- `profile` limits the search to one profile directory, for example
  `Default` or `Profile 1` for Chromium browsers, or `abcd1234.default-release`
  (or the profile's name from `profiles.ini`) for Firefox. Without it, Firefox
  starts with the profile it opens by default and Chromium browsers start with
  the last used one.

A pasted cookie always wins. A provider can opt out with
`"cookieSource": "manual"` (pasted cookies only) or `"off"`.

Supported browsers, including their Flatpak and Snap installs:

| Browser | Profiles read from | Values |
| --- | --- | --- |
| Firefox | `~/.mozilla/firefox`, `~/.config/mozilla/firefox` | Plain text |
| Chrome, Chromium, Brave, Edge, Vivaldi, Opera | `~/.config/<browser>/Default` and `Profile N` | Encrypted with the browser's key |

Browsers lock their cookie database while they run, so the collector copies
it into a private temporary directory, reads the cookies for the provider's
domains, and deletes the copy. Cookie values never reach the widget, logs, or
any file other than that temporary copy.

Chromium browsers usually encrypt cookies with a password kept in your
desktop's secret store. To read it, the collector runs
`kwallet-query` ("Chrome Safe Storage" in the "Chrome Keys" folder of
`kdewallet`, and the matching entries for Brave and the others), or
`secret-tool lookup application chrome` (or `chromium`, `brave`, and so on)
for GNOME Keyring and other Secret Service stores. On Plasma, KWallet is
asked first. As a result:

- If the wallet is locked, KWallet or the keyring asks for its password.
- KWallet may ask whether to allow `kwallet-query` to access the wallet.
  Choose **Allow always** to avoid being asked again.
- The password is looked up at most once per browser on each refresh and is
  never stored. If the wallet stays locked, or you decline, that browser is
  skipped, the same as a browser with no session.

If the wallet is unlocked when you log in (for example with `pam_kwallet`),
no prompts appear.

## How Claude Code is read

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

The status-line bridge is only needed when the helper cannot read a login —
for example when the CLI keeps credentials somewhere other than
`~/.claude/.credentials.json`. [Use the Claude status-line
bridge](../README.md#use-the-claude-status-line-bridge) sets it up;
`limit-widget-setup claude` makes a mode-`0600` backup before wrapping the
current command.

The bridge writes `~/.config/limit-widget/claude-limits.json` atomically with
permissions `0600` and passes the original JSON unchanged to the delegate.
Values recovered from this cache are reported as `stale` and labelled with
their age. They are never rewritten to zero when a window's reset time passes:
an elapsed reset is not evidence that nothing was consumed since.

## How Mistral Vibe is read

Mistral exposes the allowances a plan includes — the API allowance and the
Vibe Code allowance — only to a browser session on the Admin console; there
is no API-key billing route. The widget therefore reads both from the
`admin.mistral.ai` subscription page, and only when the user opts in by
pasting the `Cookie` header from <https://admin.mistral.ai/subscription> into
`~/.config/limit-widget/providers.json`:

```json
{ "providers": { "mistral": { "cookie": "ory_session_…=…; csrftoken=…" } } }
```

This is the same manual mode CodexBar uses on Linux. Mistral does not take
part in the opt-in [browser cookie import](#import-browser-cookies), which
serves the provider modules only, so the cookie has to be pasted. Keep the
file `0600` — it holds a session credential. A leading `Cookie:` prefix is stripped. The header must contain an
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

Session cookies expire. A rejected session (HTTP 401 or 403) turns the row
signed-out with "Mistral session expired; paste a fresh cookie" as its
detail, rather than a stale number; both windows come from the same session,
so neither survives it. The page parsing requires exactly one distinct budget
record; a partial or contradictory page reads as no data rather than a wrong
number.
