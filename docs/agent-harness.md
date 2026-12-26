# Agent harness plugins

Module: [`modules/home/agent-harness/`](../modules/home/agent-harness/) · flags: `dedsm.agent-harness.<plugin>.<harness>` (set in `users/david/shared.nix`).

Some tools plug into every coding agent the same way: direnv loads the project's environment, and Pinax, the second brain the agents keep, tracks ongoing work, and Playwright's MCP server drives a browser. Each agent ("harness") has its own config format for that. This module holds the list of plugins and the per-harness switches in one place, so adding a harness means writing one adapter rather than copying each plugin into its module.

## Flags

```nix
agent-harness = {
  direnv.antigravity = true;
  pinax.antigravity = true;
  playwright.claude-code = true;
  playwright.antigravity = true;
};
```

| Plugin | Supported harnesses | What it installs |
|---|---|---|
| `direnv` | `antigravity` | a `direnv export` prefix on every command the agent runs |
| `pinax` | `claude-code`, `antigravity` | Pinax, from its own flake's Home Manager module: the skill and a SessionStart hook with `pinax health --hook`'s text and `pinax where`'s workspace instructions, plus (once, whichever harness has it) the `pinax` CLI, its patched git-crypt, the re-installation of `~/pinax`'s commit hooks and the re-point of its git-crypt filter on every switch (no store seeding), and the store-driven health notification (a 15-minute timer; `pinax notify --claim` decides when a slot is due) — see [below](#pinax) and [`pinax.md`](./pinax.md) |
| `playwright` | `claude-code`, `antigravity` | a plugin registering Microsoft's Playwright MCP server (nixpkgs' `playwright-mcp`); only where `dedsm.playwright.enable` is on too — see [below](#playwright) |

- A harness name is the name of that harness's own module (`dedsm.claude-code.enable`, `dedsm.antigravity.enable`). A flag only takes effect where that module is enabled, so the shared `antigravity = true` is inert on morgoth, where Antigravity isn't installed.
- Every flag defaults to `true`. The block in `users/david/shared.nix` only spells them out.
- Each supported pair is a declared boolean option, generated from `supported.nix`, so unknown plugins, unsupported pairs (e.g. `direnv.claude-code`) and non-boolean values are evaluation errors rather than ignored: a misspelt `false` would otherwise leave a plugin on.
- Layers merge per option, so a host can flip one flag (`dedsm.agent-harness.direnv.antigravity = false;`) without restating the rest.

direnv isn't offered for Claude Code because it doesn't need it: its Bash tool inherits the environment of the shell it was started from, which direnv has already loaded for the project.

## pinax

The `pinax` plugin is [Pinax](https://github.com/dedsm/pinax), the second brain the agents keep, from its own flake (the `pinax` input, with its own pinned `nixpkgs`). It replaced the `brain` plugin; [`pinax.md`](./pinax.md) covers the switch, what stayed of brain and how to go back. Pinax's flake ships a Home Manager module, `programs.pinax`, registered for every user in `modules/common` next to hex's; this module only decides where it is on:

- `programs.pinax.enable` whenever the `pinax` flag is active for *some* harness, so the store machinery comes once per user, not per harness: the `pinax` CLI (git, the patched git-crypt and gnupg compiled in) and that git-crypt on `PATH`, the activation that runs `pinax hooks --install` and `pinax encrypt --repoint` on `~/pinax` on every switch (and otherwise prints the `pinax init` / `pinax clone` hint; it never seeds a store), and the health notifier (systemd timer `*:0/15`, `Persistent`; launchd at minutes 0, 15, 30 and 45; `pinax notify --claim` decides whether the store's slot is due).
- `programs.pinax.claudeCode.enable` and `programs.pinax.antigravity.enable` from `active.pinax.claude-code` and `active.pinax.antigravity`. The module's own defaults are `true` whatever is installed, so without this a host with Claude Code off would still get the skill.
- `programs.pinax.notify.sender` on macOS: CLINotify (the app the `cli-notify` module installs, which Claude Code's notifications use too), as brain's notifier did, instead of the module's `osascript` default, whose notifications come from Script Editor. Linux keeps the module's `notify-send --app-name=pinax pinax`.
- `programs.pinax.nvim` stays unset: the package compiles a Neovim in for an edit command it doesn't have yet, and handing it `programs.neovim.finalPackage` (as brain's `brain edit` had) would rebuild Pinax on every Neovim change for nothing.

What the module installs per harness: Claude Code gets `~/.claude/skills/pinax/` (`SKILL.md` and the store's `templates/`) and `~/.local/bin/claude-pinax-health.sh`; Antigravity a plugin at `~/.gemini/config/plugins/pinax/` (`plugin.json`, `skills/pinax/`, `hooks.json` with the SessionStart hook, timeout 15), so the skill and its hook switch on and off as a unit.

- **SessionStart, Claude Code**: Pinax's module doesn't write `settings.json`; it exposes the entry as the read-only `programs.pinax.claudeCode.sessionStart` (`[ ]` when off), which `lib.nix` passes on as `claudeCode.sessionStart` and the claude-code module puts in `managedSettings.hooks.SessionStart`. That key is shared with other tools' entries and therefore array-merged (see [`claude-code.md`](./claude-code.md)): the merge drops every entry whose command lives under `~/.local/bin/claude-*` before appending the current set. Pinax's script path is inside that prefix, so a rebuild replaces its entry, turning the flag off removes it, and the first switch to Pinax dropped brain's `claude-brain-health.sh` entry.
- **What the hooks run**: `pinax health --hook` and `pinax where --hook --dir <dir> --session <harness>:<id>`, by Pinax's own `session-start.sh`, which acts on the exit statuses alone (0 nothing to say, 1 tokens, 2 broken, said as `pinax health failed — run: pinax health`) and always exits 0. Claude Code's output is `systemMessage` for the person plus `additionalContext` for the agent; Antigravity's an `injectSteps` list. Antigravity's hook input is still undocumented, so its directory and session are read from the likely fields, as brain's were. `SKIP_PINAX_HOOK` in the environment silences both (brain's `SKIP_BRAIN_HOOK` no longer does anything).
- **Checked here**: `checks.<system>.pinax-wiring` (`pinax-checks.nix`) evaluates the real host with `extendModules`: Pinax on in both harnesses by default, its Claude Code entry at the `claude-*` path, a flag or the claude-code module turned off taking the Claude Code part and its entry away, both flags off turning it off, and the sender per platform. The package, the module and the hook scripts are tested by Pinax's own flake checks.

## playwright

The server is [`microsoft/playwright-mcp`](https://github.com/microsoft/playwright-mcp) as nixpkgs builds it (`pkgs.playwright-mcp`), with the matching `playwright-driver` browsers, so it moves with `nix flake update` and nothing is fetched with `npx`. A flag takes effect only where both the harness and `dedsm.playwright` are enabled; the latter gives the server its environment ([`playwright-mcp.md`](./playwright-mcp.md)).

- **Claude Code**: `~/.claude/skills/playwright/` with `.claude-plugin/plugin.json` and `.mcp.json`, which Claude Code loads as the plugin `playwright@skills-dir`. This keeps Nix out of `~/.claude.json`, which Claude Code rewrites. The server is `plugin:playwright:playwright` in `claude mcp list`, and its tools are `mcp__plugin_playwright_playwright__*`.
- **Antigravity**: a plugin at `~/.gemini/config/plugins/playwright/` with `plugin.json` and `mcp_config.json`.

A project whose own `.mcp.json` also registers Playwright ends up with two such servers; drop the project's entry.

## Claude Code

Besides the `playwright` plugin, only `pinax` is installed into Claude Code. The claude-code module keeps `PreToolUse` and `PostToolUse` as `[ ]` in `managedSettings`, so the merge clears the entries an earlier generation wrote into `settings.json` (the merge replaces arrays; see [`claude-code.md`](./claude-code.md) § Managed settings); drop them once every machine has switched.

## Antigravity

Antigravity loads every directory under `~/.gemini/config/plugins/`. Apart from the Pinax and Playwright plugins (above), the module installs a `direnv` plugin whose `run_command` PreToolUse hook (`antigravity-hook.nix`) wraps each command in `eval "$(direnv export bash)" && …`.

## Adding a harness

Taking Codex as the example:

1. Add the harness name to the plugin's list in `supported.nix`; that also declares its flag.
2. Write the plugin's files for it (a hook, a skill) in `default.nix` or `lib.nix`.
3. Write the hook, through the harness's own module if it owns the config file (as with Claude Code), or directly from `default.nix` if the plugin directory is entirely ours (as with Antigravity).
4. Add the flag to the block in `users/david/shared.nix` and to the table above.
