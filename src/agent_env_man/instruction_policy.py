"""Offline instruction availability and disposable session evidence."""

from contextlib import ExitStack, contextmanager, suppress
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
_LOCK_PREFIX = 'instruction-session-'
_TOKEN_SIZE = 32


class SessionStorageError(Error):
    """Evidence storage is redirected or not private; status does not inspect it."""


class MissingEvidence(Error):
    """The session has no current startup success to build on."""


@contextmanager
def _session_lock(state, key, *, wait=True):
    """Keep the lock and one half of the evidence outside the directory being checked."""
    import fcntl

    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    while True:
        fd = os.open(_LOCK_PREFIX + key, flags, 0o600, dir_fd=state)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            info = os.fstat(fd)
            if not info.st_nlink:
                # A fresh start pruned this lock while we waited. Lock its successor.
                continue
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.getuid() or info.st_mode & 0o077):
                raise SessionStorageError('Invalid session lock')
            yield fd
            return
        finally:
            os.close(fd)


def _check_directory(state, directory):
    info = os.fstat(directory)
    if (info.st_uid != os.getuid() or info.st_mode & 0o077
            or not os.path.samestat(info, os.stat('instruction-sessions', dir_fd=state, follow_symlinks=False))):
        raise SessionStorageError('Session storage must be private')


@contextmanager
def _session_directory(state):
    with suppress(FileExistsError):
        os.mkdir('instruction-sessions', mode=0o700, dir_fd=state)
    try:
        fd = os.open('instruction-sessions', os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=state)
    except OSError as exc:
        raise SessionStorageError('Cannot open session storage') from exc
    try:
        _check_directory(state, fd)
        yield fd
    finally:
        os.close(fd)


def _prune_sessions(state, directory, now):
    """Recheck expired records under their own locks, skipping active checks."""
    def expired(parent, name):
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        return stat.S_ISREG(info.st_mode) and now - info.st_mtime >= MAX_IDLE

    for parent, prefix in ((directory, ''), (state, _LOCK_PREFIX)):
        for name in os.listdir(parent):
            if not re.fullmatch(prefix + '[0-9a-f]{64}', name):
                continue
            key = name[len(prefix):]
            try:
                if expired(parent, name):
                    with _session_lock(state, key, wait=False):
                        if expired(parent, name):
                            os.unlink(name, dir_fd=parent)
            except (OSError, SessionStorageError):
                continue  # Busy, already removed or inaccessible to this callback.


def _consume(directory, key, expected, now):
    try:
        info = os.stat(key, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    try:
        if not stat.S_ISREG(info.st_mode) or not 0 <= now - info.st_mtime < MAX_IDLE:
            return False
        fd = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, 'rb') as stream:
            return os.path.samestat(info, os.fstat(fd)) and stream.read(len(expected) + 1) == expected
    finally:
        os.unlink(key, dir_fd=directory)


@contextmanager
def evidence(config, name, agent, generation, event, stream):
    """Consume success before lookup, committing it again only on normal return."""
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
    key = sha256(json.dumps([str(config), name, agent, session]).encode()).hexdigest()
    binding = json.dumps([key, generation]).encode()
    with ExitStack() as stack:
        state = os.open(config.parent / (config.name + '.state'), os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, state)
        try:
            lock = stack.enter_context(_session_lock(state, key))
            token = os.pread(lock, _TOKEN_SIZE + 1, 0)
            os.ftruncate(lock, 0)
        except (OSError, SessionStorageError):
            # If the lock itself is unusable, invalidate the other half instead.
            with _session_directory(state) as directory, suppress(FileNotFoundError):
                os.unlink(key, dir_fd=directory)
            raise

        # A failed or killed check leaves no matching pair, even if the
        # evidence directory is unsafe and we cannot touch its contents.
        directory = stack.enter_context(_session_directory(state))
        now = time.time()
        expected = sha256(binding + token).digest()
        valid = _consume(directory, key, expected, now) and len(token) == _TOKEN_SIZE
        if event_name != event or (event == 'SessionStart' and source not in ('startup', 'resume', 'compact', 'clear')):
            raise Error('Unknown session transition')
        if event == 'SessionStart' and source == 'startup':
            _prune_sessions(state, directory, now)
        elif not valid:
            raise MissingEvidence('No valid startup check')
        yield

        _check_directory(state, directory)
        token = os.urandom(_TOKEN_SIZE)
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        with os.fdopen(fd, 'wb') as output:
            output.write(sha256(binding + token).digest())
        if os.write(lock, token) != len(token):
            raise OSError('Incomplete session token')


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
                       'Check instruction-sessions and the instruction-session-* lock files in the AEM state directory. '
                       'They must be owned by you, without group or other access or redirects. Start a fresh session.')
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
