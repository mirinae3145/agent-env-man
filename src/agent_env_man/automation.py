"""Device-level orchestration; full runs use one clock and a fresh installed CLI."""
import time

from .model import Error
from .updates import (TRIGGERS, package_constraints, policy_fields,
                      run_updates, run_settings_updates)
from . import catalog, self_update

MODES = ('off', 'policies', 'full')
FIELDS = (('mode', 'automation'), ('trigger', 'automation_trigger'),
          ('min_interval', 'automation_interval'), ('timeout', 'automation_timeout'))


def policy(value):
    if not isinstance(value, dict) or set(value) - {'mode', 'trigger', 'min_interval', 'timeout', 'skip_unsupported'}:
        raise Error('automation accepts only mode, trigger, min_interval, timeout, and skip_unsupported')
    if value.get('mode', 'policies') not in MODES:
        raise Error('automation.mode must be off, policies, or full')
    if not isinstance(value.get('skip_unsupported', False), bool):
        raise Error('automation.skip_unsupported must be Boolean')
    # Accept the legacy field without suppressing failures on supported hosts.
    fields = {k: v for k, v in value.items() if k not in ('mode', 'skip_unsupported')}
    return {'mode': value.get('mode', 'policies'),
            **policy_fields({'trigger': ['shell-start', 'agent-start'], 'min_interval': 3600, 'timeout': 30}, 'automation defaults'),
            **policy_fields(fields, 'automation')}


def set_options(document, args):
    values = {field: getattr(args, option) for field, option in FIELDS if getattr(args, option, None) is not None}
    if values:
        document.setdefault('automation', {}).update(values)
        policy(document['automation'])
    return bool(values)


def runtime(settings):
    self_update.validate(settings)
    if any(k not in settings for k in ('python', 'uv', 'tool_dir', 'bin_dir')):
        raise Error('Full automation requires runtime registration through scripts/setup.py')


def result_path(config):
    return config.state_dir / 'automation.json'


def status(config):
    return {'policy': policy(config.doc.get('automation', {})),
            'last_attempt': self_update.read_result(result_path(config))}


def schedule(config, trigger, *, dry_run=False):
    settings = dict(config.doc.get('self_update', {}))
    runtime(settings)
    current = time.time()
    previous = self_update.read_result(result_path(config))
    if trigger not in config.automation['trigger']:
        return {'mode': 'full', 'status': 'not-triggered'}
    if current - previous.get('time', 0) < config.automation['min_interval']:
        return {'mode': 'full', 'status': 'throttled'}
    if dry_run:
        return {'mode': 'full', 'status': 'planned', 'policy': config.automation,
                'stages': ['tool', 'catalog', 'content']}
    return self_update.launch(config, settings, {'mode': 'full', 'time': current, 'trigger': trigger, 'binding': self_update.full_binding(config.doc)},
                              filename='automation.json', extra={'full': True,
                              'saved_automation': dict(config.doc.get('automation', {}))})


def run(manager, trigger, *, dry_run=False):
    if trigger not in TRIGGERS:
        raise Error(f'Unknown automatic update trigger: {trigger}')
    config, state = manager.config, manager.state
    mode = config.automation['mode']
    if mode == 'off':
        return {'mode': mode, 'status': 'disabled', 'outcomes': [], 'failed': False}
    state.ready()
    if mode == 'full':
        report = schedule(config, trigger, dry_run=dry_run)
        if dry_run and report['status'] == 'planned':
            report['content'], failed = full_content(manager, config.automation['timeout'], dry_run=True)
            report['failed'] = failed
            if failed:
                report['status'] = 'failed'
        return report
    result = {'mode': mode, 'outcomes': [], 'failed': False}
    try:
        result['self_update'] = self_update.schedule(config, automatic=True, dry_run=dry_run)
    except (Error, OSError, ValueError) as exc:
        result['self_update'] = {'status': 'failed', 'error': str(exc)}
    try:
        result['catalog_update'], failed = catalog.run_auto(config, state, trigger, dry_run=dry_run)
        if failed:
            raise Error('Automatic catalog update failed; skill and settings updates skipped')
        if result['catalog_update']['status'] == 'updated':
            from .model import Config
            from .manager import Manager
            manager = Manager(Config(config.path), state)
        result['outcomes'], result['failed'] = run_updates(manager, trigger, dry_run=dry_run)
        result['settings_updates'], failed = run_settings_updates(manager, trigger, dry_run=dry_run)
        result['failed'] |= failed
    except (Error, OSError, ValueError) as exc:
        result.update(failed=True, error=str(exc))
        result.setdefault('catalog_update', {'status': 'failed', 'error': str(exc)})
    return result


def full_content(manager, timeout, *, dry_run=False):
    """Prepare/update eligible sources, then apply only after delivery succeeds.

    Explicit manual policies remain excluded. Instruction components sharing
    an agent are excluded together if any component is detached, preventing
    hook selection from implicitly expanding into a preserved installation.
    Shared Git checkouts retain their ordinary cross-consumer link effects.
    A package checkout needs agreement from all its managed skills and
    directories to advance. Otherwise it is fetched, and selected skills
    and directories are applied at the current checkout revision. A missing
    checkout stays unprepared, because a fresh clone could describe a package
    version this machine never installed. So does an item declared after
    preparation that the current revision cannot provide. Their instructions
    and settings are never installed or applied here, although a linked
    instruction follows a checkout that another item's sync policy advances.
    """
    bindings = manager.config.sources
    policies = manager.config.full_update_policies()
    holds, detached = package_constraints(manager, policies, bindings)
    held_sync = {}
    policies = {**policies, **manager.config.settings_update_policies(full=True)}
    sources, items, excluded, checks, held = [], [], [], [], []
    for name, source in bindings.items():
        if name in manager.config._hooks:
            excluded.append({'source': name, 'reason': 'personal-hook-requires-explicit-apply'})
            continue
        if name in policies and policies[name]['trigger'] == ['manual']:
            excluded.append({'source': name, 'reason': 'manual'})
            continue
        if name in detached:
            excluded.append({'source': name, 'reason': 'detached'})
            continue
        sync = policies.get(name, {}).get('action') == 'sync'
        if sync and source.path in holds:
            held_sync[name] = holds[source.path]
        packaged = manager.config.package(name) is not None and (not sync or name in held_sync)
        if packaged:
            checks.append(name)
            if not prepared(manager, source):
                continue
        declarations = manager.config.declarations(source)
        shared = next((item for item in declarations if item.shared_bundle), None)
        if shared and (any(manager.state.data['items'].get(item.key, {}).get('detached') for item in declarations)
                       or any(r.get('bundle_key') == shared.key and r.get('detached')
                              for r in manager.state.data['items'].values())):
            excluded.append({'source': name, 'reason': 'detached'})
            continue
        detached_agents = {item.agent for item in declarations if item.kind not in ('skill', 'directory')
                           and manager.state.data['items'].get(item.key, {}).get('detached')}
        selected = [item.key for item in declarations
                    if not manager.state.data['items'].get(item.key, {}).get('detached')
                    and (item.kind in ('skill', 'directory') or item.agent not in detached_agents)]
        if packaged:
            # Applying at the current revision installs newly declared skills
            # and directories without preparing, so HEAD cannot move.
            held.extend(item.key for item in declarations
                        if item.key in selected and item.kind in ('skill', 'directory'))
            continue
        if not selected:
            excluded.append({'source': name, 'reason': 'detached'})
            continue
        sources.append(name)
        items.extend(selected)
    # Updating a checkout for a sync item already reports its move, so a
    # fetch-only check of the same checkout would add a pending-revision
    # notice that the run itself makes obsolete.
    advancing = {bindings[name].path for name in sources}
    checks = [name for name in checks if bindings[name].path not in advancing]
    report = {'sources': sources, 'excluded': excluded}
    if checks:
        report['checked_sources'] = checks
    if held_sync:
        report['held_sync'] = held_sync
    if not sources and not checks:
        return {**report, 'status': 'skipped'}, False
    if items or held:
        try:
            manager.selected(items + held)
        except (Error, OSError, ValueError) as exc:
            return {**report, 'status': 'failed', 'error': str(exc)}, True
    if dry_run:
        return {**report, 'status': 'planned', 'network': False,
                'notice': 'Local catalog only; content is checked again after catalog update.'}, False
    # Checks never change content, so their failures do not stop delivery.
    report['check'], check_failed = check_packages(manager, checks, timeout)
    for row in report['check']:
        if row['source'] in held_sync:
            row['checkout_held_by'] = held_sync[row['source']]
    if sources:
        report['prepare'], failed = manager.prepare_skills(sources, timeout=timeout, defer_payloads=True)
        if failed:
            return {**report, 'status': 'failed'}, True
        report['update'], failed = manager.update(sources, timeout=timeout, prepare_settings=True)
        if failed:
            return {**report, 'status': 'failed'}, True
    if items or held:
        report['apply'] = manager.apply(items + held, timeout=timeout)
    if check_failed:
        return {**report, 'status': 'failed'}, True
    return {**report, 'status': 'completed'}, False


def prepared(manager, source):
    """Whether a held binding can be fetched and applied at the current revision.

    Held checkouts are neither prepared nor advanced. A missing checkout, a
    binding declared after preparation without a recorded branch, or a new
    skill or directory whose payload exists only upstream therefore waits for
    an explicit bootstrap or update; applying it would fail the shared apply
    for every source in the run.
    """
    if not source.path.is_dir():
        return False
    try:
        manager.delivery_source(source)
    except Error:
        return False
    records = manager.state.data['items']
    return all(item.source.exists() for item in manager.config.declarations(source)
               if item.kind in ('skill', 'directory') and item.key not in records)


def check_packages(manager, names, timeout):
    """Fetch package-declared sources without advancing them, reporting drift."""
    from .git_source import Git, now
    from .updates import package_notice
    if not names:
        return [], False
    rows, failed, fetch_cache = [], False, {}
    sources = manager.config.sources
    for name in names:
        row = {'source': name}
        try:
            if not prepared(manager, sources[name]):
                # Unprepared sources wait for an explicit bootstrap or update.
                row['status'] = 'not-prepared'
            else:
                source = manager.delivery_source(sources[name])
                git = Git(timeout, fetch_cache=fetch_cache)
                revision = git.fetch(source)
                manager.state.data['sources'].setdefault(name, {}).update(
                    last_fetch=now(), observed_revision=revision)
                row.update(status='checked', remote_relation=git.relation(source, revision=revision))
                if row['remote_relation'] == 'behind':
                    row.update(package_notice(manager.config.package(name)))
        except (Error, OSError, ValueError) as exc:
            failed = True
            row.update(status='failed', error=str(exc))
        rows.append(row)
    manager.state.save()
    return rows, failed


def complete(manager, token):
    """Continue a worker-authorized run using the currently installed package."""
    config, state = manager.config, manager.state
    saved = self_update.read_result(result_path(config))
    if (config.automation['mode'] != 'full' or saved.get('token') != token
            or saved.get('status') != 'continuing'
            or saved.get('binding') != self_update.full_binding(config.doc)):
        raise Error('No matching full automation continuation')
    state.ready()
    report = dict(saved)
    report['stages'] = dict(saved.get('stages', {}))
    try:
        if config.catalog_source:
            from types import SimpleNamespace
            outcome, failed = catalog.command(config, state, SimpleNamespace(
                catalog_command='update', timeout=config.automation['timeout']))
            report['stages']['catalog'] = outcome
            if failed:
                raise Error('Catalog stage failed; content stage skipped')
            from .model import Config
            from .manager import Manager
            manager = Manager(Config(config.path), state)
        else:
            report['stages']['catalog'] = {'status': 'skipped', 'reason': 'local-or-unbound'}
        report['stages']['content'], failed = full_content(manager, config.automation['timeout'])
        report['status'] = 'failed' if failed else 'completed'
    except (Error, OSError, ValueError) as exc:
        report.update(status='failed', error=str(exc))
        report['stages'].setdefault('content', {'status': 'skipped'})
    report['finished'] = time.time()
    self_update.write_json(result_path(config), report)
    return report, report['status'] == 'failed'
