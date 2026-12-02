# AEM documentation

These guides describe installing, operating, and contributing to Agent Environment Manager.
Start with the [project README](../README.md) for installation and a minimal catalog, then choose the guide for your task.
Commands and configuration references define the public interfaces; workflow guides explain how to use them together.

## Install and operate

Use these guides for complete workflows and their preservation boundaries.

- [Personal instruction bundles](instruction-bundles.md) introduces the source model, installation walkthrough, variants, and reading-location reference.
- [Staged application settings](settings-management.md) explains how to receive, edit, apply, and share selected TOML or JSON fields.
- [Automation and AEM updates](automation.md) covers device modes, tool updates, and independent content policies.
- [Named agent instances](agent-instances.md) explains separate installation roots, setting stages, runtime selection, and removal.
- [Personal command hooks](personal-hooks.md) covers preparing, registering, and maintaining user-authored agent scripts.
- [Maintenance and recovery](maintenance.md) covers conflicts, detach, backups, recovery, source name and repository changes, and removal.

## Look up a contract

Use these references when you need exact syntax, fields, or compatibility boundaries.

- [Command reference](commands.md) introduces command groups and their selection, output, and failure contracts.
- [TOML configuration reference](configuration.md) introduces catalog declarations, machine bindings, and policy fields.
- [Compatibility policy](compatibility.md) defines public interfaces, release classification, and supported format generations.
- [Removed interfaces and existing installations](removed-interfaces.md) identifies obsolete interfaces and precautions before upgrading an existing installation.

## Develop and maintain AEM

Start with [Contributing](https://github.com/mirinae3145/agent-env-man/blob/master/CONTRIBUTING.md) for development setup and contribution decisions.
These local guides describe the contracts and checks relevant to a change.

- [Architecture and preservation contracts](architecture.md) introduces delivery, installation, ownership, and integration responsibilities.
- [Agent profile contracts](agent-profiles.md) defines the internal product extension boundary and supported profile behavior.
- [Testing and distribution verification](testing.md) explains how to select and run environment, packaging, and integration checks.
- [Documentation authoring](documentation-authoring.md) covers how Markdown changes follow mddt, content placement, CLI help, installed documentation, and official skill guidance.
