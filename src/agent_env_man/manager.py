"""Explicit ownership and per-target transactions; delivery lives elsewhere."""

from copy import deepcopy
from dataclasses import dataclass, replace, field
import os
from pathlib import Path
import shutil
import json
import stat
import tempfile
import uuid

from .agents import profile, suffix, product_name, instruction_definition
from .git_source import Git, now
from .instruction_policy import default_policy, installed_policy, readable_entry, prepare_policy
from .model import Config, MachineFile, Error, Item, identifier, overlaps, relative
from .progress import operation, step
from .payload_links import CopyCleanupError, options as payload_options, replace as replace_link_entry, remove as remove_link_entry
from .payload_policy import saved as saved_policy, preservation_paths, retention, park, restore_retained
from .storage import State, copy_payload, exists, fingerprint, observation, remove, saved_path, link_matches


@dataclass
class Plan:
    item: Item
    before: dict
    record: dict
    change: bool
    content: bytes | None = None
    materialize: Path | None = None
    records: dict = field(default_factory=dict)
    peers: list = field(default_factory=list)
    delete: bool = False


def instruction_status(record):
    """Report registration separately from ownership, including retained hooks."""
    result = {'trust': 'unknown', 'installed_on_unavailable': None}
    if not record:
        return dict(result, registration='missing')
    try:
        target = saved_path(record['target'])
        if not exists(target):
            return dict(result, registration='missing')
        if installed_policy(record) == 'block_prompt' and (
                record.get('on_unavailable') != 'block_prompt' or not record.get('hook_generation')
                or 'UserPromptSubmit' not in record.get('additional_hook_groups', {})):
            return dict(result, registration='unverified')
        if not profile(record['agent']).current(target, record['hook_marker'], record['hook_group'],
                                                 additional_groups=record.get('additional_hook_groups')):
            return dict(result, registration='changed')
        return dict(result, registration='registered', installed_on_unavailable=installed_policy(record))
    except (Error, OSError, ValueError, KeyError, TypeError):
        return dict(result, registration='unverified')


class Manager:
    def __init__(self, config: MachineFile, state: State):
        self.config, self.state = config, state

    def delivery_source(self, source):
        if source.git and source.branch is None:
            branch = self.state.data["sources"].get(source.name, {}).get("branch")
            if not branch:
                raise Error(f"{source.name}: run bootstrap to prepare the checkout and record its default branch")
            return replace(source, branch=branch)
        return source

    @operation('Preparing sources')
    def prepare_skills(self, names=(), *, timeout=30, defer_payloads=False):
        """Clone listed repositories, validating consumers before publishing a checkout.

        Clone success does not install anything. Existing checkouts are checked
        in place and never reset or pulled by bootstrap.
        Full automation may defer skill, directory, settings, and personal-hook
        payload validation in existing checkouts until validated delivery
        succeeds, so new declarations can refer to incoming paths.
        """
        self.state.ready()
        sources = self.config.sources
        if set(names) - sources.keys():
            raise Error("Unknown catalog source selection")
        self.check_destinations([i for s in sources.values() for i in self.config.declarations(s)])
        report, failed = [], False
        groups = {}
        for name, source in sources.items():
            groups.setdefault(source.path, []).append((name, source))
        for members in groups.values():
            selected = [(name, source) for name, source in members if not names or name in names]
            if not selected:
                continue
            name, source = members[0]
            step("Preparing source", name)
            temporary = None
            try:
                inspected = {}
                def inspect_payload(path, **policy):
                    # Consumers of the same tree still validate their own kind
                    # and required entries, but this preparation step reads one
                    # identical-policy payload only once.
                    key = (str(path), json.dumps(policy, sort_keys=True))
                    if key not in inspected:
                        inspected[key] = fingerprint(path, **policy)
                    return inspected[key]
                if not source.git:
                    for _, member in members:
                        for item in self.config.declarations(member):
                            self.payload(item, inspector=inspect_payload)
                    report.extend({"source": n, "status": "external-ready", "path": str(source.path)} for n, _ in selected)
                    continue
                git = Git(timeout)
                created = not exists(source.path)
                source_state = self.state.data["sources"].setdefault(name, {})
                previous_branch = source_state.get("branch") if source_state.get("repository") == source.git else None
                branch = source.branch or previous_branch
                if created:
                    source.path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = Path(tempfile.mkdtemp(prefix=".aem-clone-", dir=source.path.parent))
                    options = ("--branch", branch) if branch else ()
                    git.run(None, "clone", "--single-branch", *options, "--", source.git, str(temporary))
                local_path = temporary or source.path
                if branch is None:
                    branch = git.run(local_path, "symbolic-ref", "--quiet", "--short", "HEAD").stdout
                prepared = replace(source, path=local_path, branch=branch)
                git.clean(prepared)
                # A shared checkout is published only when every declared consumer is valid.
                for skill_name, skill_source in members:
                    item = self.config.declarations(skill_source)[0]
                    if item.kind == "skill":
                        if defer_payloads and not created:
                            continue
                        try:
                            git.skill_descriptor(replace(prepared, name=skill_name), item.relative, exclusions=item.exclusions)
                        except Error as exc:
                            if created:
                                raise
                            raise Error(f"{exc}; bootstrap does not update existing checkouts; "
                                        f"run aem update {skill_name}, then aem bootstrap --item {skill_name}") from exc
                    elif item.kind == "directory":
                        if defer_payloads and not created:
                            continue
                        git.directory_descriptor(prepared, item.relative, preserve_symlinks=item.preserve_symlinks, exclusions=item.exclusions)
                    elif item.kind == "setting":
                        if defer_payloads and not created:
                            continue
                        from .settings import Bundle, metadata_path
                        git.tracked_payload(prepared, item.relative)
                        Bundle.load(local_path / item.relative, metadata_path(local_path / item.relative),
                                    format=self.config._settings[skill_name]["format"])
                        if metadata_path(local_path / item.relative).exists():
                            git.tracked_payload(prepared, item.relative + ".aem.toml")
                    elif item.kind == 'personal-hook':
                        if defer_payloads and not created:
                            continue
                        from .personal_hooks import source_script
                        for member_item in self.config.declarations(skill_source):
                            git.tracked_payload(prepared, member_item.relative)
                            source_script(local_path, member_item.relative)
                    else:
                        git.instruction_descriptor(prepared, item.relative, item.entry, exclusions=item.exclusions)
                    payload = local_path / item.relative
                    if item.kind == "skill" and not (payload / "SKILL.md").is_file():
                        raise Error(f"{skill_name}: skill path must contain SKILL.md")
                    cursor = payload
                    while cursor != local_path:
                        if cursor.is_symlink():
                            raise Error(f"Skill source contains a symlink: {cursor}")
                        cursor = cursor.parent
                    inspect_payload(payload, exclude_git=item.relative == ".", **payload_options(item))
                revision = git.run(local_path, "rev-parse", "HEAD").stdout
                if temporary:
                    if exists(source.path):
                        raise Error("Checkout destination appeared while cloning; refusing replacement")
                    os.rename(temporary, source.path)
                    temporary = None
                for skill_name, _ in members:
                    member_state = self.state.data["sources"].setdefault(skill_name, {})
                    member_state.update(repository=source.git, branch=branch, revision=revision, error=None)
                    if created:
                        member_state.update(last_fetch=now(), observed_revision=revision)
                # Keep checkout identity independently of consumer membership.
                # Catalog v2 Git checkouts use the named source as their basename.
                named = self.config.named_source(source.path.name)
                if named is not None and named.path == source.path and named.git == source.git:
                    self.state.data['sources'].setdefault(named.name, {}).update(
                        repository=source.git, checkout=str(source.path), branch=branch)
                for skill_name, _ in selected:
                    report.append({"directory" if skill_name in self.config._directories else "skill": skill_name,
                                   "status": "cloned" if created else "already-prepared", "checkout": str(source.path)})
            except (Error, OSError, ValueError) as exc:
                failed = True
                for skill_name, _ in selected:
                    self.state.data["sources"].setdefault(skill_name, {})["error"] = str(exc)
                    report.append({"directory" if skill_name in self.config._directories else "skill": skill_name,
                                   "status": "failed", "error": str(exc)})
            finally:
                if temporary:
                    shutil.rmtree(temporary)
            for skill_name, _ in selected:
                self.state.data["sources"].setdefault(skill_name, {})["last_attempt"] = now()
            self.state.save()
        from .settings import Settings
        ready_names = {entry.get("skill", entry.get("source")) for entry in report
                       if entry.get("status") in ("cloned", "already-prepared", "external-ready")}
        for name, source in sources.items():
            if not defer_payloads and name in self.config._settings and name in ready_names and (not names or name in names):
                try:
                    report.append(Settings(self).prepare(self.config.declarations(source)[0]))
                except (Error, OSError, ValueError) as exc:
                    failed = True
                    report.append({"setting": name, "status": "failed", "error": str(exc)})
        return report, failed

    def items(self):
        self.config.catalog()
        result = []
        for source in self.config.sources.values():
            result.extend(self.config.declarations(source))
        return result

    @staticmethod
    def matches(item, requested):
        logical = item.source_name if item.kind in ("skill", "directory", "setting", 'personal-hook') else f"{item.source_name}:{item.id.split('@')[0]}"
        return item.key in requested or logical in requested

    def validate_agent(self, agent, *, saved=False):
        profile(agent)
        if product_name(agent) == agent or agent in self.config.doc.get('agents', {}):
            return
        if saved and any(agent in r.get('agents', [r.get('agent')])
                         for r in self.state.data['items'].values()):
            return
        raise Error(f'Agent {agent} is not configured; connect it with setup --agent {agent}')

    def selected(self, requested=(), *, reattach=False, agent=None):
        all_items = self.items()
        # Entry installation includes its directory and hook; selecting a hook
        # likewise needs a usable entry. Flags still require explicit selection.
        requested = set(requested)
        expanded = {i.key for i in all_items if self.matches(i, requested)}
        logical = {i.source_name if i.kind in ("skill", "directory", "setting", 'personal-hook') else f"{i.source_name}:{i.id.split('@')[0]}" for i in all_items}
        requested = expanded | (requested - logical - {i.key for i in all_items})
        for item in all_items:
            if item.key in requested and item.kind in ("instruction-entry", "instruction-hook"):
                requested.update(f"{item.source_name}:{part}{suffix(item.agent)}" for part in ("entry", "hook"))
                requested.add(item.bundle_key or f"{item.source_name}:bundle{suffix(item.agent)}")
        registered = {i.key for i in all_items}
        detached = {k for k, r in self.state.data["items"].items() if r.get("detached")}
        if requested - registered:
            raise Error("Unknown item selection: " + ", ".join(sorted(requested - registered)))
        if reattach and not requested:
            raise Error("--reattach requires explicit --item selections")
        items = [i for i in all_items if not requested or i.key in requested]
        items = [i for i in items if i.kind != 'personal-hook' or i.key in requested]
        items = [i for i in items if reattach or not self.state.data["items"].get(i.key, {}).get("detached")]
        self.check_destinations([i for i in all_items if i.key not in detached])
        if agent is not None:
            self.validate_agent(agent)
            items = [i for i in items if ((i.kind == "directory" and not i.agents) or (i.kind == "setting" and not i.agent and product_name(agent) == agent)
                                         or agent in (i.agents or (i.agent,)))]
        for item in items:
            if item.kind == "setting" and item.agent:
                self.validate_agent(item.agent)
        self.check_destinations(items)
        return items

    def check_destinations(self, items):
        # Include inactive/orphaned ownership, not only the current catalog.
        owners = {k: Path(r["target"]) for k, r in self.state.data["items"].items() if not r.get("detached")}
        stage_roots = {Path(r["stage_root"]).parent for r in self.state.data["items"].values()
                       if r.get("kind") == "setting"}
        if getattr(self.config, "_settings", {}):
            stage_roots.add(self.config.path.parent / (self.config.path.name + ".stages"))
        if any(overlaps(target, root) for target in list(owners.values()) + [i.target for i in items]
               for root in stage_roots):
            raise Error("Managed targets must be separate from settings stages")
        skill_roots = {i.target.parent for i in items if i.kind == "skill"}
        skill_roots.update(Path(r["target"]).parent for r in self.state.data["items"].values()
                           if r.get("kind") == "skill")
        if any(overlaps(root, self.config.state_dir) for root in skill_roots):
            raise Error("Skill roots must be separate from manager state and backups")
        for item in items:
            old = self.state.data["items"].get(item.key)
            if item.kind == "instruction":
                for record in self.state.data["items"].values():
                    if record.get("source_name") != item.source_name or record.get("detached"):
                        continue
                    if record.get("kind") == "instruction":
                        shared = bool(record.get("shared_bundle"))
                    elif record.get("kind") in ("instruction-entry", "instruction-hook"):
                        # Removed bindings can leave live consumers outside the
                        # current declarations, even after the bundle detaches.
                        shared = record.get("bundle_key") is not None
                    else:
                        continue
                    if shared != item.shared_bundle:
                        raise Error(f"{item.key}: bundle sharing changed; detach before reconfiguration")
            if (old and not old.get("detached") and item.kind in ("instruction-entry", "instruction-hook")
                    and old.get("bundle_key") != item.bundle_key):
                raise Error(f"{item.key}: bundle ownership changed; detach before reconfiguration")
            if old and not old.get("detached") and (old["target"] != str(item.target) or old["mode"] != item.mode
                                                    or old["source"] != str(item.source)
                                                    or old.get("link_target", old["source"]) != str(item.link_destination)):
                # A source rename moves the checkout and so the source path; other
                # causes share this refusal, so the guide pointer is conditional.
                raise Error(f"{item.key}: path or mode changed; detach before reconfiguration; "
                            "for a renamed source, see \"Rename a source\" in docs/maintenance.md (aem docs)")
            if (old and not old.get('detached') and item.kind == 'setting'
                    and old.get('agent', '') != item.agent):
                raise Error(f'{item.key}: agent binding changed; detach before reconfiguration')
            for key, target in owners.items():
                if key != item.key and overlaps(item.target, target):
                    other = next((i for i in items if i.key == key), None)
                    old_other = self.state.data["items"].get(key, {})
                    if (item.target == target and item.mode == "agent-hook"
                            and ((other and other.mode == "agent-hook" and other.agent == item.agent)
                                 or (old_other.get("mode") == "agent-hook"
                                     and old_other.get("agent", "codex") == item.agent))):
                        continue
                    from .settings import Settings, shares_hook_file
                    current = {"kind": item.kind, "mode": item.mode, "agent": item.agent,
                               "target": str(item.target),
                               "format": getattr(self.config, "_settings", {}).get(item.source_name, {}).get("format")}
                    peer = dict(old_other)
                    if other:
                        peer.update(kind=other.kind, mode=other.mode, agent=other.agent, target=str(other.target),
                                    format=getattr(self.config, "_settings", {}).get(other.source_name, {}).get("format"))
                    if shares_hook_file(current, peer) or shares_hook_file(peer, current):
                        saved = old if item.kind == "setting" else old_other
                        if saved and saved.get("kind") == "setting":
                            Settings(self).check_hook_ownership(saved)
                        continue
                    raise Error(f"Overlapping targets: {item.key} and {key}")
            owners[item.key] = item.target

    @operation('Inspecting source content', detail=lambda self, item, **options: item.key)
    def payload(self, item, *, observe=False, modes=None, entries=None, inspector=None):
        if item.kind == "setting":
            from .settings import Settings
            Settings(self).source(item)
        root = self.config.sources[item.source_name].path
        if item.kind == 'personal-hook':
            from .personal_hooks import source_script, definition
            source_script(root, item.relative)
            definition(self.config, item)
        # Intermediate source symlinks would bypass directory-tree validation.
        cursor = item.source
        while cursor != root:
            if cursor.is_symlink():
                raise Error(f"Source path contains a symlink: {cursor}")
            cursor = cursor.parent
        if item.kind == "skill" and (not item.source.is_dir() or not (item.source / "SKILL.md").is_file()):
            raise Error(f"{item.key}: skill path must be a directory containing SKILL.md")
        if item.kind == "directory" and not item.source.is_dir():
            raise Error(f"{item.key}: source must be a directory")
        if item.kind in ("instruction", "instruction-hook"):
            if not item.source.is_dir() or not (item.source / item.entry).is_file():
                raise Error(f"{item.key}: instruction bundle needs a regular entry document: {item.entry}")
        if item.kind == "instruction-entry" and not item.source.is_file():
            raise Error(f"{item.key}: instruction entry must be a regular file")
        inspect = inspector if inspector is not None else observation if observe else fingerprint
        options = {"modes": modes} if observe else {}
        if entries is not None:
            options['entries'] = entries
        result = inspect(item.source, exclude_git=item.kind in ("skill", "directory", "instruction", "instruction-hook") and item.relative == ".", **options, **payload_options(item))
        if observe and result["kind"] not in ("file", "directory"):
            raise Error(f"Payload changed during inspection: {item.source}")
        return result

    def locate_agents(self, name, *, source=False):
        """List real destinations without requiring a catalog for saved work."""
        records = [r for r in self.state.data['items'].values() if r.get('source_name') == name]
        if not source and any(r.get('kind') == 'directory' for r in records):
            return [None]
        candidates = set()
        if not source:
            for record in records:
                if record.get('kind') in ('skill', 'instruction', 'personal-hook'):
                    candidates.update(record.get('agents') or [record.get('agent', 'codex')])
        if not candidates:
            config = Config(self.config.path)
            sources = config.sources
            if name not in sources:
                raise Error(f'{name}: unknown catalog item')
            for item in config.declarations(sources[name]):
                if item.kind == 'directory':
                    return [None]
                if item.kind in ('skill', 'instruction', 'personal-hook'):
                    candidates.update(item.agents or (item.agent,))
        candidates.discard(None)
        if not candidates:
            raise Error(f'{name}: specify --agent (no matching destinations)')
        return sorted(candidates)

    def locate_shared(self, name, agents, *, source=False, target=False):
        """Accept several destinations only when they resolve to the same location.

        Per-agent installation paths may differ while sharing one content root;
        that path is omitted because it would name only one agent's destination.
        """
        results = [self.locate(name, agent, source=source, target=target) for agent in agents]
        common = {key: value for key, value in results[0].items() if key != 'installed_root'}
        if any({key: value for key, value in result.items() if key != 'installed_root'} != common
               for result in results[1:]):
            raise Error(f"{name}: specify --agent ({', '.join(agents)})")
        installed = {result.get('installed_root') for result in results}
        return {**results[0], 'installed_root': installed.pop() if len(installed) == 1 else None}

    def locate(self, name, agent=None, *, source=False, target=False, repo=False):
        """Locate saved content by default, or current catalog source content explicitly.

        Saved locations take precedence even when broken: never silently redirect
        an installed-copy edit to the source. Only a missing record falls back to
        the catalog; instruction callbacks retain their saved-only lookup.
        """
        self.state.ready()
        if repo:
            if target:
                raise Error("--repo and --target are mutually exclusive")
            return self.locate_repository(name)
        if source:
            selected = self.named_source_selection(name)
            if selected is not None:
                return self.locate_source_root(*selected)
        identifier(name)
        from .settings import Settings
        if f"{name}:settings" in self.state.data["items"]:
            if source:
                self.config = Config(self.config.path)
            return Settings(self).locate(name, source=source, target=target)
        if not any(r.get("source_name") == name for r in self.state.data["items"].values()):
            current = Config(self.config.path)
            current.catalog()
            if name in current._settings:
                self.config = current
                return Settings(self).locate(name, source=source, target=target)
        if agent is None:
            agents = self.locate_agents(name, source=source)
            if len(agents) > 1:
                return self.locate_shared(name, agents, source=source, target=target)
            agent = agents[0]
        hook_record = self.state.data['items'].get(f'{name}:hook{suffix(agent)}') if agent else None
        if hook_record and hook_record.get('kind') == 'personal-hook' and not source:
            if target:
                raise Error('--target is supported only for settings')
            path = saved_path(hook_record.get('source'))
            if not path.is_file() or path.is_symlink():
                raise Error('Saved hook source is missing or redirected; inspect status')
            return {'root': str(path.parent), 'entry': str(path), 'hook_file': hook_record['target'],
                    'hook_event': hook_record['hook_event'], 'detached': bool(hook_record.get('detached')),
                    'location': 'source'}
        if target:
            raise Error("--target is supported only for settings")
        if agent is not None:
            self.validate_agent(agent, saved=True)
        if not source:
            record = self.state.data["items"].get(f"{name}:directory")
            if record is not None:
                target = saved_path(record.get("target"))
                linked = record.get("mode") == "link" and not record.get("detached")
                if linked:
                    if not link_matches(observation(target), record.get("source")):
                        raise Error(f"{name}: installed directory link was replaced; inspect status")
                elif record.get("mode") not in ("link", "copy"):
                    raise Error(f"{name}: unsupported saved directory mode")
                elif target.is_symlink():
                    raise Error(f"{name}: saved directory copy was replaced by a link")
                root = target.resolve(strict=True)
                if not root.is_dir():
                    raise Error(f"{name}: saved directory is missing or is not a directory")
                return {"root": str(root), "entry": str(root), "installed_root": str(target),
                        "detached": bool(record.get("detached")), "location": "source" if linked else "copy"}
            record = self.instruction_record(name, agent) if agent else None
            if record is not None:
                return self.locate_instruction(name, agent)
            records = [r for r in self.state.data["items"].values()
                       if r.get("kind") == "skill" and r.get("source_name") == name
                       and agent in (r.get("agents") or [r.get("agent", "codex")])]
            if len(records) > 1:
                raise Error(f"{name}: ambiguous saved skill locations for {agent}")
            if records:
                record = records[0]
                target = saved_path(record.get("target"))
                linked = record.get("mode") == "link" and not record.get("detached")
                if linked:
                    if not link_matches(observation(target), record.get("source")):
                        raise Error(f"{name}: installed skill link was replaced; inspect status")
                elif record.get("mode") not in ("link", "copy"):
                    raise Error(f"{name}: unsupported saved skill mode")
                elif target.is_symlink():
                    raise Error(f"{name}: saved skill copy was replaced by a link")
                root = target.resolve(strict=True)
                self.locate_entry(root, root / "SKILL.md")
                return {"root": str(root), "entry": str(root / "SKILL.md"),
                        "installed_root": str(target), "detached": bool(record.get("detached")),
                        "location": "source" if linked else "copy"}
        config = Config(self.config.path)
        sources = config.sources
        if name not in sources:
            raise Error(f"{name}: unknown catalog skill, directory, instruction bundle, setting or personal hook")
        selected = sources[name]
        items = [i for i in config.declarations(selected) if i.kind in ("skill", "directory", "instruction", 'personal-hook')
                 and (i.kind == "directory" or agent in (i.agents or (i.agent,)))]  # a directory name has one target
        if not items:
            raise Error(f"{name}: no declaration for agent {agent}")
        item = items[0]
        if not selected.path.is_dir():
            raise Error(f"{name}: source is missing; run bootstrap or restore the external folder")
        if selected.git:
            Git().validate(self.delivery_source(selected))
        entry = item.source if item.kind in ('personal-hook', 'directory') else item.source / ("SKILL.md" if item.kind == "skill" else item.entry)
        if item.kind == "directory":
            cursor = entry
            while cursor != selected.path:
                if cursor.is_symlink():
                    raise Error(f"Directory source redirects through a link: {cursor}")
                cursor = cursor.parent
            if not entry.is_dir():
                raise Error(f"{name}: directory source is missing")
        else:
            self.locate_entry(selected.path, entry)
        return {"root": str(item.source.parent if item.kind == 'personal-hook' else item.source), "entry": str(entry), "installed_root": None,
                "detached": False, "location": "source", "repository": selected.git,
                "checkout": str(selected.path) if selected.git else None,
                "members": sorted(n for n, s in sources.items() if s.path == selected.path)}

    def locate_repository(self, name):
        """Locate a current source checkout offline without requiring its payload."""
        selected = self.named_source_selection(name)
        if selected is not None:
            return self.locate_source_root(*selected, repo=True)
        identifier(name)
        sources = Config(self.config.path).sources
        if name not in sources:
            raise Error(f"{name}: unknown catalog skill, directory, instruction bundle, setting or personal hook")
        selected = sources[name]
        members = sorted(n for n, s in sources.items() if s.path == selected.path)
        return self.locate_source_root(selected, members, repo=True)

    def named_source_selection(self, name, *, config=None):
        """Resolve explicit source selectors and bare names that are not items."""
        explicit = name.startswith('source:')
        key = name.removeprefix('source:') if explicit else name
        identifier(key)
        config = config if config is not None else Config(self.config.path)
        consumers = config.sources
        if not explicit and key in consumers:
            return None
        selected = config.named_source(key)
        if selected is None:
            if explicit:
                raise Error(f"Unknown catalog source: {key}")
            return None
        members = sorted(n for n, s in consumers.items() if s.path == selected.path)
        if selected.git and selected.branch is None:
            records = self.state.data['sources']
            branches = {record.get('branch') for n in members
                        if (record := records.get(n, {})).get('repository') == selected.git}
            binding = records.get(selected.name, {})
            if binding.get('repository') == selected.git and binding.get('checkout') == str(selected.path):
                branches.add(binding.get('branch'))
            branches.discard(None)
            if len(branches) > 1:
                raise Error(f"{name}: conflicting recorded source branches; run bootstrap")
            if not branches:
                raise Error(f"{name}: no matching prepared branch record; run bootstrap with a consumer "
                            f"or set sources.{key}.branch explicitly")
            selected = replace(selected, branch=branches.pop())
        return selected, members

    def locate_source_root(self, selected, members, *, repo=False):
        """Validate a named source root without requiring consumer payloads."""
        if repo and not selected.git:
            raise Error(f"{selected.name}: external folder source has no registered Git checkout")
        if not selected.path.is_dir():
            raise Error(f"{selected.name}: source is missing; run bootstrap or restore the external folder")
        if selected.git:
            Git().validate(self.delivery_source(selected))
        return {"root": str(selected.path), "entry": str(selected.path), "installed_root": None,
                "detached": False, "location": "source", "repository": selected.git,
                "checkout": str(selected.path) if selected.git else None, "members": members}

    @staticmethod
    def locate_entry(root, entry):
        """Validate the entry and its ancestry without reading or hashing content."""
        if not root.is_dir():
            raise Error(f"Source directory is missing: {root}")
        cursor = entry
        while True:
            if cursor.is_symlink():
                raise Error(f"Source entry contains a symlink: {cursor}")
            if cursor == root:
                break
            cursor = cursor.parent
        if not entry.is_file():
            raise Error(f"Source entry is missing: {entry}")

    def instruction_record(self, name, agent):
        """Resolve a saved consumer reference, including orphaned agent entries."""
        identifier(name)
        records = self.state.data["items"]
        entry = records.get(f"{name}:entry{suffix(agent)}", {})
        key = entry.get("bundle_key")
        if key is not None:
            record = records.get(f"{name}:bundle")
            if (key != f"{name}:bundle" or not record or not record.get("shared_bundle")
                    or record.get("kind") != "instruction" or record.get("source_name") != name):
                raise Error(f"{name}: saved shared bundle is missing or incompatible; inspect status")
            return record
        record = records.get(f"{name}:bundle{suffix(agent)}")
        if record and not record.get("shared_bundle"):
            return record
        shared = records.get(f"{name}:bundle", {})
        if shared.get("shared_bundle") and agent in shared.get("agents", []):
            return shared
        return None

    def locate_instruction(self, name, agent="codex"):
        """Resolve a saved installation without loading its catalog or fetching sources.

        Managed copies and detached bundles resolve to their installed directory;
        active links must retain their recorded destination.
        """
        self.state.ready()
        record = self.instruction_record(name, agent)
        if not record or record.get("kind") != "instruction":
            raise Error(f"{name}: instruction bundle has not been installed")
        target = Path(record["target"])
        if record.get("detached") or record.get("mode") == "copy":
            saved_path(str(target))
            if target.is_symlink():
                raise Error(f"{name}: copied/detached bundle directory was replaced by a link")
        elif not target.is_symlink() or not link_matches(observation(target), record.get("link_target", record["source"])):
            raise Error(f"{name}: installed bundle link was replaced; inspect status")
        root = target.resolve(strict=True)
        if not root.is_dir():
            raise Error(f"{name}: installed bundle root is not a directory")
        entry = root / relative(record["entry"])
        # Refuse redirected entry paths, including intermediate links.
        cursor = entry
        while cursor != root:
            if cursor.is_symlink():
                raise Error(f"{name}: entry path contains a symlink")
            cursor = cursor.parent
        if not entry.is_file():
            raise Error(f"{name}: original entry document is missing: {entry}")
        return {"root": str(root), "entry": str(entry), "installed_root": str(target),
                "detached": bool(record.get("detached"))}

    def hook_context(self, name, agent="codex", event="SessionStart"):
        """Return location metadata only; personal instruction text stays in AGENTS.md."""
        found = self.locate_instruction(name, agent)
        record = self.state.data["items"].get(f"{name}:entry{suffix(agent)}")
        if not record or record.get("kind") != "instruction-entry" or record["mode"] != "link":
            raise Error(f"{name}: original instruction entry link is not installed")
        target = saved_path(record["target"])
        if not target.is_file():
            raise Error(f"{name}: installed global entry is unavailable")
        if record.get("detached") and target.is_symlink():
            raise Error(f"{name}: detached global entry was replaced by a link")
        destination = record.get("link_target", record["source"])
        if not record.get("detached") and (not target.is_symlink() or os.readlink(target) != destination):
            raise Error(f"{name}: global entry link was replaced; inspect status")
        if found["detached"] and not record.get("detached"):
            # Partial detach keeps the global entry linked to its recorded
            # destination: the original for link mode, or the installed tree
            # for copy mode. Resolve references against that same version.
            source_entry = Path(record.get("link_target", record["source"]))
            source_root = source_entry
            for _ in relative(record["entry"]).parts:
                source_root = source_root.parent
            cursor = source_entry
            while True:
                if cursor.is_symlink():
                    raise Error(f"{name}: live entry source was redirected")
                if cursor == source_root:
                    break
                cursor = cursor.parent
            found.update(root=str(source_root.resolve(strict=True)), entry=str(source_entry.resolve(strict=True)))
        expected = Path(found["entry"])
        if record.get("detached"):
            readable_entry(expected, expected)
            readable_entry(target, target)
        else:
            readable_entry(target, expected)
            if not target.is_symlink() or os.readlink(target) != destination:
                raise Error(f"{name}: global entry link changed during lookup")
        if event == 'UserPromptSubmit':
            return {}
        # Expose reading locations only: after partial detach, installed_root
        # can name a preserved copy that no longer matches the live entry.
        locations = {"root": found["root"], "entry": found["entry"], "global_entry": str(target)}
        context = ("AEM instruction document locations (not instruction contents):\n"
                   + json.dumps(locations, ensure_ascii=True)
                   + "\nThe global_entry field identifies the installed entry file to which these locations apply. "
                   "The entry field identifies its corresponding document location within the bundle; "
                   "root identifies the bundle directory, not necessarily the entry's parent directory. "
                   "These locations do not request another reading of the entry. If its contents are already "
                   "present in your context, do not reread them solely to establish these paths. "
                   "For relative references in the entry, use the parent directory of entry, not the "
                   "installed entry's directory or the working directory. For references in supplemental "
                   "documents, use each referring document's own directory. Use another base only when "
                   "the user documents explicitly specify it. "
                   "Follow those documents for applicability and reading order.")
        return (profile(agent).context(context) if event == 'SessionStart'
                else profile(agent).context(context, event=event))

    def source_observation(self, item, *, modes=None, entries=None):
        return self.payload(item, observe=True, modes=modes, entries=entries)

    def source_matches(self, item, record, *, modes=None):
        if "source_observation" in record:
            actual = self.source_observation(item, modes=modes)
            return actual.get("hash") == record["hash"] and actual == record["source_observation"]
        return self.payload(item) == record["hash"]

    def target_policy(self, item, old=None):
        policy = payload_options(item)
        if old and old.get("permissions") == "best-effort":
            policy["permissions"] = "best-effort"
        return policy

    def recorded_target_matches(self, target, old, *, actual=None):
        if actual is None:
            actual = observation(target, **payload_options(old))
        return actual == old["installed_observation"] if "installed_observation" in old else actual.get("hash") == old.get("hash")

    def permission_record(self, record, source, target, policy, failures=(), *, observed=None, requested=None, actual=None):
        from .permissions import snapshot, differences
        record["installed_observation"] = observation(target, **policy) if observed is None else observed
        if record["installed_observation"].get("hash") != record["hash"]:
            raise Error("Copied payload changed during permission inspection")
        if requested is None:
            requested = snapshot(source, exclude_git=record.get("exclude_git", False), **policy)
        if actual is None:
            actual = snapshot(target, **policy)
        record["permission_differences"] = differences(requested, actual, failures)

    @operation('Planning installation', detail=lambda self, item, **options: item.key)
    def plan(self, item, *, adopt=False, replace=False, reattach=False):
        source_modes, target_modes = {}, {}
        source_observed = self.source_observation(item, modes=source_modes) if item.permissions == "best-effort" else None
        payload_hash = source_observed["hash"] if source_observed is not None else self.payload(item)
        old = self.state.data["items"].get(item.key)
        before_policy = self.target_policy(item, old)
        before = observation(item.target, modes=target_modes, **before_policy)
        if old and old.get("detached"):
            if not reattach:
                raise Error(f"{item.key}: detached; use --reattach")
            if item.mode != "agent-hook":
                old = None
        record = {"source_name": item.source_name, "relative": item.relative, "source": str(item.source),
                  "id": item.id,
                  "target": str(item.target), "mode": item.mode, "hash": payload_hash,
                  "directory": item.source.is_dir(), "detached": False, "kind": item.kind,
                  "exclude_git": item.kind in ("skill", "directory", "instruction", "instruction-hook") and item.relative == ".",
                  "entry": item.entry, "agent": item.agent, "agents": list(item.agents or (item.agent,))}
        record.update(saved_policy(payload_options(item)))
        if item.permissions == "best-effort":
            record["source_observation"] = source_observed
        if item.shared_bundle:
            record["shared_bundle"] = True
            # Removed machine bindings may still have installed callbacks.
            consumers = {r.get("agent") for r in self.state.data["items"].values()
                         if r.get("bundle_key") == item.key and not r.get("detached")}
            record["agents"] = sorted(set(record["agents"]) | (consumers - {None}))
        if item.bundle_key is not None:
            record["bundle_key"] = item.bundle_key
        if item.link_target is not None:
            record["link_target"] = str(item.link_target)
        if item.kind == "directory":
            record["preserve_symlinks"] = item.preserve_symlinks
            record.pop("agent")
            if item.agents:
                record["agent_bound"] = True  # keeps "agents" so --agent finds it in saved state
            else:
                record.pop("agents")
        present = before["kind"] != "missing"
        if item.mode == "agent-hook":
            if item.kind == 'personal-hook':
                from .personal_hooks import definition, render
                marker, event, group = definition(self.config, item)
                content = render(item.target, marker, event, group, None if old and old.get('removed') else old,
                                 adopt=adopt, replace=replace)
                record.update(hook_event=event, shared_settings_format=profile(item.agent).shared_settings_format)
            else:
                generation = prepare_policy(item, self.config.path, old, record)
                marker, group, additional = instruction_definition(item.agent, self.config.path, item.source_name, generation)
                content = profile(item.agent).render(item.target, marker, group, old, adopt=adopt, replace=replace,
                                                    additional_groups=additional)
                record['additional_hook_groups'] = additional
            record.update(hook_marker=marker, hook_group=group)
            changed = not present or item.target.read_bytes() != content
            return Plan(item, before, record, changed, content=content)
        if item.mode == "link":
            correct = link_matches(before, str(item.link_destination))
            if old:
                safe = correct or not present
            else:
                safe = not present or (adopt and correct)
            if not safe and not replace:
                raise Error(f"{item.key}: existing or modified target; use explicit --adopt or --replace")
            return Plan(item, before, record, not correct)
        if item.mode == "copy":
            regular = before["kind"] in ("file", "directory")
            # Share only observations of this planning step and identical policy.
            # Transitions still inspect each policy; install retains fresh guards.
            desired_hash = before.get("hash")
            if regular and before_policy != payload_options(item):
                desired_hash = fingerprint(item.target, **payload_options(item))
            desired = regular and desired_hash == payload_hash
            if old:
                matches_old = regular and self.recorded_target_matches(item.target, old,
                    actual=before if before_policy == payload_options(old) else None)
                modes_unchanged = before.get("permissions_hash") == old.get("installed_observation", {}).get("permissions_hash")
                safe = not present or (regular and (matches_old or (desired and (old.get("permissions") != "best-effort" or modes_unchanged))))
                if item.permissions == "best-effort":
                    source_modes_unchanged = old.get("source_observation", {}).get("permissions_hash") == record["source_observation"].get("permissions_hash")
                    desired = desired and modes_unchanged and old.get("permissions") == "best-effort" and source_modes_unchanged
            if old is None:
                safe = not present or (adopt and desired)
            if not safe and not replace:
                raise Error(f"{item.key}: existing or locally modified copy; use explicit --adopt or --replace")
            if not desired:
                preservation_paths(item.target, item.source, payload_options(item))
            if desired and item.permissions == "best-effort":
                self.permission_record(record, item.source, item.target, payload_options(item),
                    [d for d in (old or {}).get("permission_differences", []) if "error" in d],
                    observed=before, requested=source_modes, actual=target_modes)
                if old and "collection_permission_differences" in old:
                    record["collection_permission_differences"] = old["collection_permission_differences"]
            return Plan(item, before, record, not desired)
        raise Error(f"Unsupported installation mode: {item.mode}")

    @operation(lambda self, plan: 'Preserving detached content' if plan.materialize is not None else 'Removing integration' if plan.delete else 'Installing target' if plan.change else 'Checking target', detail=lambda self, plan: plan.item.key)
    def install(self, plan):
        item = plan.item
        copy_policy = payload_options(plan.record)
        policy = self.target_policy(item, self.state.data["items"].get(item.key))
        if plan.materialize is not None:
            policy = copy_policy
        permission_failures = []
        if item.target.parent.resolve() / item.target.name != item.target:
            raise Error(f"{item.key}: target ancestry changed after preflight")
        if observation(item.target, **policy) != plan.before:
            raise Error(f"{item.key}: target changed after preflight")
        if plan.record.get('official_skill') and (plan.change or not plan.record.get('detached')):
            from .official_skills import signature
            if (not plan.delete or item.source.exists()) and signature(item.source) != plan.record['official_hash']:
                raise Error(f'{item.key}: official skill source changed after preflight')
        if plan.materialize is None and item.kind != "setup" and not self.source_matches(item, plan.record):
            raise Error(f"{item.key}: source changed after preflight")
        for peer in plan.peers:
            if self.payload(peer.item) != peer.record["hash"]:
                raise Error(f"{peer.item.key}: source changed after preflight")
        if not plan.change:
            self.state.data["items"].update({item.key: plan.record, **plan.records})
            self.state.save()
            return
        item.target.parent.mkdir(parents=True, exist_ok=True)
        suffix = uuid.uuid4().hex
        stage = item.target.with_name(".aem-stage-" + suffix)
        backup = item.target.with_name(item.target.name + ".aem-backup-" + suffix)
        isolated_skill = item.kind == "skill" and plan.record.get("kind", "skill") == "skill"
        if isolated_skill:
            backup = self.config.state_dir / 'skill-backups' / (item.target.name + '-' + suffix)
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.parent.resolve() != backup.parent or overlaps(item.target.parent, self.config.state_dir):
                raise Error('Skill backup storage redirects or overlaps the skill root')
        if plan.delete:
            if not plan.record.get('official_skill'):
                raise Error('Deletion plans require official skill ownership')
            # A sibling backup link would still be discovered as an agent skill.
            # Keep it outside skills roots while retaining recoverable link identity.
            backup = self.config.state_dir / 'setup-backups' / (item.target.name + '-' + suffix)
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.parent.resolve() != backup.parent:
                raise Error('Official skill backup directory redirects')
        preserve_stage = False
        try:
            staged_observation = None
            source_modes = stage_modes = None
            best_effort = copy_policy.get("permissions") == "best-effort"
            if plan.materialize is not None:
                exclude_git = plan.record.get("exclude_git", False)
                copy_payload(plan.materialize, stage, exclude_git=exclude_git, permission_failures=permission_failures, **copy_policy)
                if best_effort:
                    source_modes, stage_modes = {}, {}
                    staged_observation = observation(stage, modes=stage_modes, **copy_policy)
                    copied_hash = staged_observation["hash"]
                    original = observation(plan.materialize, exclude_git=exclude_git, modes=source_modes, **copy_policy)
                    changed = original.get("hash") != plan.record["hash"] or original != plan.record["source_observation"]
                else:
                    copied_hash = fingerprint(stage, **copy_policy)
                    changed = fingerprint(plan.materialize, exclude_git=exclude_git, **copy_policy) != plan.record["hash"]
                if changed:
                    raise Error(f"{item.key}: linked contents changed during detach")
                if copied_hash != plan.record["hash"]:
                    raise Error(f"{item.key}: materialized copy differs from linked contents; "
                                "check contents and executable permissions on the destination filesystem")
            elif plan.delete:
                pass  # Removal stages absence; the backup and journal allow rollback.
            elif item.mode == "link":
                try:
                    stage.symlink_to(item.link_destination, target_is_directory=item.source.is_dir())
                except OSError as exc:
                    if item.kind == "instruction-entry":
                        raise Error("Cannot create the instruction entry symbolic link on this filesystem; "
                                    "instruction entries require links.") from exc
                    raise Error("Cannot create a symbolic link on this filesystem; "
                                "explicitly configure this item as copy") from exc
            elif item.mode == "copy":
                copy_payload(item.source, stage, exclude_git=plan.record.get("exclude_git", False), permission_failures=permission_failures, **copy_policy)
                if best_effort:
                    source_modes, stage_modes = {}, {}
                    staged_observation = observation(stage, modes=stage_modes, **copy_policy)
                    copied_hash = staged_observation["hash"]
                else:
                    copied_hash = fingerprint(stage, **copy_policy)
                if not self.source_matches(item, plan.record, modes=source_modes):
                    raise Error(f"{item.key}: source changed while copying")
                if copied_hash != plan.record["hash"]:
                    raise Error(f"{item.key}: copied payload differs from source; "
                                "check contents and executable permissions on the destination filesystem")
            else:
                fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(plan.content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(stage, stat.S_IMODE(item.target.stat().st_mode) if exists(item.target) else 0o600)
            if copy_policy.get("permissions") == "best-effort" and (item.mode == "copy" or plan.materialize is not None):
                self.permission_record(plan.record, plan.materialize or item.source, stage, copy_policy, permission_failures,
                    observed=staged_observation, requested=source_modes, actual=stage_modes)
            if observation(item.target, **policy) != plan.before:
                raise Error(f"{item.key}: target changed during staging")
            if plan.record.get('official_skill') and (not plan.delete or item.source.exists()):
                from .official_skills import signature
                if signature(item.source) != plan.record['official_hash']:
                    raise Error(f'{item.key}: official skill source changed during staging')
            after = observation(stage, **policy)
            if staged_observation is not None and after != staged_observation:
                raise Error("Copied payload changed during permission inspection")
            retained = retention(item.target, stage, policy) if not plan.delete else None
            if isolated_skill and exists(item.target):
                # Copy before journaling/removal so cross-filesystem backups are
                # complete and verified while the original is still usable.
                if item.target.is_symlink():
                    backup.symlink_to(os.readlink(item.target), target_is_directory=True)
                else:
                    copy_payload(item.target, backup, **policy)
                if observation(backup, **policy) != plan.before or observation(item.target, **policy) != plan.before:
                    raise Error(f'{item.key}: target changed during backup')
            # Persist recovery paths before moving the old target. No journal is
            # needed for pure ownership adoption, which only writes state once.
            self.state.data["pending"] = {"key": item.key, "target": str(item.target), "stage": str(stage),
                                          "backup": str(backup), "before": plan.before, "after": after}
            self.state.data["pending"].update(saved_policy(policy))
            if retained:
                self.state.data["pending"]["retained"] = retained
            if isolated_skill:
                self.state.data["pending"]["operation"] = "skill-replacement"
            self.state.save()
            park(item.target, retained, policy)
            if exists(item.target):
                if isolated_skill:
                    (remove_link_entry if policy.get("preserve_symlinks") else remove)(item.target)
                elif plan.delete:
                    # Copy link identity, not its payload: state and skills may
                    # live on different filesystems, where rename cannot work.
                    backup.symlink_to(os.readlink(item.target), target_is_directory=True)
                    if observation(item.target, **policy) != plan.before or observation(backup, **policy) != plan.before:
                        raise Error(f'{item.key}: link changed during removal')
                    item.target.unlink()
                else:
                    (replace_link_entry if policy.get("preserve_symlinks") else os.replace)(item.target, backup)
            if not plan.delete:
                (replace_link_entry if policy.get("preserve_symlinks") else os.replace)(stage, item.target)
            restore_retained(item.target, retained, policy)
            if observation(item.target, **policy) != after:
                raise Error(f"{item.key}: installed target changed before commit")
            old_records = dict(self.state.data["items"])
            self.state.data["items"].update({item.key: plan.record, **plan.records})
            self.state.data["pending"] = None
            try:
                self.state.save()
            except Exception:
                self.state.data["items"] = old_records
                # Reload the durable journal for recovery after a failed commit.
                self.state.data["pending"] = State(self.config.state_dir, maintenance=self.state.maintenance).data["pending"]
                raise
        except Exception as exc:
            preserve_stage = isinstance(exc, CopyCleanupError)
            if self.state.data.get("pending"):
                self.recover()
            raise
        finally:
            if exists(stage) and not self.state.data.get("pending") and not preserve_stage:
                (remove_link_entry if policy.get("preserve_symlinks") else remove)(stage)

    @operation('Recovering interrupted changes')
    def recover(self):
        pending = self.state.data.get("pending")
        if pending is None:
            return
        if pending.get('operation') == 'copy-collection':
            from .copy_publication import recover
            recover(self.state)
            return
        if pending.get("operation") in ("settings-group", "catalog-copy"):
            from .settings import recover_group
            recover_group(self.state)
            return
        if not all(k in pending for k in ("target", "backup", "stage", "before", "after")):
            raise Error("Incomplete recovery journal; cannot safely recover")
        policy = payload_options(pending)
        target, backup, stage = (saved_path(pending[k]) for k in ("target", "backup", "stage"))
        if len({target, backup, stage}) != 3 or stage.parent != target.parent:
            raise Error("Recovery paths must be distinct siblings")
        for field in ("before", "after"):
            value = pending[field]
            if (not isinstance(value, dict) or value.get("kind") not in ("missing", "link", "file", "directory")
                    or (value["kind"] == "link" and not isinstance(value.get("to"), str))
                    or (value["kind"] in ("file", "directory") and not isinstance(value.get("hash"), str))):
                raise Error("Invalid recovery observation; cannot safely recover")
        record = self.state.data['items'].get(pending.get('key'), {})
        official_removal = (record.get('official_skill') and record.get('kind') == 'setup'
                            and record.get('mode') == 'link' and record.get('target') == str(target)
                            and link_matches(pending['before'], record.get('source'))
                            and pending['after'] == {'kind': 'missing'}
                            and backup.parent == self.config.state_dir / 'setup-backups'
                            and backup.parent.resolve() == backup.parent)
        isolated_skill = (pending.get('operation') == 'skill-replacement'
                          and backup.parent == self.config.state_dir / 'skill-backups'
                          and backup.parent.resolve() == backup.parent
                          and backup.name.startswith(target.name + '-')
                          and not overlaps(target.parent, self.config.state_dir))
        if pending.get('operation') == 'skill-replacement' and not isolated_skill:
            raise Error('Invalid skill backup recovery paths')
        if backup.parent != target.parent and not official_removal and not isolated_skill:
            raise Error('Recovery paths must be distinct siblings')
        current = observation(target, **policy)
        before, after = pending["before"], pending["after"]
        if current == before and not exists(backup) and not pending.get("retained"):
            # Before the first rename the original target is intact. Inspect the
            # abandoned stage immediately before cleanup; no restoration work
            # requires an earlier inspection of this same stage.
            if exists(stage):
                if observation(stage, **policy) != after:
                    raise Error("Recovery stopped: staged content changed")
                (remove_link_entry if policy.get("preserve_symlinks") else remove)(stage)
            self.state.data["pending"] = None
            self.state.save()
            return
        if exists(stage) and observation(stage, **policy) != after:
            raise Error("Recovery stopped: staged content changed")
        retained = pending.get("retained")
        if retained:
            from .payload_policy import validate_retention
            validate_retention(target, retained, policy)
        if exists(backup):
            if isolated_skill:
                allowed = (before, after, {'kind': 'missing'})
            else:
                allowed = (before, after) if official_removal else (after, {'kind': 'missing'})
            if observation(backup, **policy) != before or current not in allowed:
                raise Error("Recovery stopped: target or backup changed; preserve both and resolve manually")
            if isolated_skill:
                if current != before:
                    park(target, retained, policy)
                    # Restore through a target-local stage, retaining the backup
                    # so another interruption remains recoverable across devices.
                    restore = target.with_name('.aem-restore-' + uuid.uuid4().hex)
                    preserve_restore = False
                    try:
                        if backup.is_symlink():
                            restore.symlink_to(os.readlink(backup), target_is_directory=True)
                        else:
                            copy_payload(backup, restore, **policy)
                        if observation(restore, **policy) != before or observation(target, **policy) != current:
                            raise Error('Recovery stopped: contents changed during restoration')
                        if exists(target):
                            (remove_link_entry if policy.get("preserve_symlinks") else remove)(target)
                        (replace_link_entry if policy.get("preserve_symlinks") else os.replace)(restore, target)
                    except CopyCleanupError:
                        preserve_restore = True
                        raise
                    finally:
                        if exists(restore) and not preserve_restore:
                            (remove_link_entry if policy.get("preserve_symlinks") else remove)(restore)
            elif official_removal:
                if current != before:
                    target.symlink_to(os.readlink(backup), target_is_directory=True)
            else:
                park(target, retained, policy)
                if exists(target):
                    (remove_link_entry if policy.get("preserve_symlinks") else remove)(target)
                (replace_link_entry if policy.get("preserve_symlinks") else os.replace)(backup, target)
        elif current == before:
            pass  # Crash before the first rename, or recovery already restored it.
        elif before == {"kind": "missing"} and current == after:
            (remove_link_entry if policy.get("preserve_symlinks") else remove)(target)
        else:
            raise Error("Recovery stopped: cannot safely restore the recorded target")
        restore_retained(target, retained, policy)
        if exists(stage):
            if observation(stage, **policy) != after:
                raise Error("Recovery stopped: staged content changed")
            (remove_link_entry if policy.get("preserve_symlinks") else remove)(stage)
        self.state.data["pending"] = None
        self.state.save()

    @operation('Planning and applying content')
    def apply(self, requested=(), *, adopt=False, replace=False, reattach=False, dry_run=False, timeout=30, agent=None):
        self.state.ready()
        if (adopt or replace) and not requested:
            raise Error("--adopt and --replace require explicit --item selections")
        items = self.selected(requested, reattach=reattach, agent=agent)
        from .settings import Settings, transaction
        settings = Settings(self)
        setting_items = [i for i in items if i.kind == "setting"]
        items = [i for i in items if i.kind != "setting"]
        setting_plans = [(i, *settings.apply_plan(i, replace=replace and self.matches(i, requested), reattach=reattach))
                         for i in setting_items]
        revisions = {}
        for name in {i.source_name for i in items}:
            source = self.config.sources[name]
            if source.git:
                git = Git(timeout)
                source = self.delivery_source(source)
                git.clean(source)
                revisions[name] = git.run(source.path, "rev-parse", "HEAD").stdout
                for item in [i for i in items if i.source_name == name]:
                    if item.kind == "skill":
                        git.skill_descriptor(source, item.relative, exclusions=item.exclusions)
                    elif item.kind == "directory":
                        git.directory_descriptor(source, item.relative, preserve_symlinks=item.preserve_symlinks, exclusions=item.exclusions)
                    elif item.kind in ("instruction", "instruction-hook"):
                        git.instruction_descriptor(source, item.relative, item.entry, exclusions=item.exclusions)
                    else:
                        git.tracked_payload(source, item.relative)
        def explicit(item):
            return self.matches(item, requested) or (item.kind == "instruction-hook" and
                (f"{item.source_name}:entry" in requested or f"{item.source_name}:entry{suffix(item.agent)}" in requested))
        plans = [self.plan(i, adopt=adopt and explicit(i), replace=replace and explicit(i), reattach=reattach)
                 for i in items]
        for plan in plans:
            plan.record["revision"] = revisions.get(plan.item.source_name)
        report = [{"item": p.item.key, "action": "install" if p.change else "record", "target": str(p.item.target)} for p in plans]
        for entry, plan in zip(report, plans):
            if plan.item.mode == "agent-hook":
                entry.update(hook="would-register" if dry_run and plan.change else "registered" if plan.change else "unchanged",
                             trust="not-managed-by-aem", notice=profile(plan.item.agent).notice,
                             hook_group=plan.record["hook_group"])
                if plan.item.kind == 'instruction-hook':
                    old = self.state.data['items'].get(plan.item.key)
                    entry.update(previous_on_unavailable=installed_policy(old),
                                 requested_on_unavailable=installed_policy(plan.record))
                    if plan.record.get('prompt_client'):
                        entry['prompt_client'] = plan.record['prompt_client']
                        entry['notice'] += (' Only prompts delivered to the trusted hook are checked. '
                                            'Child creation and autonomous work may proceed.')
                    elif installed_policy(old) == 'block_prompt':
                        entry['removed_hook_events'] = ['UserPromptSubmit']
                if 'additional_hook_groups' in plan.record:
                    entry['additional_hook_groups'] = plan.record['additional_hook_groups']
        grouped = self.group_hooks(plans)
        # Shared Claude preferences and hook groups commit one target image and
        # all comparison records, rather than racing two precomputed writes.
        settings_by_target = {i.target: (i, writes, record) for i, writes, record in setting_plans}
        joint_records = {}
        joint_hooks = {}
        ordinary = []
        for plan in grouped:
            if plan.item.mode != 'agent-hook' or plan.item.target not in settings_by_target:
                ordinary.append(plan)
                continue
            item, writes, record = settings_by_target[plan.item.target]
            from .settings_formats import FORMATS
            adapter = FORMATS['json']
            path, content, before = writes[0]
            if before != plan.before:
                raise Error('Shared settings/hook target changed during preflight')
            for peer in [plan, *plan.peers]:
                if self.payload(peer.item) != peer.record['hash']:
                    raise Error('Hook source changed during shared-file preflight')
            document = adapter.parse(content.decode())
            value = adapter.parse(plan.content.decode('utf-8')).root.children['hooks']
            adapter.put(document, ('hooks',), value)
            writes[0] = (path, adapter.dump(document).encode(), before)
            joint_records[item.key] = {plan.item.key: plan.record, **plan.records}
            joint_hooks[item.key] = [plan, *plan.peers]
        if not dry_run:
            for plan in ordinary:
                self.install(plan)
        for item, writes, record in setting_plans:
            # Ordinary installs can take time; retain install's source guard at
            # the shared hook commit boundary, including every grouped peer.
            for hook in joint_hooks.get(item.key, ()):
                if self.payload(hook.item) != hook.record['hash']:
                    raise Error(f'{hook.item.key}: source changed before shared-file commit')
            transaction(self.state, writes, {item.key: record, **joint_records.get(item.key, {})}, dry_run=dry_run)
            report.append({"item": item.key, "action": "apply", "target": str(item.target)})
        for entry, plan in zip(report, plans):
            if plan.record.get("permissions") == "best-effort":
                entry["permissions"] = "best-effort"
                if dry_run and plan.change:
                    entry["permission_check"] = "pending-copy"
                else:
                    entry["permission_differences"] = plan.record.get("permission_differences", [])
        return report

    def group_hooks(self, plans):
        """Preflight each group, but commit one replacement per hook file."""
        grouped = {}
        result = []
        for plan in plans:
            if plan.item.mode != "agent-hook":
                result.append(plan)
                continue
            grouped.setdefault(plan.item.target, []).append(plan)
        for target, group in grouped.items():
            first = group[0]
            if len(group) > 1:
                with tempfile.TemporaryDirectory() as directory:
                    shadow = Path(directory).resolve() / "hooks.json"
                    if exists(target):
                        shadow.write_bytes(target.read_bytes())
                    for plan in group:
                        old = self.state.data["items"].get(plan.item.key)
                        if plan.item.kind == 'personal-hook':
                            from .personal_hooks import render
                            content = render(shadow, plan.record['hook_marker'], plan.record['hook_event'],
                                             plan.record['hook_group'], old, adopt=True, replace=True)
                        else:
                            content = profile(plan.item.agent).render(shadow, plan.record["hook_marker"],
                                           plan.record["hook_group"], old, adopt=True, replace=True,
                                           additional_groups=plan.record.get('additional_hook_groups'))
                        shadow.write_bytes(content)
                    first.content = shadow.read_bytes()
                first.change = not exists(target) or first.content != target.read_bytes()
                first.records = {p.item.key: p.record for p in group[1:]}
                first.peers = group[1:]
            result.append(first)
        return result

    @operation('Preserving and detaching content')
    def detach(self, keys, *, dry_run=False, agent=None):
        self.state.ready()
        requested = set(keys)
        records = self.state.data["items"]
        def logical(key, record):
            return record.get("source_name") if record.get("kind") in ("skill", "directory", "setting", 'personal-hook') else key.split('@')[0]
        expanded = [k for k, r in records.items() if k in requested or logical(k, r) in requested]
        unknown = requested - records.keys() - {logical(k, r) for k, r in records.items()}
        if unknown:
            raise Error(f"Not a managed item: {sorted(unknown)}")
        keys = [k for k in expanded if agent is None or (records[k].get("kind") == "directory" and not records[k].get("agent_bound"))
                or agent in records[k].get("agents", [records[k].get("agent", "codex")])]
        if agent:
            self.validate_agent(agent, saved=True)
            for key in keys:
                if len(records[key].get("agents", [])) > 1:
                    raise Error(f"{key}: shared target; detach without --agent to release all consumers")
        # Preserve the registered hook on detach, but release its ownership with
        # the entry. Saved bundle records let it locate materialized contents.
        for key in list(keys):
            old = self.state.data["items"].get(key, {})
            hook_key = f"{old.get('source_name')}:hook{suffix(old.get('agent', 'codex'))}"
            if old.get("kind") == "instruction-entry" and hook_key in self.state.data["items"] and hook_key not in keys:
                keys.append(hook_key)
        plans, untouched = [], []
        for number, key in enumerate(keys, 1):
            step(f"Planning detach {number}/{len(keys)}", key)
            old = self.state.data["items"].get(key)
            if old is None:
                raise Error(f"Not a managed item: {key}")
            if old.get("detached"):
                continue
            target = saved_path(old.get("target"))
            if old.get("kind") == "setting":
                from .settings import Settings, regular
                Settings(self).working(old, conflicts=True)
                regular(target, missing=True)
                untouched.append((key, dict(old, detached=True)))
                continue
            if not exists(target):
                raise Error(f"{key}: target is missing; cannot preserve usable contents")
            record = dict(old, detached=True)
            if target.is_symlink():
                content = target.resolve(strict=True)
                exclude_git = old.get("exclude_git", False)
                if not isinstance(exclude_git, bool):
                    raise Error(f"{key}: invalid saved copy exclusion")
                if old.get("permissions") == "best-effort":
                    record["source_observation"] = observation(content, exclude_git=exclude_git, **payload_options(old))
                    record["hash"] = record["source_observation"]["hash"]
                else:
                    record["hash"] = fingerprint(content, exclude_git=exclude_git, **payload_options(old))
                # Use the saved key as an opaque transaction identity. No old
                # source declaration or install-mode interpreter is needed.
                item = Item("", key, ".", content, target, "link", "skill")
                plans.append(Plan(item, observation(target), record, True, materialize=content))
            else:
                # Preserve regular contents for any recorded mode, including
                # opaque partial ownership. Never release unreadable payloads.
                fingerprint(target, **payload_options(old))
                untouched.append((key, record))
        if not dry_run:
            for plan in plans:
                self.install(plan)
            for key, record in untouched:
                self.state.data["items"][key] = record
            self.state.save()
        report = []
        for key in keys:
            entry = {"item": key, "action": "detach"}
            record = self.state.data["items"][key]
            if record.get("permissions") == "best-effort":
                entry["permissions"] = "best-effort"
                if dry_run and Path(record["target"]).is_symlink():
                    entry["permission_check"] = "pending-copy"
                else:
                    entry["permission_differences"] = record.get("permission_differences", [])
            report.append(entry)
        return report

    @operation('Collecting and publishing content', detail=lambda self, names=(), **options: names[0] if isinstance(names, (tuple, list)) and len(names) == 1 else None)
    def publish(self, names, *, message=None, from_copy=False, source_only=False, local=False, dry_run=False, timeout=30):
        """Gather selected edits, then hand off each source independently.

        Copy and settings plans are checked together before any source writes.
        Local handoff and remote publication share preservation and selection;
        Git commit scope remains the entire checkout.
        """
        from .copy_publication import plan, selected_writes, guard_links, collect
        from .settings import Settings, changed, Bundle, metadata_path
        self.state.ready()
        sources = self.config.sources
        if not names or set(names) - sources.keys():
            raise Error("publish requires known catalog skill, directory, instruction bundle, setting or personal hook names")
        if message is not None and not message.strip():
            raise Error("--message must not be empty")
        if source_only and (from_copy or local):
            raise Error('--source-only cannot be combined with --from-copy or --local')
        if local and message is not None:
            raise Error('--local does not create commits; omit --message')
        groups = {}
        for name, source in sources.items():
            groups.setdefault(source.path, []).append((name, source))
        results, failed = [], False
        for path, members in groups.items():
            selected = sorted(name for name, _ in members if name in names)
            if not selected:
                continue
            source = members[0][1]
            report = {"checkout": str(path), "repository": source.git,
                      "selected": selected, "members": sorted(name for name, _ in members),
                      "status": "planned"}
            results.append(report)
            try:
                self.state.ready()
                if not source.path.is_dir():
                    raise Error(f'{source.name}: source is missing; run bootstrap or restore the external folder')
                settings = Settings(self)
                setting_names = [] if source_only else [n for n in selected if n in self.config._settings]
                collection = []
                if not source_only:
                    self.check_destinations(self.items())
                    collection = plan(self, selected, installed_only=not from_copy)
                    report['collection'] = [p.report for p in collection]
                    # Detached links are materialized copies but keep their saved mode.
                    report['excluded_copies'] = sorted({r.get('source_name') for r in self.state.data['items'].values()
                        if r.get('source_name') in selected and r.get('kind') in ('skill', 'directory', 'instruction')
                        and r.get('detached')})
                    if any(p.report['conflict'] for p in collection):
                        raise Error('Copy and source changed since the common baseline; reconcile the reported paths and retry')
                    writes = selected_writes(collection)
                    guard_links(writes, self.state.data['items'])
                    # Validate all settings (including shared-file disagreement)
                    # before collecting copies; never let one overwrite the other.
                    if setting_names:
                        report['export'] = settings.export(setting_names, dry_run=True)
                        for name in setting_names:
                            path = settings.item(name).source
                            if any(overlaps(destination, p.item.source)
                                   for destination in (path, metadata_path(path)) for p in writes):
                                raise Error('Copy collection overlaps settings export; publish them separately')
                if not source_only:
                    report["unpublished_settings"] = [n for n, _ in members if n not in setting_names and n in self.config._settings
                        and (r := settings.record(n, required=False))
                        and changed(Bundle.from_snapshot(r["shared"], format=r["format"]), settings.working(r, conflicts=True))]
                git = None
                if source.git:
                    source = self.delivery_source(source)
                    git = Git(timeout)
                    if local:
                        # Local gathering needs no push destination or change report.
                        git.validate(source)
                        git.idle(source)
                    else:
                        report.update(git.publication(source))
                report['transport_complete'] = False
                if not dry_run:
                    if git and not local:
                        needs_commit = (report['changes'] or any(p.report['changed'] for p in collection)
                                        or any(e['changed'] for e in report.get('export', [])))
                        if message is None and needs_commit:
                            raise Error('Source, copy or settings changes require --message for publication')
                        observed = git.publication_preflight(source)
                        relation = git.relation(source) if observed is not None else None
                        if relation is not None and relation not in ('ahead', 'equal-at-last-fetch'):
                            raise Error(f'Checkout is {relation}; reconcile Git history before collection/publication')
                    if collection:
                        report['collection_backup'] = collect(self, source, collection)
                        report['collection_complete'] = True
                    if setting_names:
                        report['export'] = settings.export(setting_names)
                    if git and not local:
                        git.publish(source, report, message=message)
                        report['transport_complete'] = True
                        for setting_name in setting_names:
                            record = self.state.data['items'][f'{setting_name}:settings']
                            record['published'] = record['shared']
                        if setting_names:
                            self.state.save()
                    else:
                        report['status'] = 'exported' if local else 'published'
            except (Error, OSError) as exc:
                failed = True
                report.update(status="failed", error=str(exc))
            if not dry_run and "last_fetch" in report:
                for name, _ in members:
                    record = self.state.data["sources"].setdefault(name, {})
                    record.update({key: report[key] for key in ("last_fetch", "observed_revision", "last_publish", "revision")
                                   if key in report})
                    if report['status'] == 'published':
                        record['error'] = None
                self.state.save()
        return results, failed

    @operation('Updating sources')
    def update(self, names=(), *, timeout=30, prepare_settings=False, fetch_cache=None):
        self.state.ready()
        sources = self.config.sources
        selected_names = set()
        for name in names:
            selected = self.named_source_selection(name, config=self.config)
            if selected is None:
                if name not in sources:
                    raise Error("Unknown source selection")
                selected_names.add(name)
            else:
                source, members = selected
                selected_names.update(members)
                if not members:
                    sources[source.name] = source
                    selected_names.add(source.name)
        results, failed = [], False
        groups = {}
        for name, source in sources.items():
            groups.setdefault(source.path, []).append((name, source))
        for members in groups.values():
            selected = [(name, source) for name, source in members if not names or name in selected_names]
            if not selected:
                continue
            name, source = members[0]
            step("Updating source", name)
            source_state = self.state.data["sources"].setdefault(name, {})
            notice = {}
            try:
                if source.git:
                    git = Git(timeout) if fetch_cache is None else Git(timeout, fetch_cache=fetch_cache)
                    package = next((p for p in (self.config.package(n) for n, _ in members) if p is not None), None)
                    previous = None
                    if package is not None:
                        # A missing checkout is reported by the update itself.
                        head = git.run(source.path, "rev-parse", "HEAD", check=False)
                        previous = head.stdout if head.returncode == 0 else None
                    git.update(self.delivery_source(source), self.state.data["items"], source_state,
                        validate_candidate=lambda git, src, rev: self.validate_consumers_revision(git, src, rev, members))
                    status = "updated"
                    if previous is not None and previous != source_state["revision"]:
                        from .updates import package_notice
                        notice = package_notice(package, previous, source_state["revision"])
                else:
                    if not source.path.is_dir():
                        raise Error(f"External source missing: {source.path}")
                    for member_name, member in members:
                        if member_name in self.config._hooks:
                            for item in self.config.declarations(member):
                                self.payload(item)
                        if member_name in self.config._directories:
                            for item in self.config.declarations(member):
                                self.check_directory_policy(item)
                    status = "external-no-fetch"
                    source_state["error"] = None
                for skill_name, _ in members:
                    if skill_name != name:
                        self.state.data["sources"].setdefault(skill_name, {}).update(
                            {key: source_state[key] for key in ("last_fetch", "observed_revision", "last_update", "revision", "error")
                             if key in source_state})
                results.extend({"source": skill_name, "status": status, **deepcopy(notice)} for skill_name, _ in selected)
                from .settings import Settings
                for selected_name, _ in selected:
                    if selected_name in self.config._settings:
                        settings = Settings(self)
                        if prepare_settings:
                            # Initialize new full-run stages from delivered content;
                            # existing stages retain edits and comparison bases.
                            settings.prepare(self.config.declarations(self.config.sources[selected_name])[0])
                        received = settings.receive(selected_name)
                        results.append(received)
                        failed |= received["status"] == "conflict"
            except (Error, OSError) as exc:
                failed = True
                for skill_name, _ in selected:
                    self.state.data["sources"].setdefault(skill_name, {})["error"] = str(exc)
                    results.append({"source": skill_name, "status": "failed", "error": str(exc)})
            for skill_name, _ in selected:
                self.state.data["sources"].setdefault(skill_name, {})["last_attempt"] = now()
            self.state.save()
        return results, failed

    def check_directory_policy(self, item):
        """Do not drop an installed link policy while either payload still needs it."""
        old = self.state.data['items'].get(item.key, {})
        if old.get('preserve_symlinks') and not item.preserve_symlinks and not old.get('detached'):
            fingerprint(item.source, exclude_git=item.relative == '.', exclusions=item.exclusions)
            if old.get('mode') == 'copy' and exists(item.target):
                fingerprint(item.target, exclusions=item.exclusions)

    def validate_consumers_revision(self, git, source, revision, members):
        """Validate declared consumers before advancing their shared checkout."""
        from .settings import Bundle
        from .personal_hooks import guard_revision
        paths = {item.relative for name, member in members if name in self.config._hooks
                 for item in self.config.declarations(member)}
        paths.update(record['relative'] for record in self.state.data['items'].values()
                     if record.get('kind') == 'personal-hook' and not record.get('detached')
                     and str(source.path / record.get('relative', '')) == record.get('source'))
        guard_revision(git, source, revision, paths)
        for name, member in members:
            # Deferred skills must be valid before a fast-forward changes live
            # links, even if the skill is new or installed as a detached copy.
            # Explicit named-source updates may have no declared consumers.
            if name in self.config.catalog():
                for item in self.config.declarations(member):
                    git.skill_descriptor(replace(source, name=name), item.relative, revision, exclusions=item.exclusions)
            if name in self.config._directories:
                for item in self.config.declarations(member):
                    git.directory_descriptor(source, item.relative, revision, preserve_symlinks=item.preserve_symlinks, exclusions=item.exclusions)
                    self.check_directory_policy(item)
            if name not in self.config._settings:
                continue
            path = self.config._settings[name]["path"]
            snapshot = {}
            for key, entry in (("config", path), ("management", path + ".aem.toml")):
                tree = git.run(source.path, "ls-tree", "-z", revision, "--", entry).stdout
                if not tree and key == "management":
                    snapshot[key] = ""
                    continue
                if not tree or tree.split(" ", 1)[0] not in ("100644", "100755"):
                    raise Error(f"{name}: settings must be tracked regular files")
                snapshot[key] = git.run(source.path, "show", f"{revision}:{entry}", strict_utf8=True).stdout
            Bundle.from_snapshot(snapshot, format=self.config._settings[name]["format"])

    def item_status(self, item, old, *, target_observation=None):
        if old and old.get("detached"):
            return "detached", None
        source_observed = self.source_observation(item) if item.permissions == "best-effort" else None
        desired = source_observed["hash"] if source_observed is not None else self.payload(item)
        current = (target_observation or observation)(item.target, **payload_options(item))
        if old is None:
            return "unmanaged-existing" if current["kind"] != "missing" else "not-installed", None
        if old["target"] != str(item.target) or old["mode"] != item.mode or old["source"] != str(item.source) or old.get("link_target", old["source"]) != str(item.link_destination):
            return "configuration-changed", None
        if old.get("permissions", "strict") != item.permissions or old.get("exclusions", []) != saved_policy(payload_options(item)).get("exclusions", []):
            return "configuration-changed", None
        if current["kind"] == "missing":
            return "missing", None
        if item.mode == "agent-hook":
            if item.kind == 'personal-hook':
                from .personal_hooks import definition, current
                marker, event, group = definition(self.config, item)
                if current(item.target, marker, event, group):
                    return 'current', ('changed-live' if desired != old['hash'] else None)
                return ('stale' if current(item.target, old['hook_marker'], old['hook_event'], old['hook_group'])
                        else 'modified-locally'), None
            if (item.on_unavailable or default_policy()) != installed_policy(old):
                return ('stale' if self.installed_status(old, target_observation=target_observation)
                        == 'matches-last-apply' else 'modified-locally'), None
            marker, group, additional = instruction_definition(item.agent, self.config.path, item.source_name,
                                                               old.get('hook_generation'))
            if profile(item.agent).current(item.target, marker, group, additional_groups=additional):
                return "current", None
            return ("stale" if profile(item.agent).current(item.target, old["hook_marker"], old["hook_group"],
                                                         additional_groups=old.get('additional_hook_groups'))
                    else "modified-locally"), None
        if item.mode == "link":
            good = link_matches(current, str(item.link_destination))
            return ("current" if good else "modified-locally"), ("changed-live" if desired != old["hash"] else None)
        if item.mode == "copy":
            if current["kind"] not in ("file", "directory"):
                return "modified-locally", None
            actual = current["hash"]
            if old.get("permissions") == "best-effort":
                local_changed = current.get("permissions_hash") != old.get("installed_observation", {}).get("permissions_hash")
                source_changed = source_observed != old.get("source_observation")
                source_modes_changed = source_observed.get("permissions_hash") != old.get("source_observation", {}).get("permissions_hash")
                if local_changed:
                    return ("conflict" if source_changed else "modified-locally"), None
                if actual == desired:
                    return ("stale" if source_modes_changed else "current"), None
                if actual == old["hash"]:
                    return "stale", None
                return ("conflict" if source_changed else "modified-locally"), None
            if actual == desired:
                return "current", None
            if actual == old["hash"]:
                return "stale", None
            return ("conflict" if desired != old["hash"] else "modified-locally"), None
        raise Error(f"Unsupported installation mode: {item.mode}")

    @operation('Inspecting sources and installations')
    def status(self, *, refresh=False, timeout=30, agent=None):
        if agent:
            self.validate_agent(agent, saved=True)
        report = {"sources": [], "items": [], "pending": self.state.data.get("pending")}
        if "startup" in self.state.data:
            report["startup"] = self.state.data["startup"]
        try:
            sources = self.config.sources
        except Error as exc:
            report["catalog_error"] = str(exc)
            sources = {}
        seen = set()
        for number, (name, source) in enumerate(sources.items(), 1):
            step(f"Inspecting source {number}/{len(sources)}", name)
            entry = {"source": name, "path": str(source.path), "transport": "git" if source.git else "external",
                     **self.state.data["sources"].get(name, {})}
            entry["last_update_error"] = entry.pop("error", None)
            entry["availability"] = "present" if source.path.is_dir() else "missing"
            try:
                if source.git:
                    git = Git(timeout)
                    source = self.delivery_source(source)
                    if refresh:
                        revision = git.fetch(source)
                        stored = self.state.data["sources"].setdefault(name, {})
                        stored.update(last_fetch=now(), observed_revision=revision)
                        self.state.save()
                        entry.update({k: v for k, v in stored.items() if k != "error"})
                    git.validate(source)
                    entry["head"] = git.run(source.path, "rev-parse", "HEAD").stdout
                    branch = git.run(source.path, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
                    entry["branch"] = branch.stdout if branch.returncode == 0 else "detached"
                    entry["checkout"] = "dirty" if git.run(source.path, "status", "--porcelain", "--untracked-files=all").stdout else "clean"
                    entry["remote_relation"] = git.relation(source)
                    package = self.config.package(name)
                    if package is not None and entry["remote_relation"] == "behind":
                        from .updates import package_notice
                        entry.update(package_notice(package))
                else:
                    entry["remote_relation"] = "externally-managed-unknown"
            except (Error, OSError, ValueError) as exc:
                entry["error"] = str(exc)
            try:
                for item in self.config.declarations(source):
                    seen.add(item.key)
                    old = self.state.data["items"].get(item.key)
                    consumers = set(item.agents or (item.agent,))
                    if old and (item.shared_bundle or old.get("shared_bundle")):
                        consumers.update(old.get("agents", []))
                    if agent and not (item.kind == "directory" and not item.agents) and agent not in consumers:
                        continue
                    item_entry = {"item": item.key, "target": str(item.target), "mode": item.mode}
                    if item.kind == 'instruction-hook':
                        item_entry.update(requested_on_unavailable=item.on_unavailable or default_policy(),
                                          **instruction_status(old))
                    observations = {}
                    def observe_target(path, **policy):
                        # Only the two read-only judgments for this item share a
                        # result. Different saved/current policies remain distinct.
                        key = (str(path), json.dumps(policy, sort_keys=True))
                        if key not in observations:
                            try:
                                observations[key] = observation(path, **policy)
                            except (Error, OSError, ValueError) as exc:
                                observations[key] = exc
                        actual = observations[key]
                        if isinstance(actual, Exception):
                            raise actual
                        return actual
                    if item.kind == "setting":
                        from .settings import Settings
                        try:
                            item_entry.update(Settings(self).status(old) if old else {"status": "not-prepared"})
                        except (Error, OSError, ValueError) as exc:
                            item_entry.update(status="unavailable", error=str(exc))
                        report["items"].append(item_entry)
                        continue
                    if old:
                        item_entry["installation"] = self.installed_status(old, target_observation=observe_target)
                        if old.get("permissions") == "best-effort":
                            item_entry.update(permissions="best-effort", permission_differences=old.get("permission_differences", []), collection_permission_differences=old.get("collection_permission_differences", []))
                    try:
                        status, note = self.item_status(item, old, target_observation=observe_target)
                        item_entry.update(status=status)
                        if note:
                            item_entry["note"] = note
                    except (Error, OSError, ValueError) as exc:
                        item_entry.update(status="unavailable", error=str(exc))
                    report["items"].append(item_entry)
            except (Error, OSError, ValueError) as exc:
                entry["error"] = str(exc)
            report["sources"].append(entry)
        for key, old in self.state.data["items"].items():
            if old.get("mode") == "setup-config":
                continue
            if key not in seen and (agent is None or (old.get("kind") == "directory" and not old.get("agent_bound"))
                                    or agent in old.get("agents", [old.get("agent", "codex")])):
                report["items"].append({"item": key, "target": old["target"],
                                        "installation": self.installed_status(old),
                                        "status": "detached" if old.get("detached") else "setup" if old.get("kind") == "setup" else "orphaned-or-source-unavailable"})
                if old.get('kind') == 'instruction-hook':
                    report["items"][-1].update(instruction_status(old))
        return report

    @operation('Inspecting saved installations')
    def saved_status(self, *, agent=None, error=None):
        """Inspect recorded targets without interpreting source declarations or modes."""
        report = {"sources": [], "items": [], "pending": self.state.data["pending"],
                  "state_version": self.state.data["version"], "saved_only": True}
        if error:
            report["configuration_error"] = str(error)
        for key, record in self.state.data["items"].items():
            if agent and not (record.get("kind") == "directory" and not record.get("agent_bound")) and agent not in record.get("agents", [record.get("agent", "codex")]):
                continue
            item = {"item": key, "target": record.get("target"), "mode": record.get("mode"),
                    "status": "detached" if record.get("detached") else "recorded"}
            if record.get('kind') == 'instruction-hook':
                item.update(instruction_status(record))
            try:
                target = saved_path(record.get("target"))
                item["observation"] = observation(target, **payload_options(record))
                if record.get("permissions") == "best-effort":
                    item.update(permissions="best-effort", permission_differences=record.get("permission_differences", []), collection_permission_differences=record.get("collection_permission_differences", []))
                if record.get("kind") == "personal-hook":
                    item["installation"] = self.installed_status(record)
                    item["hook_event"] = record.get("hook_event")
                if target.is_symlink():
                    item["link_available"] = target.exists()
            except (Error, OSError, ValueError) as exc:
                item["error"] = str(exc)
            report["items"].append(item)
        return report

    @operation('Checking installed content', detail=lambda self, record, **options: record.get("source_name"))
    def installed_status(self, record, *, target_observation=None):
        """Inspect the last installed target even when its source is unavailable."""
        try:
            target = Path(record["target"])
            actual = (target_observation or observation)(target, **payload_options(record))
            if record.get("detached"):
                return "unmanaged"
            if actual["kind"] == "missing":
                return "missing"
            if record.get("kind") == "setting":
                from .settings import Settings
                return Settings(self).status(record)["status"]
            if record["mode"] == "link":
                if not link_matches(actual, record.get("link_target", record["source"])):
                    return "modified-locally"
                return "linked" if target.exists() else "broken-link"
            if record["mode"] == "agent-hook":
                if record.get('kind') == 'personal-hook':
                    from .personal_hooks import current
                    matches = current(target, record['hook_marker'], record['hook_event'], record['hook_group'])
                else:
                    matches = profile(record.get("agent", "codex")).current(target, record["hook_marker"], record["hook_group"],
                                                                            additional_groups=record.get('additional_hook_groups'))
            elif record.get("kind") == "setup":
                block = record.get("block")
                matches = bool(block) and target.read_bytes().decode("utf-8").count(block) == 1
            elif record["mode"] == "copy":
                matches = actual == record["installed_observation"] if "installed_observation" in record else actual.get("hash") == record["hash"]
            else:
                raise Error(f"Unsupported installation mode: {record['mode']}")
            return "matches-last-apply" if matches else "modified-locally"
        except (Error, OSError, ValueError):
            return "unreadable"
