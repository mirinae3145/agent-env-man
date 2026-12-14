"""Offline instruction availability and disposable session evidence."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
import re
import stat
import time
import uuid

from .agents import profile, suffix, instruction_definition, require_prompt_support
from .model import Error, identifier
from .self_update import release_version
from .storage import atomic_write


def default_policy():
    # Existing unqualified callbacks change at the package boundary, even
    # before the next apply. Source-only and unknown versions stay conservative.
    try:
        installed = release_version(version('agent-env-man'))
    except PackageNotFoundError:
        installed = None
    return 'warn' if installed and installed >= (2, 0, 0, 2, 0) else 'legacy'


def installed_policy(record):
    if not record:
        return None
    extra = record.get('additional_hook_groups', {})
    if (record.get('on_unavailable') == 'block_prompt' or record.get('hook_generation')
            or isinstance(extra, dict) and 'UserPromptSubmit' in extra):
        return 'block_prompt'
    return record.get('on_unavailable') or default_policy()


def prepare_policy(item, config, old, record):
    """Keep trusted commands stable on an unchanged apply, never across a downgrade."""
    if item.on_unavailable:
        record['on_unavailable'] = item.on_unavailable
    if item.on_unavailable != 'block_prompt':
        return None
    record['prompt_client'] = require_prompt_support(item.agent)
    generation = (old or {}).get('hook_generation')
    if not (isinstance(generation, str) and re.fullmatch('[0-9a-f]{32}', generation)
            and not old.get('detached')
            and all(record[k] == old.get(k) for k in ('on_unavailable', 'prompt_client', 'entry', 'source'))
            and instruction_definition(item.agent, config, item.source_name, generation)
            == (old['hook_marker'], old['hook_group'], old.get('additional_hook_groups'))):
        generation = uuid.uuid4().hex
    record['hook_generation'] = generation
    return generation


def readable_entry(path, expected):
    """Open for reading without consuming contents or waiting on a raced FIFO."""
    before = expected.lstat()
    if not stat.S_ISREG(before.st_mode) or path.resolve(strict=True) != expected:
        raise Error('Unexpected instruction entry')
    fd = os.open(expected, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(fd)
        if (not os.path.samestat(before, opened) or not os.path.samestat(opened, expected.lstat())
                or path.resolve(strict=True) != expected or not os.path.samestat(opened, path.stat())):
            raise Error('Instruction entry changed during lookup')
    finally:
        os.close(fd)


MAX_IDLE = 30 * 86400


class SessionStorageError(Error):
    """Evidence storage is redirected or not private; status does not inspect it."""


class MissingEvidence(Error):
    """The session has no current startup success to build on."""


@contextmanager
def evidence(config, name, agent, generation, event, stream):
    """Consume success before lookup, committing it again only on normal return.

    Only these callbacks use the directory lock. A killed process releases
    the lock and cannot leave an in-flight lookup marked successful.
    """
    import fcntl

    data = json.load(stream)
    if not isinstance(data, dict):
        raise Error('Invalid hook input')
    session = data.get('session_id')
    source = data.get('source')
    event_name = data.get('hook_event_name')
    del data
    if not isinstance(session, str) or not session.strip():
        raise Error('Missing session identity')
    config = config.expanduser().resolve()
    directory = config.parent / (config.name + '.state') / 'instruction-sessions'
    if directory.resolve() != directory:
        raise SessionStorageError('Redirected session storage')
    directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SessionStorageError('Session storage must be private')
        fcntl.flock(fd, fcntl.LOCK_EX)
        key = sha256(json.dumps([str(config), name, agent, session]).encode()).hexdigest()
        path = directory / key
        expected = sha256(json.dumps([key, generation]).encode()).digest()
        now = time.time()
        fresh = event == 'SessionStart' and source == 'startup'
        valid = False
        try:
            info = path.lstat()
            if (not fresh and stat.S_ISREG(info.st_mode) and info.st_size == len(expected)
                    and 0 <= now - info.st_mtime < MAX_IDLE):
                valid = path.read_bytes() == expected
        except FileNotFoundError:
            pass
        finally:
            path.unlink(missing_ok=True)
        if event_name != event or (event == 'SessionStart' and source not in ('startup', 'resume', 'compact', 'clear')):
            raise Error('Unknown session transition')
        if fresh:
            for old in directory.iterdir():
                if re.fullmatch('[0-9a-f]{64}', old.name):
                    saved = old.lstat()
                    if stat.S_ISREG(saved.st_mode) and now - saved.st_mtime >= MAX_IDLE:
                        old.unlink()
        elif not valid:
            raise MissingEvidence('No valid startup check')
        yield
        atomic_write(path, expected)
    finally:
        os.close(fd)


@dataclass
class InstructionCheck:
    name: str
    agent: str
    event: str
    policy: str | None
    generation: str | None
    problem: str = 'verification incomplete'

    @property
    def strict(self):
        return self.event == 'UserPromptSubmit' or self.policy == 'block_prompt' or self.generation is not None

    @contextmanager
    def session(self, config, stream):
        identifier(self.name)
        if self.strict and self.event != 'SubagentStart':
            self.problem = 'session check unavailable'
            with evidence(config, self.name, self.agent, self.generation, self.event, stream):
                self.problem = 'verification incomplete'
                yield
        else:
            yield

    def lookup(self, session):
        record = session.state.data['items'].get(f'{self.name}:hook{suffix(self.agent)}')
        saved = installed_policy(record)
        if self.strict or saved == 'block_prompt':
            invoked = self.policy
            self.policy = 'block_prompt'
            if (invoked != self.policy or not self.generation or not record
                    or record.get('kind') != 'instruction-hook' or record.get('agent') != self.agent
                    or record.get('source_name') != self.name or record.get('on_unavailable') != self.policy
                    or record.get('hook_generation') != self.generation
                    or 'UserPromptSubmit' not in record.get('additional_hook_groups', {})):
                self.problem = 'hook policy or generation mismatch'
                raise Error(self.problem)
        else:
            self.policy = saved or default_policy()
        if session.state.data['pending'] is not None:
            self.problem = 'recovery pending'
            session.state.ready()
        self.problem = 'entry unavailable'
        result = session.manager.hook_context(self.name, self.agent, self.event)
        self.problem = 'verification incomplete'
        return result, False

    def failure(self, exc):
        adapter = profile(self.agent)
        if not self.strict and (self.policy or default_policy()) == 'legacy':
            message = f'AEM instruction root lookup failed: {exc}'
            result = (adapter.failure(message) if self.event == 'SessionStart'
                      else adapter.failure(message, event=self.event))
            return result, adapter.failure_to_stderr, adapter.failure_exit_code

        try:
            name = identifier(self.name)
        except Error:
            name = 'invalid-bundle'
        # Point to status, not locate: locate skips the entry and hook checks
        # that fail here. Concurrent AEM work fails a check too, with nothing to repair.
        message = (f'AEM instruction check failed for {name} in {self.agent} ({self.problem}). '
                   'Run aem status, repair any reported problem and start a fresh session. '
                   'Another AEM operation may also have interrupted the check.')
        if isinstance(exc, SessionStorageError):
            message = (f'AEM instruction check failed for {name} in {self.agent} (session storage not private). '
                       'Make instruction-sessions in the AEM state directory a directory owned by you, '
                       'without group or other access and not redirected, then start a fresh session.')
        elif isinstance(exc, MissingEvidence):
            message = (f'AEM instruction check failed for {name} in {self.agent} (no valid startup check). '
                       'An earlier check in this session failed, its evidence expired, or the session '
                       'started before this hook. Run aem status, repair any reported problem '
                       'and start a fresh session.')
        elif self.problem == 'recovery pending':
            message = (f'AEM could not verify {name} in {self.agent} while a transaction was pending recovery. '
                       'Wait for running AEM operations, inspect aem status before aem recover, '
                       'then start a fresh session.')
        if self.event == 'UserPromptSubmit':
            result = adapter.block_prompt(message)
        elif self.strict and self.event == 'SessionStart' and adapter.stop_on_start_failure:
            result = adapter.failure(message)
        else:
            if self.event == 'SubagentStart':
                message += ' Child creation may proceed.'
            result = {'systemMessage': message, 'hookSpecificOutput': {
                'hookEventName': self.event, 'additionalContext': message}}
        return result, False, 0
