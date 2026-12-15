# Automation and callback command reference

Automation commands run device modes or item policies; setup and instruction installation register the callbacks.
Queued work and callback output have separate completion and failure contracts.

## auto

```text
aem auto --trigger EVENT [--item NAME ...] [--dry-run]
```

Select catalog skills or directories; omitted names consider all their policies.
Due items require prepared sources and run independently.
One failure does not block another item, but an unresolved recovery journal stops further work.
Attempts are persisted before network access and throttle failures as well as successes.
Dry run shows effective policies and due work without fetching or saving attempts.
Automatic execution never adopts conflicts, replaces local edits, or reattaches detached items.
It exits `1` if any attempted item fails, otherwise `0`.

On [package sources](../configuration/catalog.md#sourcesname), `--item` limits execution but other items can still hold the checkout.
For a due `sync` held by one or more checks, `checkout_held_by` lists those item names in previews, results and saved attempts.
The policy retains `action = "sync"`.
A successful fetch reports `checked` and leaves installations untouched.
When a package revision is pending, `package_source` identifies its named source so startup can report it once per checkout.

Directory policy results use `directory: NAME` instead of `skill: NAME`, retaining the same policy and attempt fields.
External directory checks report `external-no-fetch` without installing; sync validates and applies their local source without Git transport.
Directories participate in agent-filtered apply, status, detach, and locate as common items; a directory that declares `agent` is selected by apply, status, and detach only for that destination, and locate still finds it by name.

## startup

```text
aem startup --trigger EVENT [--agent AGENT]
```

Callback registered by setup; runs the selected device automation mode and remains fail-open.
In the default `policies` mode it independently queues due AEM self-updates, runs the machine catalog policy, then runs the same skill/directory policy engine as `auto`.
In `full` mode it queues the entire sequence for execution after the callback exits; in `off` mode it performs no automatic work.
An empty update result skips skill reload detection without reading the content catalog, so a missing or invalid catalog does not produce callback errors when automation is off.
A successful catalog update reloads declarations before resolving skill policies for that event.
A failed catalog attempt skips skill work for that event, preserving fail-open startup.
The saved startup report includes the catalog result as `catalog_update`.
No bound catalog means no skill update work; enabled self-updates still run.
Self-updates are throttled once per day across events, including failures, and start after the requesting process exits.
They do not delay startup for release discovery or package installation.
The saved startup report includes `self_update`; verbose/JSON `status` also reports the latest worker result separately.
AEM self-update completion does not produce a skill-change briefing.
Operational failures are recorded in verbose/JSON status when possible; failures before state access go to stderr.
It exits `0` on handled operational failures so startup can continue; CLI usage errors still exit `2`.
With an agent, completed changes can return an agent-specific briefing; shell callbacks return `{}`.
Lock contention returns immediately without scheduling work.
This command does not install integrations.

`setup --startup-hook-timeout SECONDS` saves the agent startup callback limit and rewrites registered startup hooks, preserving omitted values and unrelated hook groups.
The default is 10 seconds; this does not change instruction-location hooks, shell callbacks, or Git phase limits.
In policies mode, catalog and skill work shares the outer startup hook limit; full mode queues work after the callback exits.

## agent-hook

```text
aem agent-hook NAME --agent AGENT
```

Instruction apply registers `SessionStart` and `SubagentStart` callbacks.
The latter selects `--hook-event SubagentStart`.
Successful callbacks supply reading locations and relative-reference guidance without document contents.
Codex uses event-specific `hookSpecificOutput.additionalContext` JSON.
Claude Code uses plain stdout for SessionStart and the same JSON form for SubagentStart.

Lookup uses saved installations offline, even with unrelated obsolete configuration fields.
The callback attempts both locks immediately and can use a stable snapshot when only the configuration lock is busy.
Pending recovery, unstable records and unreadable entries fail the check.
CLI usage errors exit 2.

The [availability policy](../configuration/instructions.md#availability-policy) selects the failure response.

| Policy | Failure response |
| --- | --- |
| Omitted in 2.0 betas | Codex returns `continue: false`, `stopReason` and `systemMessage` at startup or only `systemMessage` for children, with exit 0. Claude Code uses stderr and exit 2. |
| `warn` | Both start events return `systemMessage` and event-specific `additionalContext` in JSON with exit 0. |
| `block_prompt` | Codex requests a startup turn stop, warns on child creation and rejects each failed submission with `decision: "block"` and `reason` at exit 0. |

Unqualified commands use the saved choice or the package default if ownership cannot be read.
They ignore stdin.
In a beta, failure before reading the saved choice therefore uses legacy reporting even for an explicitly configured warning.
At the first 2.0 release candidate or final, the default becomes `warn` even before reapplying.
Follow the [upgrade and downgrade procedure](../instruction-bundles/install.md#changing-the-availability-policy) before switching versions.

Strict commands carry `--on-unavailable block_prompt` and an opaque `--hook-generation`.
The synchronous `--hook-event UserPromptSubmit` group sets `onFailure` to `block`.
Startup and prompt checks require matching event and session metadata on stdin.

- **Startup** establishes new evidence only on `startup`.
  Resume, clear and compaction require prior success and a fresh check.
- **Submission** requires prior success and a fresh check.
  Successful prompt checks return `{}` without repeating locations.
  Only submissions reaching a trusted, active hook are covered.
  Autonomous continuations and child creation can proceed.
- **Recovery** requires a fresh session after a failed startup or prompt check, lost evidence or 30 days of inactivity.
  A concurrent AEM transaction, package replacement or change to saved records can fail a check that has nothing to repair.
  AEM stores no prompt text and prunes expired records on fresh starts.
  Keep the `instruction-sessions` folder and adjacent `instruction-session-*` lock files in the state directory private to the user and free of redirects.

Apply retains `hook_group` for SessionStart and maps other events to groups in `additional_hook_groups`.
Review changed Codex hooks through `/hooks` before relying on them.
For retired callback commands see [Removed interfaces](../removed-interfaces.md).

## Claude callback behavior

Startup may request reloadSkills after a successful synchronous skill installation or checkout advancement affecting that consumer, including active links indirectly changed through shared checkouts.
Unapplied copies and detached skills do not request reload.
An advanced live-link source still requests reload if subsequent application fails.
No-op/check/throttled runs and failures without a relevant change do not request reload.
In full asynchronous mode, wait for worker completion and start a fresh session to discover changes.
The hidden --aem-hook-id identifies supported command-field ownership.
See [profile contracts](../agent-profiles.md).

## automation

Runs the selected device automation mode and reports immediate or queued outcomes.

```text
aem automation --trigger EVENT [--dry-run]
```

Runs the selected device mode.
`off` returns `mode = "off"`, `status = "disabled"`, empty `outcomes`, and `failed = false`.
`policies` returns the individual `self_update` / `catalog_update` outcomes, skill `outcomes`, settings `settings_updates`, and `failed`; catalog failures skip both skill and settings work.
`full` returns `not-triggered`, `throttled`, `planned` (preview), or `queued` and defers the whole sequence until requester termination.
Only full mode uses the shared device trigger list and interval; individual modes retain their existing clocks.
Dry run makes no remote requests or attempt records and creates no command lock files.
The full preview includes `policy` and `stages = ["tool", "catalog", "content"]`.
The full launch result includes `mode`, Unix `time`, `trigger`, `token`, and an opaque request `binding`.
A launch failure exits 1; a successfully queued run exits 0 and reports eventual failure through status.

### Automation result fields

`status` includes an `automation` object with effective `policy` and `last_attempt`.
Full attempt status can be `queued`, `continuing`, `completed`, `failed`, or `cancelled`.
Continuation results contain a `stages` object with the tool outcome and, when reached, catalog and content outcomes.
Terminal results include Unix `finished`, with `error` or `reason` on failure/cancellation.
The content result includes selected `sources`, `excluded` consumers/reasons, and preparation/update/application outcomes when reached.

When a package checkout is held, `held_sync` maps each affected `sync` item to the names holding it in content previews and results.
The corresponding `check` rows list those names in `checkout_held_by`.
Eligible skills and directories still apply at the local revision.

The tool stage obeys the existing self-update release range; `off` skips it.
The fresh installed CLI then updates only a Git-bound catalog before resolving declarations, preparing eligible sources, updating them, and applying only after delivery succeeds.
Full runs can install new declarations, while preserving explicit manual exclusions, detached groups, conflict/recovery protections, and shared-link semantics.
They do not publish content or delete targets removed from the catalog.
The worker and fresh continuation release/reacquire installation-before-configuration locks; mode/runtime binding and one-use token checks prevent stale continuation.
The continuation has no total wall-clock timeout; individual Git phases and the tool subprocess remain bounded.

### Mode restrictions

In `off` mode, `auto` returns no skill work and `catalog auto` reports `not-triggered`.
In `full` mode these individual event commands fail with guidance to use `automation`, avoiding duplicate policy execution.
Explicit `self update`, `catalog update`, content `update`, and `sync` retain their contracts in every mode.
