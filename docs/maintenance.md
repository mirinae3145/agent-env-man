# Maintenance and recovery

Use this guide when installation encounters a conflict, an operation is interrupted, or you want to release ownership or remove AEM.
It also covers changing a Git source's name or repository under existing installations.
Keep saved state and backups: they identify owned targets and support recovery without overwriting later edits.
See [Commands](commands.md) for complete options and [Removed interfaces](removed-interfaces.md) for existing-installation upgrade precautions.

## Conflicts and detach

AEM refuses unmanaged targets and locally modified copies unless explicitly authorized:

```bash
aem apply --item report --adopt     # Record matching existing content.
aem apply --item report --replace   # Back up and replace a conflict.
aem detach report                  # Keep contents and release ownership.
aem detach personal:bundle personal:entry
```

### Copy verification failures

Copy installation and link detach verify both the staged copy and the source before replacing the target.
A source-change error means the source changed since inspection; retry after it becomes stable.
A copied-payload or materialized-copy mismatch means the source still matched the inspected baseline but the staged copy did not; check copied contents and whether the destination filesystem preserves executable permission bits on POSIX files and directories.
Verification failure leaves the existing target and ownership intact; `--replace` does not bypass this check.

For a payload whose source permission modes cannot be reproduced, explicitly select catalog [best-effort preservation](configuration/payload.md#permission-preservation), preview, then apply.
Review reported permission differences: successful copying does not guarantee script execution or preservation of source access restrictions.
Best-effort does not suppress content damage, source changes, or later edits to installed permissions.

### Backup locations

Replacement backups are stored according to the target type.

| Target | Backup location |
| --- | --- |
| Catalog skill | `<machine-file>.state/skill-backups/<target-name>-<id>`, outside skill discovery roots. |
| Official integration skill | `<machine-file>.state/setup-backups`, outside skill discovery roots. |
| Other installed targets | `<target>.aem-backup-<id>`. |

Skill backups preserve previous contents or link identity and support recovery across filesystems.
Existing sibling backups are preserved; move reviewed old skill backups outside discovery roots if they appear as duplicate skills.

### Backup accumulation and manual cleanup

AEM creates a backup only when a write changes the target's content, and it never deletes backups itself.
A settings file therefore gains one `<target>.aem-backup-<id>` per changing apply, and the files keep accumulating until you remove them.
Many backups created within minutes usually mean something other than `aem apply` is writing the profile, for example a test run or script pointed at a real configuration directory.

Remove backups by hand only after checking:

1. `aem recover` has nothing to do: the `pending` field in `<machine-file>.state/state.json` is `null`. A pending journal names the backups it needs.
2. The backup is not the only copy of content you still want: compare it with the live file, for example `diff <(python -m json.tool OLD) <(python -m json.tool LIVE)`.
3. Keep at least the newest backup of each day, and every backup from before a change you may want to undo.

Review the file list before deleting, and delete only the paths you reviewed.

### Detach and reattach

A directory item owns its entire subtree; local additions count as modifications.
Detach materializes links, preserves copies, and records a tombstone to prevent automatic reinstall.
General directories use these same preservation rules; `detach NAME` releases the single `NAME:directory` item without collecting its contents into the source.
After moving the preserved target aside, explicitly reattach with `aem apply --item report --reattach`.
Detaching instructions retains hook configuration and locator records for the preserved copy; disable the retained hook in Codex if no longer wanted.

## Interrupted operations and recovery

Recovery uses saved journals to restore interrupted replacements without overwriting later user edits.

### Recover an interrupted replacement

Apply preflights selected items and journals each replacement before changing targets.
Transactions are per target: earlier successful items can remain installed if a later item fails.
After an interruption, inspect `status` and run `recover`.
Recovery refuses to overwrite later user edits; keep state and backups.
Never delete state to bypass ownership conflicts or unsupported state versions.

### Maintenance with old configuration

Even when old or unknown machine fields block installation, `detach`, `recover`, `locate`, and removal-only `setup --remove-*` use saved ownership independently.
Offline `status` falls back to saved IDs and target observations.
These maintenance paths support state versions 1 and 2, preserving the original version and unknown fields without automatic migration.

## Git updates and payload limits

Updates preserve checkout edits and validate the payload consumed by every affected installation.

- **Checkout edits**: Git updates never stash, reset, rebase, commit, or push automatically.
  They reject tracked changes, nonignored untracked files, unfinished operations, local-ahead/divergent history, wrong branches, and checkout identity changes.
- Git-ignored regular files such as `__pycache__` may remain in managed checkouts; an incoming revision that would overwrite them is refused without deleting the local files.
- Ignored files remain visible through directory links and are included in directory copies and detach, which preserve the complete payload except root Git metadata.
- Changes made inside an installed copy, including newly generated caches, still count as local modifications and prevent automatic replacement.

### Collect copy edits

For managed skill/directory/instruction copies, explicit [copy publication](commands/publish.md) can preserve those changes in the source and advance their common baseline; otherwise intentional replacement remains explicit.
Interrupted copy collection is recovered with `aem recover`, using the source-group journal and retained backups outside the source root; later source/stage/backup edits stop recovery.

### Payload limits

Updates also guard active link sources and instruction entries against removal or unsupported type changes, even after declarations disappear.
Nested payload symbolic links are accepted only in general directories on POSIX, where the [directory policy](configuration/directories.md#directoriesname) preserves them by default; junctions, other special files, and submodules remain unsupported.
Saved link policy permits detach and recovery after the catalog disables the option or becomes unavailable; referent contents are never copied.
Portable copy metadata is preserved; platform-specific ACLs, alternate streams, and power-loss atomicity are outside the guarantee.

## Source name and repository changes

A catalog edit to a Git source affects existing installations according to what changed.
The source name sets the checkout path, `CHECKOUT_ROOT/.aem-repositories/NAME`, and the declared repository must equal the checkout's `origin`.
Use the diagnostic to identify which part of the source declaration changed.

| Change in `sources.NAME` | Diagnostic | Existing installations |
| --- | --- | --- |
| Name | `path or mode changed; detach before reconfiguration` | Detached, then reattached from the new checkout. |
| Repository, under the same name | `origin differs from the registered Git URL` | Left in place while the checkout is replaced. |
| URL form of the same repository | `origin differs from the registered Git URL` | Left in place while the checkout's `origin` is corrected. |

Both URL changes produce the same refusal, so choose between them by whether the new URL reaches the same repository.
The `origin` check runs when `bootstrap` or `update` visits the checkout, or when `apply` installs content from it.
An `apply` that selects only settings can still write the current stage to the application file while the URLs differ.
Checkouts and saved ownership are device-local, so each machine that uses the catalog carries out the procedure itself.

### Deliver the catalog edit

At the catalog delivery step in each procedure, use the row for the machine's [catalog binding](commands/catalog.md#catalog-binding).

| Binding | Where the change is made | How another machine receives it |
| --- | --- | --- |
| Direct local file | Edit the bound TOML file in place. | Make the edit available at that machine's bound path through the normal file-sharing process. |
| Local copy (`--catalog-copy`) | Edit the external original, or edit the managed copy and run `aem catalog publish --from-copy` to write it back to the original. | Once the original is available locally, run `aem catalog update` to refresh the managed copy. |
| Git | Edit the catalog checkout and run `aem catalog publish -m "Update Git source"` to commit and push. | Run `aem catalog update` to receive the commit. |

If you edited the external original on a machine bound to a local copy, run `aem catalog update` there too.

### Rename a source

A rename gives the source a new checkout path, so detach its installed items before changing the catalog.
Detach turns links into regular copies, and a retained personal hook group keeps running its script in the old checkout.
Installed content therefore stays usable between these steps, which differ between machines only in catalog delivery:

1. List the source's consumers while the catalog still declares the old name.
   `aem --json locate source:OLD --source` reports them as `members`.
1. Detach each consumer's installed items.
   Skills, directories, settings, and personal hooks use their catalog names.
   An instruction uses `NAME:bundle` and `NAME:entry`, which include its hook record.
   Publish wanted edits in installed copies first, because [publication](commands/publish.md) never collects detached content.
1. [Deliver the catalog edit](#deliver-the-catalog-edit) after detaching the affected items on that machine.
   Catalog publication and update check the proposed paths against saved ownership.
1. Run `aem bootstrap` to clone the source under its new name.
   Bootstrap refuses a Git catalog checkout that still holds uncommitted edits.
1. Preview and reattach skills, directories, instructions, and personal hooks with explicit selections.
   A link that detach materialized is now a regular copy, so reattaching it needs `--replace`, which retains a backup.
   A detached copy that still matches the source accepts `--adopt` instead.
   Reattaching an unchanged personal hook group rewrites it in place.
1. For a setting, preview with `aem apply --item NAME --reattach --dry-run`.
   If it reports conflicting fields, compare the stage with the application file and put any values you want to keep in the stage.
   Preview again and reattach with the same selection.
   Use `--replace` on that setting only if you intend to overwrite conflicting application values with the staged ones.

For a skill `report` and an instruction `personal` from source `tools`, a machine receiving a Git catalog runs the following commands.

```bash
aem --json locate source:tools --source
aem detach report personal:bundle personal:entry
aem catalog update
aem bootstrap
aem apply --item report --item personal:bundle --item personal:entry --reattach --replace --dry-run
aem apply --item report --item personal:bundle --item personal:entry --reattach --replace
```

The old checkout stays at its former path, as [old checkouts and saved records](#old-checkouts-and-saved-records) describe.

### Replace the repository under the same name

The name and every path stay the same, so nothing is detached.
Catalog publication and update accept the new URL, but the existing checkout still has the old `origin`.
Replace the checkout and receive any shared settings before applying the change.

1. [Deliver the catalog edit](#deliver-the-catalog-edit) for the machine's binding.
1. Move the old checkout out of `CHECKOUT_ROOT/.aem-repositories/NAME`, after checking [what depends on it](#old-checkouts-and-saved-records).
   Until the next step finishes, links into the checkout are broken and hook scripts in it are missing.
1. Run `aem bootstrap`, which clones the new repository at the same path after validating every declared consumer in it.
   Links now expose the new content, but existing settings stages still hold their previous values.
1. For each managed setting from this source, run `aem update NAME` to receive the new shared values into its stage.
   Resolve any [shared settings conflicts](settings-management/conflicts-and-recovery.md#resolve-shared-conflicts) before applying.
1. Run `aem apply --dry-run`, inspect the plan, then run `aem apply` to write the staged settings and refresh copies.
   If a copy has local edits, compare them before selecting that item with `--replace`.

A personal hook's registered command names the same script path, so its group needs no change.

### Change only the URL form

When the new URL reaches the same repository, such as HTTPS replaced by SSH, the checkout and installations stay as they are.
Catalog publication and update accept the change.
Until the checkout's `origin` is corrected, `status` reports the mismatch on its source rows.
Installed items keep working in the meantime, and these steps correct the `origin`:

1. [Deliver the catalog edit](#deliver-the-catalog-edit) for the machine's binding.
1. Set the checkout's `origin` to the URL that the catalog declares:

   ```bash
   git -C CHECKOUT_ROOT/.aem-repositories/NAME remote set-url origin NEW_URL
   ```

1. Run `aem bootstrap`, which validates the checkout and records the new URL.

### Old checkouts and saved records

A source change leaves the following behind:

- **Old checkouts**: AEM never moves or deletes a checkout, so a rename leaves `CHECKOUT_ROOT/.aem-repositories/OLD` in place.
  Before moving or removing a checkout, look for what depends on it outside AEM's records.
  Examples are linked worktrees, whose Git data lives in the checkout, and tools that load files from it by path.
  Branches, tags, stashes, and unpushed commits can also exist only there.
- **Retained hooks**: A detached personal hook group runs the script in the old checkout until it is reattached.
  Keep the checkout at least until then.
- **Saved records**: State keeps its record of the old source name, which `status` does not show and no command removes.
  AEM does not read it while no declared source has that name, so leave it and do not edit state.

## Remove integrations and uninstall

Release managed content before removing integrations or uninstalling the tool.
Personal hook removal is a separate operation.

### Uninstall AEM

Uninstall in this order.

1. Detach managed agent content, preserving its contents and saved state.
1. Remove integrations with `aem setup --remove-agent codex` and the appropriate `--remove-shell` options.
1. Disable any retained detached instruction hooks.
1. Uninstall the tool with `uv tool uninstall agent-env-man`.

Agent removal also attempts to remove the unchanged official skill link.
Failures are reported separately; changed links, edited official sources, or substituted copies are preserved with their paths reported.

### Personal hook removal

Use `aem hooks remove NAME --dry-run`, then the same command without preview to remove only unchanged saved personal groups.
It works without the catalog or runtime and preserves other groups and Claude preferences.
Detach retains groups and does not copy scripts; keep their source/runtime available.
Recovery retains the existing later-user-edit protection.
See [Personal hooks](personal-hooks.md).
