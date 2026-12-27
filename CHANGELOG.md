<!-- markdownlint-disable MD024 -->

# Changelog

All notable changes to this project will be documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Based on merge commit `5d2ed1f` of `v2.0.0-rc.1` and `v1.3.2`.

### Fixed

- **Guides** now match current behavior on four points.
  General directories preserve nested symbolic links by default, and `publish` for an external settings source completes as a local handoff.
  An explicit self-update without `--mode` uses the saved enabled mode, and full mode also updates a Git catalog.

## [1.3.2] &mdash; 2026-12-16

Git tag `v1.3.2` corresponds to Python package version `1.3.2` and is based on `v1.3.1`.

### Fixed

- **Agent lookup** now works without `--agent` on Claude-only machines and other installations where the item has no Codex destination.
  If several inferred destinations resolve to different locations, specify `--agent`.
- **Self-update lock waits**: A self-update worker whose lock wait expires now records a `failed` result.
  It previously exited silently and could leave the result `queued`.
- **Settings field paths** in `settings collect` and `settings release` now distinguish a missing field from a path that crosses a field boundary.
  For a nonempty table or object, the error gives the field count and an example path.
  For a path inside an array or scalar, it identifies the enclosing field.
- **Instruction callbacks** now report lookup failure if the entry cannot be opened for reading or the managed link changes during the check.
  After entry detach, the callback checks both the bundle entry and the preserved global file.
- **Concise status** keeps current errors and recovery instructions visible without presenting saved failures as current.
  Use `aem --verbose status` or `aem --json status` to inspect previous attempts.

## [2.0.0-rc.1] &mdash; 2026-12-16

Git tag `v2.0.0-rc.1` corresponds to Python package version `2.0.0rc1`.
This release is based on `v2.0.0-beta.8`.
Self-update from a beta needs `breaking` permission, as with `aem self update --mode breaking`, because `compatible` stays within the beta series.

### Changed

- **Instruction callbacks** without `on_unavailable` now default to `warn`, including those already installed, without reapplying.
  AEM no longer asks Codex to stop the startup turn, and Claude Code callbacks switch from stderr and exit 2 to JSON and exit 0.
  If an entry is required, set the policy as the [migration procedure](docs/instruction-bundles/install.md#changing-the-availability-policy) describes before upgrading.
- **Package sources** now require `sync` on every skill and directory sharing that checkout on the machine before automation can advance it.
  Items detached at every destination are exempt.
  Previously a single `sync` could change links for items left at `check`.
  To keep automatic updates, [select `sync` for each item](docs/automation/policies.md#configure-events), including those with empty triggers.
  For a one-time update, use `aem update source:NAME` and reinstall the package outside AEM.
- **Automatic update reports** name the items holding a requested `sync` in previews and results.
  Startup reports an incoming package revision once per checkout.
- **Source change refusals** point to the [maintenance guide](docs/maintenance.md#source-name-and-repository-changes).
  `path or mode changed` names "Rename a source" for a renamed source, and `origin differs from the registered Git URL` names "Source name and repository changes".

Under `block_prompt`, a backward wall-clock step can still make a session reject every later prompt, because the evidence check refuses a negative age.

## [2.0.0-beta.8] &mdash; 2026-12-15

Git tag `v2.0.0-beta.8` corresponds to Python package version `2.0.0b8`.
This release is based on `v2.0.0-beta.7`.

### Added

- **Instruction availability** is configurable per bundle with `instructions.NAME.on_unavailable`.
  With `warn`, Codex and Claude Code callbacks return a user message and model context when a session or subagent start check fails.
  If AEM cannot read the saved policy, the [beta failure responses](docs/commands/automation.md#agent-hook) still apply.
- **Prompt blocking** with `block_prompt` requires Codex CLI 0.177.4 on PATH during preview and installation.
  The hook rejects submissions after a failed startup or prompt check until a fresh session succeeds.
  This applies only to prompts that reach the trusted hook.
  Child creation and autonomous work can continue.
- **Instruction hook reports** in `aem --json apply` show the previous and requested policies and any prompt hook removal.
  `aem --json status` reports registration and distinguishes the installed policy from the catalog request when available.

Upgrade all catalog readers before adding the field, then apply the entry and review hook trust.
Before downgrading, remove the field and reapply with the newer AEM.
Check detached hooks separately as described in the [migration procedure](docs/instruction-bundles/install.md#changing-the-availability-policy).

### Changed

- **Instruction callbacks** now open the installed entry for reading and recheck the managed global link during lookup.
  Omitting `on_unavailable` keeps the previous failure responses throughout the beta series.

At the first 2.0 release candidate or final, upgrading AEM alone will switch callbacks with no explicit policy to `warn`.
AEM will no longer ask Codex to stop the startup turn.
Claude Code callbacks will switch from stderr and exit 2 to JSON and exit 0.

## [2.0.0-beta.7] &mdash; 2026-12-03

Git tag `v2.0.0-beta.7` corresponds to Python package version `2.0.0b7`.
This release is based on `v2.0.0-beta.6`.

### Added

- The [maintenance guide](docs/maintenance.md#source-name-and-repository-changes) explains how to rename a Git source, replace its repository, or change its URL form for existing installations.
  It covers the machine that edits the catalog and those that receive it, including how to preserve local settings and identify old checkouts.
  The personal hook guide explains how AEM rewrites an unchanged hook group in place when reattaching it after a source rename.

### Fixed

- **Full-mode automation** reports the update and reinstall notice once when it advances a package source's checkout.
  Previously, other items sharing that checkout could also report the same revision as pending.
- **Package source guides** clarify that a linked instruction follows the checkout when a skill or directory policy selects `sync`.
  Installing instructions and applying settings still require explicit commands.
- **Settings path errors** in `settings collect` and `settings release` now give a field count and example path for a nonempty table or object.
  Collection uses fields in the application file, and release uses fields declared in the stage.
  For a path inside an array or scalar, they identify the enclosing field.
  The help for both commands explains how to select a leaf field.

## [2.0.0-beta.6] &mdash; 2026-11-24

Git tag `v2.0.0-beta.6` corresponds to Python package version `2.0.0b6`.
This release is based on `v2.0.0-beta.5`.

### Added

- A Git source can declare `package`, with an optional `note`, when its checkout also builds a package installed outside AEM.
  - **Catalog compatibility** requires upgrading AEM on each machine using the catalog before adding `package`.
    Older releases reject the field.
  - **Automatic updates** default to `check` for skills and directories.
    In full mode, AEM applies them from an existing checkout at its current revision.
    A skill or directory policy must select `sync` to allow automatic cloning or advancement.
    Advancing a shared checkout can also change linked instructions immediately.
    Applying settings changes still requires an explicit command.
  - **Package reinstallation** happens outside AEM.
    AEM shows a reinstall notice when a check or status detects an incoming revision, or when an update advances the checkout.
    Both notices include the declared `note` when present.

### Changed

- Concise `aem status` shows the configured local path and availability for external source entries.
  Verbose text marks their remote comparison as unchecked.

## [2.0.0-beta.5] &mdash; 2026-11-19

Git tag `v2.0.0-beta.5` corresponds to Python package version `2.0.0b5`; based on `v2.0.0-beta.4`.

### Changed

- **Documentation workflow**: Start Markdown changes from the mddt skill's entry and follow its reading procedure to find information in the documents.
  The authoring guide now links the procedure's steps instead of restating them.
- **Official skill**: `idk-aem` recommends a separate worktree for branch work in a Git source checkout.
  That checkout serves its link installations, and updates expect its recorded branch.

### Fixed

- **Self-update lock waits**: A self-update worker whose lock wait expires now records a `failed` result naming the contending holders.
  It previously exited silently and could leave the result `queued`.
- **Status history**: Keep each source's last automatic update attempt out of concise status, as with other historical attempts.
  An earlier automatic failure is no longer presented as a current fault.
  The record remains available in verbose and JSON status.

## [2.0.0-beta.4] &mdash; 2026-11-18

Git tag `v2.0.0-beta.4` corresponds to Python package version `2.0.0b4`; based on merge commit `d7f1e27` of `v2.0.0-beta.3` and `v1.3.1`.

### Added

- **Lock holders**: Lock contention errors name the configuration or installation lock and each holder's process ID.
  Each holder also shows its AEM command or self-update worker stage and how long it has held the lock.
  Holders from earlier releases appear by process name; command arguments are never shown.

## [1.3.1] &mdash; 2026-11-18

Git tag `v1.3.1` corresponds to Python package version `1.3.1`; based on `v1.3.0`.

### Changed

- **Official skill**: Trigger `idk-aem` before editing an installed skill or instruction, so agents check AEM ownership and edit the source.
  The skill also explains how to find the owning item from an installed path through `status`.

## [2.0.0-beta.3] &mdash; 2026-11-17

Git tag `v2.0.0-beta.3` corresponds to Python package version `2.0.0b3`; based on `v2.0.0-beta.2`.

### Fixed

- **Agent lookup**: Let `locate` omit `--agent` when every matching agent resolves to the same location, such as per-agent links to one instruction bundle.
  Destinations that actually differ, such as per-agent copies, still require `--agent`.
- Retain previous payload policies in upgrade verification only for baselines before 2.0.0b1, so 2.0 prerelease baselines compare under their installed defaults.

## [2.0.0-beta.2] &mdash; 2026-11-09

Git tag `v2.0.0-beta.2` corresponds to Python package version `2.0.0b2`; based on `v2.0.0-beta.1`.

### Fixed

- **Instruction location lookup**: Stop failing agent startup when a concurrent automation callback records its attempt during an unlocked lookup.
  An unlocked lookup still refuses changes to the machine file, installation records, or pending recovery.

## [2.0.0-beta.1] &mdash; 2026-11-09

Git tag `v2.0.0-beta.1` corresponds to Python package version `2.0.0b1`; based on `v1.3.0`.

### Changed

- **Payload defaults**: Use best-effort permission preservation and preserve nested directory symlinks by default.
  Explicit strict permissions and link rejection remain available; saved ownership retains its previous policy until apply safely transitions it.
- **Payload exclusions**: Default to `**/._DAV` and `**/@eaDir`; an explicit global array replaces this list, including `[]` to include those names.
  Excluded destination and source entries retain their preservation guarantees.
- **Publication workflow**: Gather selected managed copies and settings stages during `publish`; `--local` stops at local handoff and `--source-only` bypasses gathering.
  External sources support the same workflow, `export` becomes the local-gathering alias with grouped reports, and actual application fields still require explicit collection.
- **Status history**: Keep historical failures and attempt details in verbose/JSON status without presenting them as current faults in concise status.
- **Compatibility policy**: Distinguish explicit guarantees from descriptions of current behavior using workflow reliance, migration cost, and preservation criteria.
  See the [workflow migration guidance](docs/removed-interfaces.md#20-workflow-changes) for the combined migration.

### Fixed

- **Agent lookup**: Infer the sole saved or declared destination when `locate --agent` is omitted; ambiguous destinations require a selector.
- **Lock contention**: Use shared configuration locks for offline inspection and avoid callback waits behind content work, while retaining guarded instruction snapshots and exclusive mutations.
- **Upgrade verification**: Check saved ownership and edited-copy refusal under new defaults, then explicitly retain previous payload policies for status comparisons with older releases.

### Removed

- **Native Windows execution**: Refuse CLI and installer operations before changes; Linux and WSL remain supported, and CI targets Linux.
- **Unsupported-item skipping**: Remove setup/installer skip options after retiring the Windows-only case.
  Legacy Boolean machine fields remain readable without suppressing operation failures.
  Effective policy JSON omits the obsolete field.
- **PowerShell shell integration**: Remove the `powershell` choice from `aem setup` and the installer; setup, installation, and update commands reject machine files selecting `setup.shells.powershell`.
  Remove the integration with the previous release before upgrading; see the [workflow migration guidance](docs/removed-interfaces.md#20-workflow-changes).
- **Native Windows code paths**: Remove Windows-only locking, process, permission, link-spelling, and encoded hook handling, including recognition of encoded PowerShell hook commands written on Windows.

## [1.3.0] &mdash; 2026-11-07

Git tag `v1.3.0` corresponds to Python package version `1.3.0`; based on `v1.3.0-rc.2`.

### Changed

- **Documentation workflow**: Require mddt-based planning, whole-topic review, local checks, and contextual judgment of findings when editing Markdown.
  CI remains the automated minimum check within that workflow.
- **Document check**: CI runs the mddt checker from mddt's current default branch and records the commit it used, instead of a pinned revision.
  New checker rules can therefore fail the job on unchanged documents.

### Fixed

- **Instruction ownership transitions**: Refuse bundle sharing changes while active entries or hooks still depend on the previous ownership, including agents removed from machine configuration.
- **Shared bundle status**: Include saved shared bundles in filtered status for agents removed from machine configuration, even during a pending ownership transition.
- **Exact profile numbers**: Compare signed zero and extreme JSON exponents without false differences, lost differences, or decimal overflow.
  Profile-copy verification uses the same exact comparison.

## [1.3.0-rc.2] &mdash; 2026-11-05

Git tag `v1.3.0-rc.2` corresponds to Python package version `1.3.0rc2`; based on `v1.3.0-rc.1`.

### Added

- **CI document check**: A CI job checks Markdown structure with a pinned [mddt](https://github.com/mirinae3145/mddt) revision.
  Errors fail the job; warnings are annotated only in files a pull request changes.
- `scripts/verify_documents.py` to reproduce the check locally.
- **Shared instruction bundles**: Optional `install.bundle.shared = true` installs one linked or copied bundle for multiple agents, including named instances.
  Entries and hooks remain separate; saved lookup works offline, and reverse collection exports the shared copy once.
  Existing installations retain their behavior unless sharing is explicitly enabled; changing sharing requires detach and deliberate reattachment.

## [1.3.0-rc.1] &mdash; 2026-11-04

Git tag `v1.3.0-rc.1` corresponds to Python package version `1.3.0rc1`; based on `v1.3.0-beta.3`.

### Added

- **CI upgrade checks**: A CI job self-updates selected releases to the tested revision.
  - It covers the first and latest final releases of each minor series from 1.0, plus the candidate prerelease series boundaries.
  - Checks verify compatible-mode permissions and preserved state.
- **Agent integration**: A workflow checks whether the latest Codex and Claude Code CLIs read a fresh AEM setup.
  It runs on pull requests, daily, and on manual dispatch.
- `scripts/verify_upgrade.py` and `scripts/verify_agents.py` to reproduce these checks locally.

### Changed

- Local documentation now has an indexed topic tree separating workflows, interface references, and contributor contracts; installed packages include the nested guides.
- CI source jobs report coverage totals without a minimum threshold.

### Removed

- Automatic CI runs on pushes to master.

## [1.3.0-beta.3] &mdash; 2026-11-03

Git tag `v1.3.0-beta.3` corresponds to Python package version `1.3.0b3`; based on `v1.3.0-beta.2`.

### Added

- **Continuous integration**: GitHub Actions CI for pull requests to master, master pushes, and manual runs.
  - Source jobs run the full test suite on Ubuntu and native Windows with Python 3.11 and 3.15.
  - Distribution jobs install direct and sdist-rebuilt wheels into isolated runtime environments and run the runtime verifier.
  - Jobs fail when symbolic links or Windows PowerShell are unavailable.
  - Each job keeps its command logs for 14 days, including after a failure.
  - The test suite passes on native Windows, including when the temporary directory is an 8.3 short-path alias.
- `scripts/verify_distribution.py` to reproduce both distribution checks locally.

### Fixed

- **Hook installation**: Install multiple hook groups sharing one target file when the system temporary directory is an alias, such as a Windows 8.3 short path.
  - The redirected-path guard previously refused these installs.
- **Windows link comparison**: Treat Windows link destinations with and without the extended path prefix (`\\?\`) as the same destination when comparing profiles.
  - A profile copied with relative links now verifies as matching its source.
- **Active Codex setup binding**: Refuse `bootstrap --root skills=PATH` or `agent=PATH` when it would move the Codex binding of active setup integrations.
  - Bootstrap previously moved the binding, leaving setup hooks and the official skill at the old location and failing later self-updates.
- **Hook command stability**: Keep agent hook commands unchanged when uv reinstalls AEM, including through self-update.
  - Setup previously rewrote hook files with backups after a reinstall because the launcher switched between `python` and `python3`.

## [1.3.0-beta.2] &mdash; 2026-11-03

Git tag `v1.3.0-beta.2` corresponds to Python package version `1.3.0b2`; based on `v1.3.0-beta.1`.
Includes `v1.2.1` through merge commit `6f119b9`, which combines the `v1.2.1` and `v1.3.0-beta.1` histories.

### Fixed

- Include the `v1.2.1` fix that delivers instruction reading locations to Codex and Claude Code subagents while preserving existing session callbacks and user hooks.
- Make `aem compare` reject malformed hook event and group structures with an error instead of silently ignoring them or failing with an unhandled exception.
- Preserve distinct settings fields in profile comparisons when JSON keys contain literal dots or backslashes.
- **Profile-copy failure recovery**: Restore an existing empty `copy-profile` destination and its permissions when the final move from staging fails.
  - Preserve targets populated during staging or recreated by another writer, and clean up staging files after failure.

## [1.2.1] &mdash; 2026-11-03

Git tag `v1.2.1` corresponds to Python package version `1.2.1`; based on `v1.2.0`.

### Fixed

- **Subagent instruction locations**: Deliver instruction reading locations to Codex and Claude Code subagents through owned `SubagentStart` callbacks.
  Ordinary apply adds the missing registration while preserving existing session callbacks, user hooks, saved ownership, and recovery behavior.

## [1.3.0-beta.1] &mdash; 2026-11-03

Git tag `v1.3.0-beta.1` corresponds to Python package version `1.3.0b1`; based on `v1.2.0`.

### Added

- **Named agent destinations**: Named Claude and Codex destinations such as `claude-lab` and `codex-lab`, with independent roots, hooks, content ownership, selection and recovery.
  - Existing destinations and saved IDs remain compatible; overlapping roots and unregistered selections are refused.
- **Agent-bound content**: Agent-specific settings and directories through optional catalog `settings.NAME.agent` and `directories.NAME.agent`, plus machine setting-to-agent associations for separate profiles.
  - Machines skip catalog declarations for unregistered destinations; registered settings targets must name the same agent, and bound directories default to that destination's root.
  - Existing unbound settings retain their selection behavior but are excluded by new named selectors; unbound directories remain independent of agent selection.
  - Older AEM versions reject the new catalog fields.
- **Profile comparison**: `aem compare LEFT RIGHT` for offline, read-only comparison of Claude Code profiles, including settings, hooks, skills, output styles, instructions and plugin versions.
  Paths are normalized, `--expect` marks intended differences, and values remain digests unless `--values` is requested.
- **Profile copying**: `aem copy-profile SOURCE TARGET` to preview an independent Claude Code profile copy, with `--write` to create it and `--set FIELD=VALUE` to override fields.
  - Copies include settings, instructions, output styles, skill links and hook scripts, with profile paths rewritten and the result compared against the source.
  - Credentials, sessions, plugins and AEM-managed hooks and links are excluded; plugin reinstall commands are reported for manual execution.
- **Tool hook checks**: `aem check-tool-hooks` and optional machine `tool_hooks` declarations to report missing tool-owned hooks across Claude Code profiles without modifying them.
  - Older AEM versions reject machine files containing `tool_hooks`.

## [1.2.0] &mdash; 2026-10-25

### Fixed

- **Windows test behavior**: Suppress incidental console windows from Windows test fixture processes while preserving native detached-process checks.
  Make path and byte-preservation assertions independent of Windows JSON escaping and newline translation.
- **Lock scope and self-update revalidation**: Release configuration and installation locks before command result formatting/output and during self-update remote release discovery and metadata validation.
  Revalidate the request, policies, recovery state, official skill ownership, and installed version before replacement, preserving newer requests and cancelling stale prepared updates.

## [1.2.0-rc.3] &mdash; 2026-10-15

Git tag `v1.2.0-rc.3` corresponds to Python package version `1.2.0rc3`; based on `v1.2.0-rc.2`.

### Added

- **Foreground progress**: Optional live stderr progress for long-running foreground operations, showing phases, current targets, and elapsed time across content, repository, catalog, and settings work.
  Terminal text commands enable it automatically; `--progress` and `--no-progress` control it explicitly without changing stdout, JSON results, callback output, or transaction behavior.

### Changed

- **Shared payload inspections**: Reduce repeated payload reads in source preparation, status, installation planning, detach, reverse collection, and recovery cleanup.
  - Capture content hashes, change paths, and best-effort permission observations from the same inspections.
  - Installation and staging retain fresh concurrent-change checks; differing saved and current policies are inspected separately.
- Batch Git operation-path queries, avoid unused publication diff reports, and validate shared checkout bindings once per source-map construction while rechecking paths on later access.

### Fixed

- **POSIX payload inspection retries**: Reinspect guarded POSIX payloads once when only modification or metadata-change timestamps drift during inspection or copying.
  - Accept only a stable matching content, identity, structure, and permission capture; retain refusal for actual changes, continuing instability, and timestamp-setting failures.
  - Copy retries retire and verify temporary destinations before removal, support read-only directories, preserve raced replacements for recovery, and report only the successful attempt's permissions.

## [1.2.0-rc.2] &mdash; 2026-10-14

### Added

- **Permission preservation policies**: Hierarchical catalog permission preservation levels for payloads, with existing strict behavior by default and opt-in best-effort copying.
  Best-effort reports native mode differences, separately protects content and later permission edits, and shares saved policy across status, detach, reverse collection, and recovery.

### Changed

- **Adaptive parallel inspection**: Inspect payload files with bounded parallel I/O when read latency warrants it, retaining synchronous I/O for fast filesystems.
  Preserve existing fingerprints, link handling, exclusion rules, and transaction checks.
  Full content inspection remains enabled; no server-specific transport or persistent content cache is required.

### Fixed

- **Copy mismatch diagnostics**: Copy installation and link detach distinguish a changed source from a staged copy mismatch, with destination content and executable-permission guidance for mismatches.
  Failed verification still preserves the existing installation and ownership.

## [1.2.0-rc.1] &mdash; 2026-10-13

### Added

- **Payload exclusions**: Catalog payload exclusions at global, source, and item scope, with anchored glob matching for skills, directories, and instruction bundles.
  Inspection, copying, status, detach, and reverse collection share the saved policy; replacement preserves excluded local entries without reading their contents and retains recoverable ownership boundaries.
- **Conflict investigation**: Official AEM skill guidance investigates actual differences when operations fail because of conflicts, using AEM reports, Git inspection, and direct comparisons as needed.
  It then summarizes key differences and comparison limits while preserving conflicting contents.

## [1.2.0-rc] &mdash; 2026-10-08

First release candidate of 1.2.0; Git tag `v1.2.0-rc` corresponds to Python package version `1.2.0rc0`; based on `v1.2.0-beta`.

### Added

- Global `--verbose` for detailed text reports.
- **Platform support checks**: Platform-independent catalog reading and delivery for directory link-preservation declarations, with item-level Windows diagnostics and preflight refusal before unsupported content operations.
  Independent supported items remain usable; shared-source and saved ownership protection remain enforced.
- **Unsupported-item exclusions**: Explicit full-automation exclusion of platform-unsupported items through machine `automation.skip_unsupported` and installer/setup `--automation-skip-unsupported` / `--no-automation-skip-unsupported` options.
  The default remains refusal; previews and full results report exclusions, while policy-based automation retains independent failures and throttling.
- **Instruction bundle copies**: Managed copies link global entries into the installed reading tree and support offline location and hook lookup.
  They support machine mode overrides and explicit `publish --from-copy` collection with conflict protection.
- Copy-backed local catalog bindings through `bootstrap --catalog-copy`, with offline consumption, explicit validated update and `catalog publish --from-copy`, source location, common-baseline conflict protection, and recoverable file/binding changes.

### Changed

- Focus the README on installation and basic use, structure detailed guides by task and contract, and clarify catalog-copy support and current external-source declarations.
- **Official skill guidance**: Follow applicable content instructions without adding an authoring procedure.
  Remove the implied commit prerequisite for refreshing copies, and route uncommon operational details to CLI help and local documentation.
- **Concise CLI reports**: Default CLI reports summarize results by content type, omit routine metadata, and retain failure, conflict, recovery, settings field paths, and action notices.
  Text distinguishes previews and last-fetch observations and adds duration units.

### Fixed

- **Bootstrap content identities**: Non-skill bootstrap content was reported under skill identities.
  - Canonical JSON `items` identify content names, kinds, and preparation phases; legacy `skills` results remain compatible with explanatory fields on non-skill entries.
  - Text uses the correct content groups without duplicating the legacy view.
- Empty command results no longer print an unexplained `none`; summaries describe when there is no content to prepare, install, inspect, update, or detach.

## [1.2.0-beta] &mdash; 2026-10-08

First beta of 1.2.0; Git tag `v1.2.0-beta` corresponds to Python package version `1.2.0b0`; based on `v1.1.1`.

### Added

- **Directory symbolic links**: Opt-in POSIX symbolic link preservation for general directories with `preserve_symlinks`, including installation, updates, reverse copy collection, detach, and recovery.
  - Relative link text must stay within the Git checkout or external source root; absolute and dangling links are preserved without traversing their targets.
  - Windows opt-in is refused, and existing catalogs retain their link rejection policy.

- `locate NAME --repo` selects the prepared source Git checkout root for skills, directories, instructions, settings, and personal hooks; combine with `--cd` to enter the repository through existing shell integration.
- **Named source selection**: Catalog source names in `locate --source`, `locate --repo`, and `update`, with explicit `source:NAME` selectors to disambiguate names while preserving existing item selection.
  - Updating a named source selects all its consumers, including shared settings reception into their stages.
  - Prepared named sources retain their branch binding for explicit lookup and update after their last consumer is removed.
- **Default directory root**: Default general directory installation to the saved `home` root when `install.root` is omitted, allowing the entire installation table to be omitted.
  Bootstrap records the user's home directory when the binding is absent, preserves existing bindings, and supports explicit `--root home=PATH` selection.
- **Copy-to-source publication**: Explicit `publish --from-copy` collects managed skill and directory copies into Git or external sources after comparing their saved common baseline.
  - Collection supports offline previews, conflict diagnostics, retained backups, and recovery after interrupted source writes.
  - Git publication retains whole-checkout commit/push behavior; external completion confirms local source handoff only.
  - Collection preserves affected active links' required paths and file kinds, including orphaned ownership, without restricting content wording.

## [1.1.1] &mdash; 2026-10-07

Git tag `v1.1.1` corresponds to Python package version `1.1.1`; based on `v1.1.0`.

### Fixed

- **Shared checkout skills**: Full automation can receive newly declared skills from existing stale shared checkouts, including when existing consumers are detached or excluded.
  - Validate all declared skills against incoming revisions before advancing shared checkouts.
  - When standalone bootstrap finds an invalid local skill, report the affected skill with a supported update/bootstrap recovery sequence.

## [1.1.0] &mdash; 2026-10-04

Git tag `v1.1.0` corresponds to Python package version `1.1.0`; based on `v1.0.1`.

### Added

- General directory management from Git or external sources, with explicit target roots, link/copy installation, existing publication and preservation contracts, and skill-style automatic update policies.
- **Startup callback duration**: Configure the agent startup callback duration through setup and the standalone installer, retaining the ten-second default and preserving instruction hooks.
  Codex rounds fractional seconds up to an unsigned integer while Claude retains precision.
- Introduce explicit Git timeout option names while retaining the previous CLI names as compatible aliases and preserving saved policy keys.
- **Personal hooks**: Explicit command hook resources for Codex and Claude, with machine-local runtime bindings preserving virtualenv interpreters, group ownership and existing transaction/recovery protections.
  - Saved offline removal uses ownership records without requiring current agent profiles or editable preference stages.
  - Personal registrations remain excluded from automatic full runs.

### Changed

- Expand preservation and validation tests for personal hooks and external directory retries, and native Windows coverage for timed lock contention, exception cleanup, and already-exited processes.

### Fixed

- Reuse shared-checkout fetch results within automatic skill-policy runs while preserving independent policies, attempts, and installation guards, and compare Git history against each reused commit.
- **Startup contention**: Wait for short startup contention and allow validated read-only instruction location snapshots during long configuration-lock holds.
  POSIX CLI readers share the installation lock while update workers remain exclusive.

- Preserve numeric precision in unrelated hook groups when registering or removing AEM hooks, fixing JSON reserialization loss.

## [1.0.1] &mdash; 2026-10-04

Git tag `v1.0.1` corresponds to Python package version `1.0.1`; based on `v1.0.0`.

### Fixed

- **TOML newline comparison**: Compare physical CRLF and LF newlines consistently without discarding explicit carriage-return escapes.
  This prevents false apply, collection, status, and shared merge differences after target serialization or Git checkout conversion.

## [1.0.0] &mdash; 2026-10-03

First stable major release; Git tag `v1.0.0` corresponds to Python package version `1.0.0`.

- **Shared Claude settings**: Allow non-hook JSON preferences to share Claude's settings file with AEM setup and instruction hook groups.
  - Reserve the entire hooks field for agent integration, including during collection, source reception, and explicit replacement; preserve settings on setup removal.

### Added

- Strict JSON application settings with exact numeric comparison, preserving field edits, and the existing staged merge, publication, automation, and recovery workflows.
- Independent per-setting automatic sync schedules that receive shared settings and apply their stages together, with offline previews, failure throttling, and existing conflict preservation.
- Installed-wheel runtime verification for TOML and JSON settings reception, staged edits, application, export, local Git publication, conflict preservation, and detach without development dependencies.

### Changed

- Reorganize contributor guidance into linked architecture, testing, and documentation-authoring guides while retaining development setup and essential preservation rules in CONTRIBUTING.
- Restore basic usage in the bundled AEM skill, organized by task workflows, with command help and local documentation consulted in sequence only when needed.
- **Breaking relative to `1.0.0-rc`:** Full device automation now prepares, receives, and applies settings by default, retaining explicit empty-trigger exclusions and detached items.
  To retain manual-only settings in an existing full-mode configuration:

  1. Disable device automation before upgrading.
  1. Set `trigger = []` in each setting's catalog `update` table before restoring full mode.

  Settings remain opt-in in policies mode.
  See [upgrade guidance](docs/automation/policies.md#upgrading-from-manual-only-settings).
- Clarify that the first final `1.0.0` establishes the stable public contract, while prerelease self-update series retain their compatibility boundaries and graduation to final requires `breaking` permission.

### Fixed

- **Shared Claude settings**: Apply preferences and instruction hooks in one file transaction, revalidating all hook sources before committing.
  Preserve shared preferences when removing multiple or retired agent integrations.

- Reapplying unchanged TOML or JSON settings preserves mixed line endings byte for byte on Windows.
- Settings publication comparisons use each item's saved format, including unselected stages in shared checkouts.
- Disabled agent startup callbacks remain independent of missing or invalid content catalogs.
- Suppress transient Windows console windows for captured Git, self-update worker children, and PowerShell profile discovery while preserving output and process exit handling.

## [1.0.0-rc] &mdash; 2026-10-01

First release candidate of 1.0.0; Git tag `v1.0.0-rc` corresponds to Python package version `1.0.0rc0`.

### Added

- Claude Code integration through the existing agent-profile boundary, preserving unrelated settings and Codex callback behavior.
- Native Windows integration tests for encoded PowerShell hooks, literal-path shell navigation, interprocess locking, process-exit waits, and official skill link refresh.

### Changed

- Expand contributor guidance for designing portable implementations and tests, controlling environment-dependent fixtures, and reporting validation limits when a supported environment is unavailable.

### Fixed

- **Windows link destinations**: Recognize extended drive and UNC spellings as recorded sources for skills, instruction bundles, and official skill checks.
  Preserve raw recovery observations and reject substituted aliases.
- **Windows portability**: Make filesystem, hook metadata, rollback, and timeout tests portable across drives, path separators, JSON escaping, and read-only Git objects.
  Execute prerelease worker tests with a Windows-compatible fake installer.

- **Instruction hook locations**: Clarify metadata to discourage redundant entry reads and resolve references relative to each source document, including nested entries.
  Link installation and metadata fields remain unchanged.

## [1.0.0-beta] &mdash; 2026-10-01

First beta of 1.0.0; Git tag `v1.0.0-beta` corresponds to Python package version `1.0.0b0`.

### Added

- **Prerelease version handling**: Recognize Python `a`/`b`/`rc` and SemVer-style `-alpha`/`-beta`/`-rc` prerelease tags in AEM self-update and prepared release publication.
  - Convert tag labels to Python package notation and treat an omitted subversion as zero in version ordering and tag/package comparisons.
  - Prerelease compatible updates increase only the subversion within the same base version and pre label.
  - Breaking updates may cross series or graduate to final.
  - Final compatible updates retain their existing range and exclude prereleases.
- Optional statement and branch coverage measurement for the existing unittest suite, including Python subprocesses, with terminal, HTML, and JSON reports through the development extra.
- Regression coverage for documentation build hooks, original update-worker failure and continuation paths, and mocked Windows locking and process-exit APIs.
- A standalone verifier for installed wheels without development dependencies, plus standard-library-only installer and copied-worker regression checks.
- **Prepared release publication**: `aem self publish` atomically pushes a prepared clean AEM checkout's current branch and matching release tag to origin.
  It uses the recorded local installation source or an explicit `--checkout`.
  Local release preparation remains explicit in Git; publication is independent of machine/catalog state and offers an offline preview.

### Changed

- Distinguish base local use, contribution environments, isolated builds, and explicit shell/agent setup in installation and validation guidance.

### Fixed

- Recreate documentation output directories on repeated builds despite setuptools directory caching, and preserve existing documentation during build dry-runs.

### Removed

- Remove pre-1.0 versioning exceptions and update guidance from documentation; retain historical release identifiers.

## [0.5.3] &mdash; 2026-10-01

### Fixed

- Store the shared AEM installation lock beside the uv tools directory so uv does not discover it as an invalid tool environment.

## [0.5.2] &mdash; 2026-10-01

### Added

- Version-matched local README, detailed docs, catalog examples, and license resources, located offline with `aem docs` independently of setup or machine configuration.

### Changed

- Move the authoritative compatibility policy into bundled user documentation; keep contribution and release-history references as optional repository links and document the installed documentation strategy.
- **CLI help**: Expand help with selection scope, settings stage locations and field choices, shell navigation requirements, and publication defaults without changing command behavior.
  Define contributor guidance for concise, sufficient installed help.
- **Detailed guides**: Move automation, AEM self-update, and maintenance/recovery guidance into dedicated docs guides.
  Retain core workflows and preservation reminders in the README, and clarify contributor guidance without changing its structure or contracts.
- Official skill contribution guidance prioritizes installed CLI help and authoritative local documentation; streamline `idk-aem` around important operation boundaries, publication scope, and preservation.

## [0.5.1] &mdash; 2026-10-01

### Fixed

- **First publication**: Allow the registered local branch's first publication to a verified empty Git remote, including catalog and settings publication.
  - Authentication/network failures and missing branches in populated remotes remain fatal.
- **Skill backups**: Keep catalog skill replacement and detach backups outside agent discovery roots to prevent duplicate skills.
  Use verified copies and recovery across filesystems while preserving older recovery journals.

## [0.5.0] &mdash; 2026-10-01

### Added

- Staged application TOML settings with Git/external sources, explicit field collection, persistent deletion/release intent, source export, Git publication, conflict resolution, and grouped recovery.
- Settings-aware locate/status and bootstrap `--setting-target` bindings; settings stages and actual files remain outside automatic/full runs.
- `locate --cd` and `catalog locate --cd` enter the selected directory through the Bash, Zsh, or PowerShell setup integration; standalone use prints the directory path.

### Changed

- Contributor guidance requires reviewing and updating affected official skill guidance alongside user-facing changes; the `idk-aem` skill now covers directory navigation with `locate --cd`.

## [0.4.2] &mdash; 2026-10-01

### Fixed

- **Instruction callback waits**: Wait for installation-lock contention within the same five-second budget as configuration-lock contention.
  Previously, callbacks stopped immediately when another AEM command held the installation lock.

## [0.4.1] &mdash; 2026-10-01

This release preserves existing setup behavior and adds the official skill as an ancillary integration.

### Added

- **Official operations skill**: Official `idk-aem` skill for AEM user operations, authored at `skills/idk-aem/SKILL.md` and included in wheel and source distributions.
  Self-update validates owned skill links and local source edits before package replacement, then verifies or refreshes links through the fresh CLI with separate stage results.

### Changed

- **Official skill lifecycle**: Agent setup attempts the official skill link after core integrations and machine selection storage, reporting recoverable skill failures separately without failing setup.
  - Agent removal also removes unchanged owned official links; changed links, edited sources, and substituted copies are preserved and released from ownership.
  - User catalog installation and content editing remain independent of the official skill.

## [0.4.0] &mdash; 2026-10-01

This release requires catalog v2 and changes CLI parsing and default report formatting.
Follow the [catalog transition instructions](docs/removed-interfaces.md#catalog-v2-transition) before upgrading existing installations.

### Changed

- **Breaking:** Require catalog `version = 2`, named `sources` with explicit Git/external types, one `source` reference per item, and nested skill/instruction installation tables.
  - Catalog update triggers accept only event arrays; `[]` disables automatic execution, including inherited exclusions in full mode.
  - Machine format/policies, state version 2, policy JSON and callbacks retain their contracts; saved-state maintenance remains available with old catalogs.
  - Named checkout identities are retained; direct-declaration or relocated installations require manual detach and explicit reattachment/replacement, with old contents and backups preserved.

  See [transition instructions](docs/removed-interfaces.md#catalog-v2-transition).
- **Breaking:** Ordinary CLI commands now print human-readable fields and indented lists by default, including redirected stdout.
  Add the global `--json` option before the command to retain the existing JSON report schema; installed startup and instruction callbacks continue to emit JSON automatically.
- **Breaking:** Replace argparse with Click command groups and consistent option scope.
  - Place global `--config` and `--json` before the command, for example `aem --json status`.
  - Abbreviated long options are rejected, and invalid numeric CLI durations now exit `2` as usage errors before configuration reads or filesystem effects.
- Centralize CLI configuration/locking, report output, and operational error handling while keeping command callbacks and reusable core operations separate.
- **Ignored checkout contents**: Allow Git-ignored runtime files in prepared checkouts during bootstrap, apply, and content/catalog updates.
  Ignored files alone no longer mark content checkouts dirty.
  - Fast-forwards preserve local ignored files by refusing incoming path collisions.
  - Directory links, copies, and detach retain ignored regular contents; installed-copy local edits and unsupported nested links/special files remain protected.

## [0.3.0] &mdash; 2026-09-30

Existing configurations retain policy-driven automation by default; full automation requires explicit opt-in.

### Added

- **Device automation modes**: Installer/setup-selected modes (`off`, `policies`, `full`), a unified event/preview command, and sequential full runs with shared throttling.
  Full runs proceed through tool replacement, fresh-CLI catalog refresh, and eligible content preparation/update/application.
  Full runs preserve explicit manual exclusions and detached installations, stop later stages on failure, and retain the existing live-link effects of shared checkouts.
- Opt-in machine-owned catalog automatic triggers configured through bootstrap/setup options, independent attempt throttling, `catalog auto`, and validated catalog refresh before startup skill policies.
- **AEM self-update modes**: Installer-selected `off`, `compatible`, and `breaking` AEM self-update modes, release-tag updates queued after startup exits, and independent `self status` / `self update` commands.
  Updates validate release metadata, use an external worker after the requesting process exits, and serialize replacement across configurations sharing an installation.
- Changelog with release history and contributor guidance for maintaining release notes.
- Git-delivered catalogs registered through bootstrap repository/path arguments, with automatic machine binding and separate checkouts.
- Explicit `catalog status`, `locate`, `update`, and `publish` commands, including validation before catalog updates and offline publication previews.

### Changed

- Automation settings can be changed through configuration-only `setup` calls without registering integrations or rewriting shell profiles.
- Require validation across connected command workflows, including the distinction between installed content and editable source checkouts.

## [0.2.0] &mdash; 2026-09-29

This release includes incompatible installation and CLI changes.
See [Removed interfaces and existing installations](docs/removed-interfaces.md) for replacements and migration precautions.

### Added

- Shared Git checkouts through named catalog repositories, with validation of all declared skills and protection of active links before updates.
- Composable automatic skill update policies, per-skill attempt throttling, and an `auto` command for externally supplied startup or interval events.
- Instruction bundles from Git repositories or external folders, with direct entry-document links and Codex hooks that report saved reading locations.
- Repeatable machine setup and a uv-based installer, with Bash, Zsh, PowerShell, and Codex startup integrations and brief startup update reports.
- `locate` for saved skill/instruction installations and catalog source paths, including explicit source lookup for editing.
- `publish` to commit and push selected catalog sources by shared repository, with offline preview and retryable push failures.
- MIT license and a package-level compatibility policy covering commands, catalogs, generated configuration, and existing integrations.

### Changed

- **Breaking:** Installation requires state version 2, without automatic conversion of version-1 installations.
  - Maintenance commands can still inspect, detach, recover, and remove saved integrations using known version-1/version-2 ownership records independently of current installation declarations.
- Bootstrap accepts a positional catalog and external-folder bindings; explicit catalog and machine path overrides remain supported.
- Separate the configuration specification and command reference from the README workflows.

### Removed

- **Breaking:** Source-local `links.conf`, machine `[sources]`, legacy source bootstrap options, and partial Codex configuration merging; the catalog is the only content declaration format.
- **Breaking:** The `codex-hook` alias and generated instruction-guide upgrade path; instruction callbacks use `agent-hook NAME --agent codex` and direct entry links.
- **Breaking:** `sync --min-interval` and configuration-wide throttling; explicit sync is unthrottled, while automatic updates use per-skill catalog policies.

## [0.1.0] &mdash; 2026-09-26

### Added

- Initial agent environment manager with a user-owned TOML skill catalog and Git delivery independent of upstream repository manifests.
- Bootstrap, update, apply, sync, status, detach, and recovery commands with JSON output and offline installation from prepared checkouts.
- Direct skill links and explicit copies, ownership tracking, conflict adoption/replacement, retained backups, and journaled per-target recovery.
- Conservative Git updates that reject local changes and divergent histories and protect active skill link sources.
- Linux/WSL and native Windows path handling, with Python 3.11 or later and Git required.
- Legacy source-local `links.conf` delivery and partial Codex configuration merging, retained alongside the initial catalog workflow.

[Unreleased]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-rc.1...HEAD
[1.3.2]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.1...v1.3.2
[2.0.0-rc.1]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.8...v2.0.0-rc.1
[2.0.0-beta.8]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.7...v2.0.0-beta.8
[2.0.0-beta.7]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.6...v2.0.0-beta.7
[2.0.0-beta.6]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.5...v2.0.0-beta.6
[2.0.0-beta.5]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.4...v2.0.0-beta.5
[2.0.0-beta.4]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.3...v2.0.0-beta.4
[1.3.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0...v1.3.1
[2.0.0-beta.3]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.2...v2.0.0-beta.3
[2.0.0-beta.2]: https://github.com/mirinae3145/agent-env-man/compare/v2.0.0-beta.1...v2.0.0-beta.2
[2.0.0-beta.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0...v2.0.0-beta.1
[1.3.0]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0-rc.2...v1.3.0
[1.3.0-rc.2]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0-rc.1...v1.3.0-rc.2
[1.3.0-rc.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0-beta.3...v1.3.0-rc.1
[1.3.0-beta.3]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0-beta.2...v1.3.0-beta.3
[1.3.0-beta.2]: https://github.com/mirinae3145/agent-env-man/compare/v1.3.0-beta.1...v1.3.0-beta.2
[1.2.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0...v1.2.1
[1.3.0-beta.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0...v1.3.0-beta.1
[1.2.0]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0-rc.3...v1.2.0
[1.2.0-rc.3]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0-rc.2...v1.2.0-rc.3
[1.2.0-rc.2]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0-rc.1...v1.2.0-rc.2
[1.2.0-rc.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0-rc...v1.2.0-rc.1
[1.2.0-rc]: https://github.com/mirinae3145/agent-env-man/compare/v1.2.0-beta...v1.2.0-rc
[1.2.0-beta]: https://github.com/mirinae3145/agent-env-man/compare/v1.1.1...v1.2.0-beta
[1.1.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/mirinae3145/agent-env-man/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/mirinae3145/agent-env-man/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/mirinae3145/agent-env-man/compare/v1.0.0-rc...v1.0.0
[1.0.0-rc]: https://github.com/mirinae3145/agent-env-man/compare/v1.0.0-beta...v1.0.0-rc
[1.0.0-beta]: https://github.com/mirinae3145/agent-env-man/compare/v0.5.3...v1.0.0-beta
[0.5.3]: https://github.com/mirinae3145/agent-env-man/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/mirinae3145/agent-env-man/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/mirinae3145/agent-env-man/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/mirinae3145/agent-env-man/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/mirinae3145/agent-env-man/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/mirinae3145/agent-env-man/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/mirinae3145/agent-env-man/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/mirinae3145/agent-env-man/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/mirinae3145/agent-env-man/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mirinae3145/agent-env-man/tree/v0.1.0
