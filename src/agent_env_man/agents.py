"""Built-in agent capabilities injected at the machine boundary.

Profiles own product syntax; the manager owns delivery and installation safety.
The registry is intentionally internal, not a user-loadable plugin mechanism.
"""
from dataclasses import dataclass, replace
import os
import math
import subprocess
import tempfile
from pathlib import Path

from . import hooks
from .model import Error, identifier, overlaps, absolute


# Source-level choice for Codex startup briefings, independent of machine setup.
# systemMessage displays a UI warning; additionalContext informs the model.
# Neither mode asks the model to announce the update in its response.
STARTUP_BRIEFING_OUTPUT = "systemMessage"


@dataclass(frozen=True)
class Codex:
    prompt_executable = 'codex'
    prompt_client = 'codex-cli 0.177.4'
    stop_on_start_failure = True
    name: str = 'codex'
    entry_name: str = 'AGENTS.md'
    hook_name: str = 'hooks.json'
    shared_settings_format: str | None = None
    instruction_events: tuple = ('SessionStart', 'SubagentStart')
    command_events: tuple = ('SessionStart', 'SessionEnd', 'PreToolUse', 'PermissionRequest',
                             'PostToolUse', 'PreCompact', 'PostCompact', 'SubagentStart',
                             'SubagentStop', 'UserPromptSubmit', 'Stop', 'Interrupt')
    hook_timeout_limits: tuple = (('SessionEnd', 3), ('Interrupt', 3))
    unmatched_hook_events: tuple = ('UserPromptSubmit', 'Stop', 'Interrupt')

    def personal_command(self, marker, args):
        from .personal_hooks import direct_command
        return direct_command(marker, args)
    notice: str = hooks.TRUST_NOTICE
    failure_to_stderr: bool = False
    failure_exit_code: int = 0

    def defaults(self):
        if product_name(self.name) != self.name:
            root = Path.home() / ('.' + self.name)
            return {'root': str(root), 'skills': str(root / 'skills')}
        return {'root': str(Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser().resolve()),
                'skills': str(Path.home() / '.agents/skills')}

    def definition(self, config, name, *, startup=False, startup_timeout=10, event='SessionStart', generation=None):
        timeout = math.ceil(startup_timeout) if startup else 10
        if not 0 < timeout < 2**64:
            raise Error('Codex hook timeout must fit an unsigned 64-bit integer')
        identity = f'{self.name}:startup' if startup else f'{self.name}:{name}'
        args = ['startup', '--trigger', 'agent-start', '--agent', self.name] if startup else ['agent-hook', name, '--agent', self.name]
        if event != 'SessionStart':
            args += ['--hook-event', event]
        if generation:
            args += ['--on-unavailable', 'block_prompt', '--hook-generation', generation]
        marker = hooks.marker(config, identity, 'startup' if startup else 'instruction roots')
        group = {'hooks': [
            {'type': 'command', 'command': hooks.command(config, args), 'timeout': timeout,
             'statusMessage': marker, 'additionalContextLimit': 1000}]}
        if event == 'SessionStart':
            group['matcher'] = '^(startup|resume|clear|compact)$'
        if event == 'UserPromptSubmit':
            group['hooks'][0]['onFailure'] = 'block'
        return marker, group

    def render(self, path, marker, group, old, **options):
        return hooks.render(path, marker, group, old, **options)

    def current(self, path, marker, group, **options):
        return hooks.current(path, marker, group, **options)

    def remove(self, path, record):
        return hooks.remove(path, record)

    def context(self, text, *, event='SessionStart'):
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}

    def failure(self, message, *, event='SessionStart'):
        if event == 'SubagentStart':
            # This event reports failures but cannot block child creation.
            return {'systemMessage': message}
        return {'continue': False, 'stopReason': message, 'systemMessage': message}

    def block_prompt(self, message):
        return {'decision': 'block', 'reason': message}

    def startup_result(self, briefing="", *, skills_changed=False):
        if not briefing:
            return {}
        if STARTUP_BRIEFING_OUTPUT == "systemMessage":
            return {"systemMessage": briefing}
        if STARTUP_BRIEFING_OUTPUT == "additionalContext":
            return self.context(briefing)
        raise Error(f"Unsupported startup briefing output: {STARTUP_BRIEFING_OUTPUT}")


    def validate_skill_name(self, name):
        pass


@dataclass(frozen=True)
class Claude:
    # Truncated JSON can be accepted as ordinary stdout by Claude Code.
    prompt_executable = 'claude'
    prompt_client = None
    stop_on_start_failure = False
    name: str = 'claude'
    entry_name: str = 'CLAUDE.md'
    hook_name: str = 'settings.json'
    shared_settings_format: str | None = 'json'
    instruction_events: tuple = ('SessionStart', 'SubagentStart')
    command_events: tuple = ('SessionStart', 'SessionEnd', 'PreToolUse', 'PermissionRequest',
                             'PostToolUse', 'PostToolUseFailure', 'PreCompact', 'PostCompact',
                             'SubagentStart', 'SubagentStop', 'UserPromptSubmit', 'Stop')
    hook_timeout_limits: tuple = (('SessionEnd', 60),)
    unmatched_hook_events: tuple = ('UserPromptSubmit', 'Stop')

    def personal_command(self, marker, args):
        from .personal_hooks import direct_command
        return direct_command(marker, args)
    failure_to_stderr: bool = True
    failure_exit_code: int = 2
    notice: str = ("Claude Code hooks are registered in the user settings file; review them with /hooks. "
                   "AEM does not change Claude Code permissions.")

    def defaults(self):
        if product_name(self.name) != self.name:
            root = Path.home() / ('.' + self.name)
            return {'root': str(root), 'skills': str(root / 'skills')}
        root = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude').expanduser().resolve()
        return {'root': str(root), 'skills': str(root / 'skills')}

    def definition(self, config, name, *, startup=False, startup_timeout=10, event='SessionStart', generation=None):
        identity = f'{self.name}:startup' if startup else f'{self.name}:{name}'
        marker = hooks.marker(config, identity, 'startup' if startup else 'instruction roots')
        args = (['startup', '--trigger', 'agent-start', '--agent', self.name] if startup else
                ['agent-hook', name, '--agent', self.name])
        if event != 'SessionStart':
            args += ['--hook-event', event]
        if generation:
            args += ['--on-unavailable', 'block_prompt', '--hook-generation', generation]
        command = hooks.command(config, [*args, '--aem-hook-id', marker])
        group = {'hooks': [
            {'type': 'command', 'command': command, 'timeout': startup_timeout if startup else 10}]}
        if event == 'SessionStart':
            group['matcher'] = '^(startup|resume|clear|compact|fork)$'
        if event == 'UserPromptSubmit':
            group['hooks'][0]['onFailure'] = 'block'
        return marker, group

    def render(self, path, marker, group, old, **options):
        return hooks.render(path, marker, group, old, marker_field='command', **options)

    def current(self, path, marker, group, **options):
        return hooks.current(path, marker, group, marker_field='command', **options)


    def remove(self, path, record):
        return hooks.remove(path, record, marker_field='command')

    def context(self, text, *, event='SessionStart'):
        # Plain stdout is context at SessionStart, but not at SubagentStart.
        if event != 'SessionStart':
            return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}
        return text

    def failure(self, message, *, event='SessionStart'):
        # Neither start event can block creation. The CLI writes this to stderr
        # and exits with 2 so the user sees the failure before continuing.
        return message

    def block_prompt(self, message):
        return {'decision': 'block', 'reason': message,
                'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'suppressOriginalPrompt': True}}

    def startup_result(self, briefing="", *, skills_changed=False):
        if skills_changed:
            return {'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                          'additionalContext': briefing, 'reloadSkills': True}}
        return briefing

    def validate_skill_name(self, name):
        if name.lower() in ('synced', 'anthropic-skills'):
            raise Error(f'Skill {name}: name is reserved by Claude Code')


PROFILES = {'codex': Codex(), 'claude': Claude()}


def product_name(name):
    if name in PROFILES:
        return name
    if isinstance(name, str):
        for product in ('codex', 'claude'):
            if name.startswith(product + '-'):
                identifier(name[len(product) + 1:])
                return product
    raise Error(f'Unsupported agent: {name}')


def profile(name):
    product = product_name(name)
    adapter = PROFILES[product]
    return adapter if product == name else replace(adapter, name=name)


def require_prompt_support(agent):
    """Check only during installation. Inspection must work without a client."""
    adapter = profile(agent)
    if not adapter.prompt_client or product_name(agent) != adapter.prompt_executable:
        raise Error(f'{agent}: block_prompt has no verified client for this profile')
    try:
        # Even --version can initialize files under the client home.
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([adapter.prompt_executable, '--version'], cwd=home, timeout=5,
                                    env={'PATH': os.environ.get('PATH', os.defpath),
                                         'HOME': home}, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, check=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Error(f'{agent}: cannot verify block_prompt support, requires {adapter.prompt_client}') from exc
    if result.stdout.strip() != adapter.prompt_client:
        raise Error(f'{agent}: block_prompt requires {adapter.prompt_client} on PATH')
    return adapter.prompt_client


def instruction_definition(agent, config, name, generation=None):
    """Keep the released SessionStart group alongside additional owned events."""
    adapter = profile(agent)
    options = {'generation': generation} if generation else {}
    events = adapter.instruction_events + (('UserPromptSubmit',) if generation else ())
    marker, group = adapter.definition(config, name, **options)
    additional = {event: adapter.definition(config, name, event=event, **options)[1]
                  for event in events if event != 'SessionStart'}
    return marker, group, additional


def bindings(document):
    values = document.get('agents', {})
    if not isinstance(values, dict):
        raise Error('Machine agents must be a table')
    result = {}
    for name, value in values.items():
        adapter = profile(name)
        if not isinstance(value, dict) or set(value) - {'root', 'skills'}:
            raise Error(f'Invalid agent binding: {name}')
        result[name] = {**adapter.defaults(), **value}
        for path in result[name].values():
            if not isinstance(path, str) or not Path(path).expanduser().is_absolute():
                raise Error(f'Agent {name} paths must be absolute')
    # A named instance must never adopt another profile's root implicitly.
    for name, paths in result.items():
        if product_name(name) == name:
            continue
        root = absolute(paths['root'])
        for other, binding in result.items():
            if other != name and overlaps(root, absolute(binding['root'])):
                raise Error(f'Agent {name} root overlaps agent {other}; use independent profile roots')
    return result


def suffix(name):
    # Keep the default profile's item names concise.
    return '' if name == 'codex' else '@' + name
