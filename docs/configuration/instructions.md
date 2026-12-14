# Instruction bundle configuration

Catalog `instructions.NAME` declarations select a document bundle, its global entry, and installation destinations.
This reference defines their fields and ownership; the [instruction walkthrough](../instruction-bundles.md) provides installation steps.

## Declaration fields

Each instruction declaration selects the source bundle and its installation settings.

| Field | Type | Requirement/default |
| --- | --- | --- |
| `source` | String | Required name of a Git or external source in `sources`; a used external source requires a machine path binding. |
| `exclude` | Array of strings | Additional [payload exclusions](payload.md#payload-exclusions); defaults to `[]`. |
| `subdir` | String | Bundle directory under the source; defaults to `"."`. |
| `entry` | String | Required relative path to a regular entry document inside the selected bundle directory. |
| `on_unavailable` | String | Optional `"warn"` or `"block_prompt"`. See [availability policy](#availability-policy) for the default transition. |
| `install` | Table | Optional `bundle` and `entry` tables defined in this section. |

The optional `install.bundle` table accepts these fields:

| Field | Type | Requirement/default |
| --- | --- | --- |
| `root` | String | Machine root for bundle installation; omission uses `<machine-file>.bundles`. |
| `destination` | String | Relative bundle destination; defaults to the instruction name. |
| `mode` | String | `"link"` by default, or `"copy"`; machine `modes.NAME` overrides this value. |
| `shared` | Boolean | `false` by default; `true` installs one bundle for the selected agents. |

The optional `install.entry` table accepts these fields:

| Field | Type | Requirement/default |
| --- | --- | --- |
| `root` | String | Machine root for the global entry and hook file; omission uses selected agent roots. |
| `destination` | String | Relative global entry destination; defaults to the agent's entry filename (`AGENTS.md` for Codex). |

The global entry always remains a link, regardless of the bundle mode.

## Availability policy

A bundle has one policy across machines and named instances.
The callback checks the saved installation and opens the entry for reading.
It cannot verify that the client loaded it or check every referenced document.

| Selection | Failed check |
| --- | --- |
| Omitted in 2.0 betas | Retains the [beta callback behavior](../commands/automation.md#agent-hook), including the Codex stop request for the startup turn. |
| `"warn"`, also the default from the first 2.0 release candidate or final | Sends a warning to the client and model without rejecting prompts when the policy is known. |
| `"block_prompt"` | Requires successful startup and a fresh check on each submission delivered to the prompt hook. |

Only Codex CLI 0.177.4 qualifies for `block_prompt`.
Claude Code 2.1.346 can accept truncated JSON as text, so no Claude Code version currently qualifies.
An unsupported destination prevents the selected installation.
Upgrade every reader before adding this field to a shared catalog.
Before downgrading, remove the field and reapply with the newer AEM following the [migration steps](../instruction-bundles/install.md#changing-the-availability-policy).

## Installation and ownership

An explicit `install.entry.root` selects one destination; without it at least one machine agent must be selected.
Bootstrap supplies `roots.agent`, but an instruction declaration must either refer to it or use an agent binding.
Codex and Claude use their respective entry filenames and hook formats.

An instruction creates `NAME:bundle`, `NAME:entry`, and `NAME:hook` ownership IDs.
A linked bundle exposes the original entry; a copied bundle links the global entry to the installed copy.
The hook owns one group per registered event under the entry root and resolves the same installed reading tree.

Copied bundles stay usable without their external source; explicit apply refreshes them while protecting local edits.
Instruction-specific automatic policies are not supported.
Explicitly selected full device automation may prepare, update, and apply instruction bundles, while preserving detached groups.
Changing a managed source path, target path, or mode requires detach before reconfiguration.
AEM does not interpret document contents, reading order, or applicability.

See the [instruction walkthrough](../instruction-bundles.md) and [catalog v2 transition](../removed-interfaces.md#catalog-v2-transition).

## Shared installation

Set `install.bundle.shared = true` to install one bundle for all agents selected by the declaration.
Its target uses the unsuffixed `destination` under the chosen bundle root; its ownership ID is always `NAME:bundle`.
Without this option, each agent keeps its separate bundle target and ownership.
An explicit `install.entry.root` still selects only one agent, even with sharing enabled.

Each agent retains its own global entry link, hook group, and entry/hook ownership IDs.
Both link and copy modes point these entries through the shared bundle, so their reading trees stay consistent after bundle detach.
Named instances participate like the default agent destinations.
`publish` collects the shared copy once.
The [shared-copy example](../instruction-bundles/variants.md#share-one-copy-between-agents) shows setup and transition steps.

Applying through one agent can refresh content used by every consumer of the shared bundle.
Detach the shared bundle without `--agent` to release all consumers; individual entries can still be detached independently.
Full automation skips the shared instruction group when any component is detached.
Changing the sharing setting on an existing installation requires explicit detach and reattachment; AEM preserves old copies instead of merging their edits.
