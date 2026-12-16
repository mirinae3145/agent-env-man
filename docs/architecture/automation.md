# Automatic execution contracts

These contracts separate individual policy execution from full device orchestration and preserve their scheduling and failure boundaries.

## Automatic update contracts

Resolve policies by explicit field override: built-in defaults, catalog-wide defaults, one named policy, then skill-local fields.
Catalog trigger arrays replace earlier arrays; `[]` disables all automatic events for the skill.
Keep the existing `["manual"]` sentinel in effective policy JSON and the existing machine policy syntax.
Validate all policy declarations, including unused named policies, before network access.
Keep common trigger/action/interval settings separate from source-specific delivery options; reject unsupported capabilities rather than substituting another action.

For an item whose source declares a [package](delivery.md#package-coupled-sources), apply `action = "check"` after catalog-wide defaults, so only a named policy or item-local field can select `sync`.
This selection exists only for skills and directories; instructions and settings from a declared source have no automatic action, so automation never advances the checkout for them or applies them.
A linked instruction still follows a checkout that a selected `sync` advances.

Before selecting due work, group the bound skills and directories by package source and apply these rules.

- **Detach** excludes an item only when all its current destinations are detached.
  Partial detach leaves another destination exposed, and new destinations have no detach record.
- **Agreement** requires every remaining item to select `sync`.
  Even implicit checks, copies and items excluded by trigger, throttle or selector hold the checkout when their action is `check`.
  This keeps the decision independent of event timing and catalog order.
- **Reporting** preserves the requested action and names the items holding a `sync` even in previews.
  In policies mode a held `sync` fetches without applying, using its own attempt clock.
  Group incoming package notices in the startup briefing by checkout while retaining independent item results.

External callers supply `shell-start`, `agent-start`, or `interval` events to `auto`.

- Policy configuration does not install hooks, modify shell profiles, register OS tasks, or imply an in-process scheduler.
- Ordinary `apply`, `status`, and `bootstrap` must not perform implicit automatic updates.
- Explicit commands retain their existing contracts and ignore automatic policy throttles.

Under the existing configuration lock, persist each skill's attempt before network access and throttle failures as well as successes across all its events.
Preview must not fetch or record attempts.
Automatic sync applies each successfully updated skill independently.

Explicit sync instead requires all updates to succeed before applying.
Preserve existing per-target transactions, stop if recovery is pending, and never adopt, replace conflicts, or reattach detached skills automatically.
Skill automatic policies cover catalog skills; settings schedules remain independent, and explicit sync is unthrottled.

## Device orchestration contracts

These contracts cover the modes, queued execution, and stages of full device automation.

### Modes and settings

Default to `policies` so existing installations retain independent automatic behavior.
Expose `off`/`policies`/`full` and full trigger/interval/timeout options in installer/setup, preserving omitted fields and supporting configuration-only journaled edits.
`off` disables automatic events; explicit maintenance and update commands remain available.
Full mode owns one persisted attempt clock across events and failures; do not consult or modify individual automatic clocks during its stages.
Reject individual skill/catalog event entrypoints in full mode to avoid duplicating the unified schedule.

### Queued execution and locks

Queue full runs through the existing external standard-library worker after the requesting process exits, including when tool updates are off.
Apply the saved tool release permission first, then invoke the freshly installed CLI before catalog/content work; never import the replacing package into the external worker.
Release installation/configuration locks before invoking the fresh CLI, and validate mode/runtime binding and a one-use token under its locks.
Cancel queued work when automation settings change, and cancel queued individual tool updates when switching to `off` or `full`.

### Stages and shared sources

Validate and fast-forward the catalog before loading full content selection; skip transport for local/unbound catalogs.
Full mode opts in otherwise unconfigured skills but preserves explicit or inherited empty-trigger exclusions using the existing precedence.
Prepare/update eligible sources before applying selected items, with no adoption, replacement, reattachment, deletion, publication, or hook trust granting.
Keep shared-checkout validation and live-link side effects intact, including excluded consumers; document this boundary.

Package-declared sources held at `check` are fetched and their selected skills and directories applied at the current revision, without preparing or advancing the checkout.
A missing checkout stays `not-prepared`, and a failed fetch fails the run without stopping delivery of other sources.
An item declared after preparation also stays `not-prepared` without a recorded branch or a payload at the current revision.
Applying it would fail the shared apply of every source in the run.
When another item's `sync` advances the same checkout in the run, skip that fetch-only check, because its pending-revision notice would contradict the reported move.

### Unsupported payloads and failures

Full mode refuses unsupported payload requirements before its content stage.
Native Windows is no longer supported, removing the only platform-specific skip case.
Accept legacy Boolean `skip_unsupported` fields without changing failure handling; retain their raw saved binding when checking obsolete worker requests.

Policy-based automation keeps independent attempts and failure throttling; previews report unsupported due work without recording attempts.
Stop later stages on failure without claiming cross-repository rollback; preserve ordinary per-target journals and recovery.
