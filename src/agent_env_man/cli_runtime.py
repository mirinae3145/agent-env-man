"""Shared execution boundary for Click commands and installed callbacks."""

from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
import json
import math
from pathlib import Path
import subprocess
import sys

import click

from . import self_update
from .agents import PROFILES, profile
from .manager import Manager
from .model import Config, Error, MachineFile, identifier
from .output import human_report
from .reports import describe_report
from .progress import Progress, step, finish
from .storage import State, lock


OPERATION_ERRORS = (Error, OSError, ValueError, subprocess.SubprocessError)
# Saved state an unlocked instruction lookup depends on. Startup, catalog, and
# source automation records change independently and must not fail the lookup.
LOOKUP_STATE_KEYS = ('version', 'items', 'pending')


def lookup_snapshot(config_path, state_path):
    """Capture the saved data an unlocked instruction lookup reads."""
    machine = config_path.read_bytes() if config_path.exists() else None
    if not state_path.exists():
        return machine, None
    data = state_path.read_bytes()
    try:
        saved = json.loads(data)
    except ValueError:
        return machine, data  # Unparseable state is compared exactly.
    if not isinstance(saved, dict):
        return machine, data
    return machine, {key: saved.get(key) for key in LOOKUP_STATE_KEYS}


class FiniteNumber(click.ParamType):
    """Reject non-finite durations before configuration or filesystem access."""

    name = "seconds"

    def __init__(self, *, allow_zero=False):
        self.allow_zero = allow_zero

    def convert(self, value, param, ctx):
        try:
            number = float(value)
        except (TypeError, ValueError):
            self.fail("must be a number", param, ctx)
        if not math.isfinite(number) or number < 0 or (number == 0 and not self.allow_zero):
            self.fail("must be finite and " + ("nonnegative" if self.allow_zero else "positive"), param, ctx)
        return number


SECONDS = FiniteNumber()
INTERVAL = FiniteNumber(allow_zero=True)


class AgentName(click.ParamType):
    """Resolve the live profile registry, including injected test profiles."""

    name = "agent"

    def convert(self, value, param, ctx):
        try:
            profile(value)
        except Error:
            self.fail(f"choose from {', '.join(PROFILES)}, or a named instance such as claude-lab", param, ctx)
        return value

    def get_metavar(self, param, ctx):
        return "[" + "|".join(PROFILES) + "|PRODUCT-NAME]"

    def shell_complete(self, ctx, param, incomplete):
        from click.shell_completion import CompletionItem
        return [CompletionItem(name) for name in PROFILES if name.startswith(incomplete)]


AGENT = AgentName()


def identifier_value(ctx, param, value):
    """Validate repeated integration identifiers as command usage errors."""
    try:
        return tuple(identifier(name) for name in value)
    except Error as exc:
        raise click.BadParameter(str(exc), ctx=ctx, param=param) from exc


@dataclass
class Session:
    manager: Manager
    configuration_error: Exception | None = None

    @property
    def config(self):
        return self.manager.config

    @property
    def state(self):
        return self.manager.state


@dataclass
class Runtime:
    config_path: Path
    json_output: bool = False
    verbose: bool = False
    progress: bool | None = None

    def emit(self, report, *, machine=False, failed=False):
        if machine and isinstance(report, str):
            click.echo(report)
            return
        if machine or self.json_output:
            click.echo(json.dumps(report, indent=2, ensure_ascii=True))
            return
        context = click.get_current_context(silent=True)
        commands = []
        planned = False
        while context is not None and context.parent is not None:
            commands.append(context.info_name)
            planned |= bool(context.params.get("dry_run"))
            context = context.parent
        click.echo(human_report(report, command=" ".join(reversed(commands)),
                                verbose=self.verbose, planned=planned, failed=failed))

    def progress_scope(self, *, callback=None):
        context = click.get_current_context(silent=True)
        commands = []
        preview = False
        while context is not None and context.parent is not None:
            commands.append(context.info_name)
            preview |= bool(context.params.get("dry_run"))
            context = context.parent
        command = " ".join(reversed(commands)) or "operation"
        if preview:
            command += " preview"
        internal = callback is not None or any(name.startswith("_") for name in commands)
        enabled = False
        if not internal:
            if self.progress is not None:
                enabled = self.progress
            elif not self.json_output:
                try:
                    enabled = sys.stderr.isatty()
                except (OSError, ValueError):
                    pass
        return Progress(command, sys.stderr, enabled=enabled, immediate=self.progress is True)

    def instruction(self, check):
        # Buffer the response until snapshot validation and evidence commit
        # have both succeeded. Never emit a location followed by a failure.
        responses = []
        try:
            with check.session(self.config_path, sys.stdin):
                self.run(check.lookup, maintenance=True, callback="agent-hook",
                         agent=check.agent, output=responses.append)
        except (*OPERATION_ERRORS, KeyError, TypeError, RuntimeError, AttributeError) as exc:
            response, stderr, code = check.failure(exc)
            if stderr:
                click.echo(response, err=True)
            else:
                self.emit(response, machine=True)
            if code:
                raise click.exceptions.Exit(code) from exc
            return 0
        self.emit(responses[0], machine=True)
        return 0

    def run(self, operation, **options):
        with self.progress_scope(callback=options.get("callback")):
            return self._run(operation, **options)

    def _run(self, operation, *, maintenance=False, missing_ok=False, preview=False,
            status_fallback=False, read_only=False, callback=None, agent=None, output=None):
        """Run an operation returning (report, failed) under the required locks.

        Help and usage parsing finish before this boundary. Preview commands
        opt out of locks only where their existing read-only contract allows it.
        Maintenance reads saved ownership without installation declarations;
        offline status can fall back to it when current declarations are invalid.
        An optional output callable handles specialized successful reports, such
        as plain directory paths for shell integration; errors retain stderr.
        """
        try:
            step("Reading machine configuration")
            config = MachineFile(self.config_path, missing_ok=missing_ok)
            try:
                tool_lock = self_update.installation_lock(self_update.validate(config.doc.get("self_update", {})))
            except ValueError:
                tool_lock = None  # Opaque settings must not block offline maintenance.
            # Callbacks must not spend their hook budget waiting for content work.
            step("Acquiring operation locks")
            # Name the command without arguments, which may contain credentials.
            context = click.get_current_context(silent=True)
            holder = (context.command_path if context else "aem") + (f" ({agent})" if agent else "")
            with (lock(tool_lock, timeout=0, shared=True, name="installation", holder=holder)
                  if tool_lock and not preview else nullcontext()), ExitStack() as locks:
                snapshot = None
                if not preview:
                    try:
                        locks.enter_context(lock(config.state_dir, timeout=0, shared=read_only or callback == "agent-hook",
                                                 holder=holder))
                    except Error:
                        if callback != 'agent-hook' or not maintenance:
                            raise
                        # Network delivery can hold this lock for much longer
                        # than a SessionStart hook. Location metadata is read-only:
                        # accept only an unchanged, recovery-free saved snapshot.
                        snapshot = lookup_snapshot(self.config_path, config.state_dir / 'state.json')
                # Re-read after acquiring the lock or capturing the snapshot.
                step("Loading catalog and saved state")
                saved_error = None
                if maintenance:
                    config = MachineFile(self.config_path, missing_ok=missing_ok)
                    state = State(config.state_dir, maintenance=True)
                else:
                    try:
                        config = Config(self.config_path, missing_ok=missing_ok)
                        state = State(config.state_dir)
                    except Error as exc:
                        if not status_fallback:
                            raise
                        config = MachineFile(self.config_path)
                        state = State(config.state_dir, maintenance=True)
                        saved_error = exc
                step("Running operation")
                report, failed = operation(Session(Manager(config, state), saved_error))
                if snapshot is not None:
                    state.ready()
                    if lookup_snapshot(self.config_path, config.state_dir / 'state.json') != snapshot:
                        raise Error('Saved instruction locations changed during lookup; retry after the active command')
            # Presentation uses the operation's in-memory snapshot. A slow
            # terminal or pipe must not retain configuration/installation locks.
            if output is None:
                if callback is None:
                    report = describe_report(report, config, state)
                finish(failed)
                self.emit(report, machine=callback is not None, failed=failed)
            else:
                finish(failed)
                output(report)
        except OPERATION_ERRORS as exc:
            finish(True)
            if callback == "agent-hook":
                raise
            click.echo(f"aem: {exc}", err=True)
            if callback == "startup":
                self.emit(profile(agent).startup_result() if agent else {}, machine=True)
                return 0
            raise click.exceptions.Exit(1) from exc
        if failed:
            raise click.exceptions.Exit(1)
        return 0


pass_runtime = click.make_pass_decorator(Runtime)


def timeout_option(function):
    return click.option("--git-timeout", "--timeout", "timeout", type=SECONDS, default=30.0, show_default=True,
                        help="Seconds per Git phase.")(function)


def agent_option(function):
    return click.option("--agent", type=AGENT, help="Select an agent destination, including a named instance such as claude-lab.")(function)


def item_option(function):
    return click.option("--item", multiple=True, metavar="NAME", help="Select an item; repeat for multiple items.")(function)


def preview_option(function):
    return click.option("--dry-run", is_flag=True, help="Preview without performing the operation.")(function)


def catalog_policy_options(function):
    from .updates import TRIGGERS
    for decorator in reversed((
        click.option("--catalog-trigger", multiple=True, type=click.Choice(("manual", *TRIGGERS)),
                     help="Replace catalog triggers; repeat for multiple events."),
        click.option("--catalog-interval", type=INTERVAL, help="Minimum seconds between automatic catalog attempts."),
        click.option("--catalog-git-timeout", "--catalog-timeout", "catalog_timeout", type=SECONDS, help="Seconds per Git phase for automatic catalog updates."),
    )):
        function = decorator(function)
    return function
