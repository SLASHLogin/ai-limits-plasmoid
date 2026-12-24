# Feature parity

Compared against the settings each widget exposes and the UI files it ships,
read from their repositories on 2026-09-10. See `alternatives.md` for who
these projects are.

`psi` = psimaker/codexbar-plasmoid, `EF` = EvilFreelancer/CodexBar-KDE,
`CB` = CraigBorrows/claude-usage-widget.

| Feature | AI Limits | psi | EF | CB |
| --- | --- | --- | --- | --- |
| Works with nothing else installed | **yes** | no | no | yes |
| Providers without an extra binary | **118** | 0 | 0 | 1 |
| Providers with CodexBar installed | **118+** | ~69 | 58 | — |
| Refresh interval | yes | yes | yes | yes |
| Choose which providers to show | **yes** | yes | yes | — |
| Catalogue of supported providers with setup | **yes** | — | — | — |
| CodexBar CLI path override | **yes** | yes | yes | — |
| Hide unavailable providers | yes | — | — | — |
| Per-model / per-feature caps | yes | — | yes | — |
| Stale values labelled with age | **yes** | — | — | — |
| Credit balances and month-to-date spend | yes | yes | yes | — |
| Burn rate / pace | **yes** | — | yes | — |
| Projected exhaustion before reset | **yes** | — | — | — |
| Usage history chart (burndown) | **yes** | — | yes | — |
| Provider status incidents | yes | yes | — | — |
| Threshold / exhausted / restored notifications | **yes** | — | — | — |
| Panel display modes | yes | yes | — | — |
| Opt-in browser cookie import | **yes** | — | — | — |
| Radial gauges | no | — | yes | — |
| Proxy support | no | — | yes | — |
| Automated tests | **yes** | — | — | — |

## Closed in 1.2.0

- **Choose which providers to show.** Both CodexBar wrappers had this and it
  matters more here now that CodexBar can contribute dozens of rows. Stored as
  a list of ids to *hide*, so a newly supported provider appears by default
  rather than being silently absent from an existing configuration. The
  settings page lists whatever the collector last reported, so providers that
  exist only through CodexBar can be switched off too.
- **CodexBar CLI path.** For installs that are not on `PATH`.

## Closed in 1.6.0

- **Providers.** Every CodexBar provider (118 total, all unified under
  `providers/`) has a native module; see `provider-support.md`.
- **Pace.** Each usage bar marks where an even pace would be.
- **History.** The collector keeps eight days of remaining shares; a row
  opens into a burndown against the even-use guide, and warns when a window
  will run out before it resets.
- **Status incidents.** Statuspage.io and Google Workspace, as CodexBar polls
  them.
- **Panel modes.** Every provider, only the tightest, level bars, or segment meters.
- **Notifications.** Threshold, exhausted, and available again.
- **Spend.** Balances and money allowances render as amounts; spend without an
  allowance is a row's detail.

## Still missing

1. **Daily cost series.** CodexBar's spend charts and local Codex/Claude cost
   scans (token logs priced per model). The modules report the current spend;
   the series and pricing table are the remaining work.
2. **Multiple accounts per provider.** CodexBar's token accounts.

Deliberately not planned: radial gauges are styling rather than capability,
and proxy support belongs in the collector's HTTP layer only if someone asks
for it.
