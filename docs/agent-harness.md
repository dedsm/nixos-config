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
| `pinax` | `claude-code`, `antigravity` | Pinax, from its own flake's Home Manager module: the skill and a SessionStart hook with `pinax health --hook`'s text and `pinax where --hook`'s workspace instructions, plus (once, whichever harness has it) the `pinax` CLI, its git-crypt, the re-installation of `~/pinax`'s commit hooks and the re-point of its git-crypt filter on every switch (no store seeding), and the store-driven health notification (a 15-minute timer; `pinax notify --show` shows a reminder when the store's schedule says one is due) — see [below](#pinax) and [`pinax.md`](./pinax.md) |
| `playwright` | `claude-code`, `antigravity` | a plugin registering Microsoft's Playwright MCP server (nixpkgs' `playwright-mcp`); only where `dedsm.playwright.enable` is on too — see [below](#playwright) |

- A harness name is the name of that harness's own module (`dedsm.claude-code.enable`, `dedsm.antigravity.enable`). A flag only takes effect where that module is enabled, so the shared `antigravity = true` is inert on morgoth, where Antigravity isn't installed.
- Every flag defaults to `true`. The block in `users/david/shared.nix` only spells them out.
- Each supported pair is a declared boolean option, generated from `supported.nix`, so unknown plugins, unsupported pairs (e.g. `direnv.claude-code`) and non-boolean values are evaluation errors rather than ignored: a misspelt `false` would otherwise leave a plugin on.
- Layers merge per option, so a host can flip one flag (`dedsm.agent-harness.direnv.antigravity = false;`) without restating the rest.

direnv isn't offered for Claude Code because it doesn't need it: its Bash tool inherits the environment of the shell it was started from, which direnv has already loaded for the project.

## pinax

The `pinax` plugin is [Pinax](https://github.com/dedsm/pinax), the second brain the agents keep, from its own flake (the `pinax` input, with its own pinned `nixpkgs`). It replaced the `brain` plugin; [`pinax.md`](./pinax.md) covers the switch, what stayed of brain and how to go back. Pinax's flake ships a Home Manager module, `programs.pinax`, registered for every user in `modules/common` next to hex's; this module only decides where it is on:

- `programs.pinax.enable` whenever the `pinax` flag is active for *some* harness, so the store machinery comes once per user, not per harness: the `pinax` CLI (git, git-crypt and gnupg compiled in) and that git-crypt on `PATH`, the activation that runs `pinax hooks --install` and `pinax encrypt --repoint` on the store (`~/pinax`, unless `~/.config/pinax/local.toml` names another) on every switch (and otherwise prints the `pinax init` / `pinax clone` hint; it never seeds a store), and the health notifier (systemd timer `*:0/15`, `Persistent`; launchd at minutes 0, 15, 30 and 45; `pinax notify --show` shows a reminder when the store's schedule says one is due).
- `programs.pinax.claudeCode.enable` and `programs.pinax.antigravity.enable` from `active.pinax.claude-code` and `active.pinax.antigravity`. The module's own defaults are `true` whatever is installed, so without this a host with Claude Code off would still get the skill.
- `programs.pinax.notify.sender` on macOS: CLINotify (the app the `cli-notify` module installs, which Claude Code's notifications use too), as brain's notifier did, instead of the notification Pinax shows itself when the option is empty (its default). Linux leaves it empty.
- `programs.pinax.app.enable` is not set here: the Pinax app is a choice of the user, not of a harness, so it is in `users/david/shared.nix`. It installs only while a `pinax` flag is active, since the module as a whole is off otherwise.

What the module installs per harness is one plugin folder, the same one `pinax setup` writes without Nix, so the skill and its hook switch on and off as a unit. Claude Code gets `~/.claude/skills/pinax/` (`SKILL.md`, the store's `templates/`, `.claude-plugin/plugin.json` and `hooks/hooks.json`), which it loads as a plugin of its own because of the manifest, as with `playwright` below; Antigravity gets `~/.gemini/config/plugins/pinax/` (`plugin.json`, `skills/pinax/`, `hooks.json` with the SessionStart hook, timeout 15).

- **SessionStart, Claude Code**: the hook is in that folder's `hooks/hooks.json` (matcher `startup|resume|clear`), and nothing goes in `settings.json`. Until Pinax 0.2.0 the claude-code module spliced in an entry from `programs.pinax.claudeCode.sessionStart`; that option is deprecated and nothing here reads it. The next switch drops the old entry, because the merge removes every SessionStart entry whose command is under `~/.local/bin/claude-*` (see [`claude-code.md`](./claude-code.md)). Pinax still links `~/.local/bin/claude-pinax-health.sh`, which now only exits 0, for settings that still name it.
- **What the hooks run**: `pinax session-start <harness>`, which gives the text of `pinax health --hook` and `pinax where --hook` for the session's directory and id, and says `pinax health failed — run: pinax health` when the check breaks. Claude Code's output is `systemMessage` for the person plus `additionalContext` for the agent; Antigravity's an `injectSteps` list. Antigravity's hook input is still undocumented, so its directory and session are read from the likely fields, as brain's were. `SKIP_PINAX_HOOK` in the environment silences both (brain's `SKIP_BRAIN_HOOK` no longer does anything).
- **Checked here**: `checks.<system>.pinax-wiring` (`pinax-checks.nix`) evaluates the real host with `extendModules`: Pinax on in both harnesses by default, its Claude Code hook in the plugin folder, the flag turned off taking the Claude Code part and its hook away, that part following the claude-code module, both flags off turning it off, and the sender per platform. The package, the module and the hooks are tested by Pinax's own flake checks.

## playwright

The server is [`microsoft/playwright-mcp`](https://github.com/microsoft/playwright-mcp) as nixpkgs builds it (`pkgs.playwright-mcp`), with the matching `playwright-driver` browsers, so it moves with `nix flake update` and nothing is fetched with `npx`. A flag takes effect only where both the harness and `dedsm.playwright` are enabled; the latter gives the server its environment ([`playwright-mcp.md`](./playwright-mcp.md)).

- **Claude Code**: `~/.claude/skills/playwright/` with `.claude-plugin/plugin.json` and `.mcp.json`, which Claude Code loads as the plugin `playwright@skills-dir`. This keeps Nix out of `~/.claude.json`, which Claude Code rewrites. The server is `plugin:playwright:playwright` in `claude mcp list`, and its tools are `mcp__plugin_playwright_playwright__*`.
- **Antigravity**: a plugin at `~/.gemini/config/plugins/playwright/` with `plugin.json` and `mcp_config.json`.

A project whose own `.mcp.json` also registers Playwright ends up with two such servers; drop the project's entry.

## Claude Code

Besides the `playwright` plugin, only `pinax` is installed into Claude Code, and neither writes to `settings.json`. The claude-code module keeps `PreToolUse` and `PostToolUse` as `[ ]` in `managedSettings`, so the merge clears the entries an earlier generation wrote into `settings.json` (the merge replaces arrays; see [`claude-code.md`](./claude-code.md) § Managed settings); drop them once every machine has switched.

## Antigravity

Antigravity loads every directory under `~/.gemini/config/plugins/`. Apart from the Pinax and Playwright plugins (above), the module installs a `direnv` plugin whose `run_command` PreToolUse hook (`antigravity-hook.nix`) wraps each command in `eval "$(direnv export bash)" && …`.

## Adding a harness

Taking Codex as the example:

1. Add the harness name to the plugin's list in `supported.nix`; that also declares its flag.
2. Write the plugin's files for it (a hook, a skill) in `default.nix` or `lib.nix`.
3. Write the hook, through the harness's own module if it owns the config file (as with Claude Code), or directly from `default.nix` if the plugin directory is entirely ours (as with Antigravity).
4. Add the flag to the block in `users/david/shared.nix` and to the table above.
