"""Availability policy across installation, client events and maintenance."""

from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from unittest.mock import patch

import tomlkit

from agent_env_man.instruction_policy import SessionStorageError, evidence
from agent_env_man.model import Config
from agent_env_man.storage import State, lock
from test_setup import SetupFixture


class InstructionPolicy(SetupFixture):
    def setUp(self):
        super().setUp()
        self.configure()
        self.client = self.executable.parent / 'codex'
        self.client.write_text('#!/bin/sh\necho codex-cli 0.177.4\n')
        self.client.chmod(0o755)
        search = patch.dict(os.environ, PATH=str(self.client.parent) + os.pathsep + os.environ['PATH'])
        search.start()
        self.addCleanup(search.stop)
        self.entry = self.bundle / 'start.md'
        self.directory = Config(self.config).state_dir
        self.cache = self.directory / 'instruction-sessions'

    def policy(self, value, *, multi=False, copy=False):
        doc = tomlkit.parse(self.catalog.read_text())
        item = doc['instructions']['personal']
        if value is None:
            item.pop('on_unavailable', None)
        else:
            item['on_unavailable'] = value
        if multi:
            item['install'].pop('entry', None)
            item['install']['bundle']['shared'] = True
        if copy:
            item['install']['bundle']['mode'] = 'copy'
        self.catalog.write_text(tomlkit.dumps(doc))

    def install(self, **options):
        self.policy('block_prompt', **options)
        self.run_cli('apply')
        return self.state()['items']['personal:hook']

    def invoke(self, event='UserPromptSubmit', session='one', source='startup', *, record=None, agent='codex'):
        if record is None:
            key = 'personal:hook' + ('' if agent == 'codex' else '@' + agent)
            record = self.state()['items'][key]
        group = record['hook_group'] if event == 'SessionStart' else record['additional_hook_groups'][event]
        command = shlex.split(group['hooks'][0]['command'])
        data = {'session_id': session, 'hook_event_name': event, 'source': source, 'prompt': 'private input'}
        result = subprocess.run(command, input=json.dumps(data), capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertNotIn('private input', result.stdout)
        return json.loads(result.stdout)

    def test_validation_and_all_destination_preflight(self):
        for value in ('block', False, 1, [], {}):
            self.policy(value)
            self.assertIn('on_unavailable', self.run_cli('apply', code=1))
        self.policy('block_prompt')
        self.client.write_text('#!/bin/sh\necho codex-cli 0.177.5\n')
        self.assertIn('codex-cli 0.177.4', self.run_cli('apply', code=1))
        self.assertFalse(self.agent.exists())
        self.client.write_text('#!/bin/sh\necho codex-cli 0.177.4\n')
        self.setup_cli('--agent', 'codex', '--agent', 'claude-lab')
        self.policy('block_prompt', multi=True)
        before = self.state()
        self.assertIn('claude-lab', self.run_cli('apply', code=1))
        self.assertEqual(before, self.state())
        self.assertFalse((self.agent / 'AGENTS.md').exists())
        self.run_cli('apply', '--agent', 'codex')

    def test_warning_output_and_beta_upgrade(self):
        self.setup_cli('--agent', 'codex', '--agent', 'claude')
        self.policy(None, multi=True)
        self.run_cli('apply')
        original = self.state()['items']['personal:hook']['hook_group']
        self.policy('warn')
        self.run_cli('apply')
        self.assertEqual(original, self.state()['items']['personal:hook']['hook_group'])
        self.entry.unlink()
        for agent in ('codex', 'claude'):
            for event in ('SessionStart', 'SubagentStart'):
                result = self.invoke(event, agent=agent)
                self.assertEqual(set(result), {'systemMessage', 'hookSpecificOutput'})
                self.assertEqual(result['hookSpecificOutput']['hookEventName'], event)
                self.assertEqual(result['systemMessage'], result['hookSpecificOutput']['additionalContext'])
                self.assertIn('for personal in ' + agent, result['systemMessage'])
                self.assertIn('aem status', result['systemMessage'])
                self.assertNotIn(str(self.root), result['systemMessage'])
        self.assertFalse(self.cache.exists())

    def test_default_changes_on_package_replacement_without_apply(self):
        self.run_cli('apply')
        for release in ('2.0.0b7', '2.0.0b8', '2.0.0rc1', '2.0.0'):
            with patch('agent_env_man.instruction_policy.version', return_value=release):
                response = self.run_cli('agent-hook', 'missing', '--agent', 'codex')
                self.assertEqual('continue' in response, 'b' in release)
                self.assertEqual('hookSpecificOutput' in response, 'b' not in release)

    def test_lost_entry_and_repair_do_not_admit_old_session(self):
        self.install()
        saved = self.state()
        self.assertEqual(self.invoke()['decision'], 'block')
        self.entry.unlink()
        # The failure message sends users to status, which must show the cause.
        entry, = (r for r in self.run_cli('status')['items'] if r['item'] == 'personal:entry')
        self.assertEqual(entry['status'], 'unavailable')
        self.assertFalse(self.invoke('SessionStart')['continue'])
        self.assertIn('Child creation', self.invoke('SubagentStart')['systemMessage'])
        for _ in range(2):
            self.assertEqual(self.invoke()['decision'], 'block')
        self.entry.write_text('restored')
        self.assertFalse(self.invoke('SessionStart', source='resume')['continue'])
        self.assertEqual(self.invoke()['decision'], 'block')
        self.assertIn('hookSpecificOutput', self.invoke('SessionStart', 'new'))
        self.assertEqual(self.invoke(session='new'), {})
        self.assertEqual(self.invoke()['decision'], 'block')
        self.entry.unlink()
        self.assertIn('entry unavailable', self.invoke(session='new')['reason'])
        self.entry.write_text('restored')
        self.assertEqual(self.invoke(session='new')['decision'], 'block')
        self.assertEqual(self.state(), saved)

    def test_copies_resume_detach_and_corrupt_or_expired_evidence(self):
        self.install(copy=True)
        self.run_cli('detach', 'personal:entry', 'personal:bundle')
        self.catalog.unlink()
        shutil.rmtree(self.external)
        self.invoke('SessionStart')
        for source in ('resume', 'clear', 'compact'):
            self.assertIn('hookSpecificOutput', self.invoke('SessionStart', source=source))
            self.assertEqual(self.invoke(), {})
        path, = self.cache.iterdir()
        self.assertNotIn(b'private input', path.read_bytes())
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_bytes(b'invalid')
        self.assertEqual(self.invoke()['decision'], 'block')
        self.invoke('SessionStart')
        os.utime(path, (1, 1))
        guard, = self.directory.glob('instruction-session-*')
        self.assertEqual(guard.stat().st_mode & 0o777, 0o600)
        os.utime(guard, (1, 1))
        self.invoke('SessionStart', 'other')
        self.assertFalse(path.exists())
        self.assertFalse(guard.exists())
        self.assertEqual(self.invoke()['decision'], 'block')
        self.assertEqual(self.invoke(session=None)['decision'], 'block')
        self.assertFalse(self.invoke('SessionStart', 'fork', 'fork')['continue'])

    def test_missing_evidence_and_shared_storage_name_their_cause(self):
        self.install()
        self.assertIn('no valid startup check', self.invoke()['reason'])
        self.invoke('SessionStart')
        # Status cannot show storage permissions, so the message must.
        self.cache.chmod(0o755)
        self.assertIn('session storage not private', self.invoke()['reason'])
        self.assertIn('session storage not private', self.invoke('SessionStart', 'new')['stopReason'])
        self.cache.chmod(0o700)
        self.assertEqual(self.invoke().get('decision'), 'block')
        self.invoke('SessionStart', 'new')
        self.assertEqual(self.invoke(session='new'), {})

    def test_redirected_storage_invalidates_only_the_checked_session(self):
        self.install()
        self.invoke('SessionStart')
        self.invoke('SessionStart', 'other')
        saved = self.directory / 'original'
        self.cache.rename(saved)
        self.cache.symlink_to(saved, target_is_directory=True)
        before = {p.name: p.read_bytes() for p in saved.iterdir()}
        self.assertIn('session storage not private', self.invoke('SessionStart')['stopReason'])
        self.assertEqual({p.name: p.read_bytes() for p in saved.iterdir()}, before)
        self.cache.unlink()
        saved.rename(self.cache)
        self.assertEqual(self.invoke().get('decision'), 'block')
        self.assertEqual(self.invoke(session='other'), {})
        self.assertIn('hookSpecificOutput', self.invoke('SessionStart'))
        self.assertEqual(self.invoke(), {})

    def test_session_lock_failure_invalidates_prior_success(self):
        self.install()
        self.invoke('SessionStart')
        guard, = self.directory.glob('instruction-session-*')
        guard.chmod(0o644)
        self.assertEqual(self.invoke()['decision'], 'block')
        guard.chmod(0o600)
        self.assertEqual(self.invoke().get('decision'), 'block')

    def test_storage_redirected_during_lookup_cannot_receive_evidence(self):
        record = self.install()
        self.invoke('SessionStart')
        saved = self.directory / 'original'
        target = self.directory / 'redirected'
        target.mkdir(mode=0o700)
        data = io.StringIO(json.dumps({'session_id': 'one', 'hook_event_name': 'UserPromptSubmit'}))
        with self.assertRaises(SessionStorageError):
            with evidence(self.config, 'personal', 'codex', record['hook_generation'], 'UserPromptSubmit', data):
                self.cache.rename(saved)
                self.cache.symlink_to(target, target_is_directory=True)
        self.assertEqual(list(target.iterdir()), [])
        self.cache.unlink()
        saved.rename(self.cache)
        self.assertEqual(self.invoke()['decision'], 'block')

    def test_independent_prompt_completes_during_another_sessions_lookup(self):
        record = self.install()
        self.invoke('SessionStart')
        self.invoke('SessionStart', 'other')
        data = io.StringIO(json.dumps({'session_id': 'one', 'hook_event_name': 'UserPromptSubmit'}))
        with ThreadPoolExecutor(max_workers=2) as pool:
            with evidence(self.config, 'personal', 'codex', record['hook_generation'], 'UserPromptSubmit', data):
                same = pool.submit(self.invoke, record=record)
                other = pool.submit(self.invoke, session='other', record=record)
                self.assertEqual(other.result(timeout=5), {})
                self.assertFalse(same.done())
            self.assertEqual(same.result(timeout=5), {})

    def test_snapshot_lock_and_recovery(self):
        self.install()
        self.invoke('SessionStart')
        with lock(self.directory):
            self.assertEqual(self.invoke(), {})
        state = State(self.directory)
        state.data['pending'] = {'transaction': 'untrusted'}
        state.save()
        result = self.invoke()
        self.assertNotIn('untrusted', result['reason'])
        state.data['pending'] = None
        state.save()
        self.assertEqual(self.invoke()['decision'], 'block')
        self.invoke('SessionStart')
        installation = self.root / 'install'
        data = io.StringIO(json.dumps({'session_id': 'one', 'hook_event_name': 'UserPromptSubmit'}))
        record = self.state()['items']['personal:hook']
        with lock(installation), patch('agent_env_man.cli_runtime.self_update.installation_lock',
                                       return_value=installation), patch('sys.stdin', data):
            response = self.run_cli('agent-hook', 'personal', '--agent', 'codex', '--on-unavailable',
                                    'block_prompt', '--hook-generation', record['hook_generation'],
                                    '--hook-event', 'UserPromptSubmit')
        self.assertEqual(response['decision'], 'block')
        self.assertEqual(self.invoke()['decision'], 'block')

    def test_policy_transition_conflict_and_stale_commands(self):
        self.agent.mkdir()
        hooks = self.agent / 'hooks.json'
        custom = {'hooks': [{'type': 'command', 'command': 'echo other'}]}
        hooks.write_text(json.dumps({'hooks': {'UserPromptSubmit': [custom]}}))
        old = self.install()
        self.invoke('SessionStart')
        installed = hooks.read_bytes()
        self.run_cli('apply')
        self.assertEqual(hooks.read_bytes(), installed)
        self.assertEqual(self.invoke(), {})
        self.policy('warn')
        self.assertEqual(self.invoke(), {})
        def status():
            return next(r for r in self.run_cli('status')['items'] if r['item'] == 'personal:hook')
        self.assertEqual(status()['requested_on_unavailable'], 'warn')
        self.assertEqual(status()['installed_on_unavailable'], 'block_prompt')
        preview = self.run_cli('apply', '--dry-run', '--item', 'personal:entry')[-1]
        self.assertEqual(preview['previous_on_unavailable'], 'block_prompt')
        self.assertEqual(preview['removed_hook_events'], ['UserPromptSubmit'])
        self.assertEqual(hooks.read_bytes(), installed)
        doc = json.loads(installed)
        handler = doc['hooks']['UserPromptSubmit'][1]['hooks'][0]
        self.assertEqual(handler.pop('onFailure'), 'block')
        hooks.write_text(json.dumps(doc))
        self.assertEqual(status()['registration'], 'changed')
        self.run_cli('apply', code=1)
        self.assertEqual(json.loads(hooks.read_text()), doc)
        hooks.write_bytes(installed)
        self.run_cli('apply')
        self.assertEqual(json.loads(hooks.read_text())['hooks']['UserPromptSubmit'], [custom])
        self.assertEqual(self.invoke(record=old)['decision'], 'block')
        new = self.install()
        self.assertNotEqual(new['hook_generation'], old['hook_generation'])
        self.assertFalse(self.invoke('SessionStart', record=old)['continue'])
        self.assertEqual(self.invoke()['decision'], 'block')

    def test_retiring_changed_or_removed_prompt_group_requires_replace(self):
        record = self.install()
        hooks = Path(record['target'])
        # The client update that ends verified support must not trap the policy.
        self.client.write_text('#!/bin/sh\necho codex-cli 0.178.0\n')
        doc = json.loads(hooks.read_text())
        doc['hooks']['UserPromptSubmit'] = []
        hooks.write_text(json.dumps(doc))
        self.policy('warn')
        self.assertIn('--replace', self.run_cli('apply', '--item', 'personal:entry', code=1))
        self.assertEqual(json.loads(hooks.read_text()), doc)
        self.run_cli('apply', '--item', 'personal:entry', '--replace')
        self.assertEqual(json.loads(hooks.read_text())['hooks']['UserPromptSubmit'], [])
        self.assertEqual(self.state()['items']['personal:hook']['on_unavailable'], 'warn')

        self.client.write_text('#!/bin/sh\necho codex-cli 0.177.4\n')
        record = self.install()
        self.run_cli('detach', 'personal:entry')
        doc = json.loads(hooks.read_text())
        handler = doc['hooks']['UserPromptSubmit'][0]['hooks'][0]
        handler['timeout'] = 30
        hooks.write_text(json.dumps(doc))
        self.policy(None)
        self.run_cli('apply', '--item', 'personal:entry', '--reattach', code=1)
        self.run_cli('apply', '--item', 'personal:entry', '--reattach', '--replace')
        self.assertEqual(json.loads(hooks.read_text())['hooks']['UserPromptSubmit'], [])
        self.assertFalse(self.state()['items']['personal:hook'].get('detached'))

    def test_downgrade_requires_replace_after_hook_file_deletion(self):
        record = self.install()
        hooks = Path(record['target'])
        hooks.unlink()
        self.policy('warn')
        for options in (('--dry-run',), ()):
            self.assertIn('--replace', self.run_cli('apply', '--item', 'personal:entry', *options, code=1))
            self.assertFalse(hooks.exists())
            self.assertEqual(self.state()['items']['personal:hook'], record)
        self.run_cli('apply', '--item', 'personal:entry', '--replace')
        self.assertEqual(set(json.loads(hooks.read_text())['hooks']), {'SessionStart', 'SubagentStart'})
        self.assertEqual(self.state()['items']['personal:hook']['on_unavailable'], 'warn')

    def test_downgrade_refuses_surviving_strict_commands_even_with_replace(self):
        record = self.install()
        hooks = Path(record['target'])
        installed = hooks.read_bytes()
        self.policy('warn')
        for change in ('removed marker', 'edited marker', 'extra copy'):
            with self.subTest(change=change):
                doc = json.loads(installed)
                groups = doc['hooks']['UserPromptSubmit']
                handler = groups[0]['hooks'][0]
                if change == 'removed marker':
                    del handler['statusMessage']
                elif change == 'edited marker':
                    handler['statusMessage'] = 'custom'
                    handler['command'] = 'exec ' + handler['command']
                else:
                    groups.append({'hooks': [{'type': 'command', 'command': handler['command']}]})
                modified = json.dumps(doc).encode()
                hooks.write_bytes(modified)
                for options in (('--replace', '--dry-run'), ('--replace',), ()):
                    error = self.run_cli('apply', '--item', 'personal:entry', *options, code=1)
                    self.assertIn('reconcile', error)
                    self.assertEqual(hooks.read_bytes(), modified)
                    self.assertEqual(self.state()['items']['personal:hook'], record)

    def test_concurrent_submissions_and_interrupted_downgrade(self):
        old = self.install()
        self.invoke('SessionStart')
        with ThreadPoolExecutor(max_workers=3) as pool:
            responses = list(pool.map(lambda _: self.invoke(record=old), range(3)))
        self.assertEqual(responses, [{}, {}, {}])
        path = Path(old['target'])
        before = path.read_bytes()
        self.policy(None)
        replace = os.replace

        def interrupt(src, dst):
            replace(src, dst)
            if Path(dst) == path and Path(src).name.startswith('.aem-stage-'):
                raise KeyboardInterrupt('interrupted hook transaction')

        with patch('agent_env_man.manager.os.replace', side_effect=interrupt):
            self.run_cli('apply', code=1)
        self.assertIn('recovery', self.invoke(record=old)['reason'])
        self.run_cli('recover')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.invoke(record=old)['decision'], 'block')
        self.run_cli('apply')
        self.assertEqual(json.loads(path.read_text())['hooks']['UserPromptSubmit'], [])

    def test_entry_substitution_during_open_and_invalid_input(self):
        record = self.install()
        self.invoke('SessionStart')
        command = shlex.split(record['additional_hook_groups']['UserPromptSubmit']['hooks'][0]['command'])
        result = subprocess.run(command, input='{"prompt": "untrusted",', text=True, capture_output=True)
        self.assertEqual(json.loads(result.stdout)['decision'], 'block')
        self.assertNotIn('untrusted', result.stdout + result.stderr)
        original = os.open

        def substitute(path, flags, *args, **kwargs):
            fd = original(path, flags, *args, **kwargs)
            if path == self.entry:
                self.entry.rename(self.bundle / 'original')
                self.entry.write_text('substituted')
            return fd

        event = io.StringIO(json.dumps({'session_id': 'one', 'hook_event_name': 'UserPromptSubmit'}))
        with patch('os.open', side_effect=substitute), patch('sys.stdin', event):
            response = self.run_cli(*command[5:])
        self.assertIn('entry unavailable', response['reason'])
        self.assertEqual(self.invoke()['decision'], 'block')

    def test_named_instances_do_not_share_evidence(self):
        self.setup_cli('--agent', 'codex', '--agent', 'codex-lab')
        self.install(multi=True)
        self.invoke('SessionStart')
        self.assertEqual(self.invoke(agent='codex-lab')['decision'], 'block')
        self.assertEqual(self.invoke(), {})
        self.invoke('SessionStart', agent='codex-lab')
        self.assertEqual(self.invoke(agent='codex-lab'), {})
