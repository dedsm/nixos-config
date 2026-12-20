# Agent harness plugins

Module: [`modules/home/agent-harness/`](../modules/home/agent-harness/) · flags: `dedsm.agent-harness.<plugin>.<harness>` (set in `users/david/shared.nix`).

Some tools plug into every coding agent the same way: rtk rewrites the commands an agent runs, direnv loads the project's environment, and the personal `brain` skill tracks ongoing work. Each agent ("harness") has its own config format for that. This module holds the list of plugins and the per-harness switches in one place, so adding a harness means writing one adapter rather than copying each plugin into its module.

## Flags

```nix
agent-harness = {
  rtk = {
    claude-code = true;
    antigravity = true;
  };
  direnv.antigravity = true;
  rtk-posthook.claude-code = true;
  brain.antigravity = true;
};
```

| Plugin | Supported harnesses | What it installs |
|---|---|---|
| `rtk` | `claude-code`, `antigravity` | the rewrite hook, rtk's awareness text, and `rtk` on `PATH` |
| `direnv` | `antigravity` | a `direnv export` prefix on every command the agent runs |
| `rtk-posthook` | `claude-code` | rtk's `rtk:posthook` pipeline: a PostToolUse hook that compresses tool output after the tool ran — see [below](#rtk-posthook) |
| `brain` | `claude-code`, `antigravity` | the personal `brain` skill and a SessionStart hook with `brain health --hook`'s text (store issues with their remedies, one `Workload:` line) and `brain where`'s workspace instructions, plus (once, whichever harness has it) the `brain` CLI, git-crypt, the re-installation of the four `~/brain` commit hooks and the re-point of the store's git-crypt filter on every switch (no store seeding), and the store-driven health notification (a 15-minute timer; `brain notify --claim` decides when a slot is due) — see [below](#brain) |

- A harness name is the name of that harness's own module (`dedsm.claude-code.enable`, `dedsm.antigravity.enable`). A flag only takes effect where that module is enabled, so the shared `antigravity = true` is inert on morgoth, where Antigravity isn't installed.
- Every flag defaults to `true`. The block in `users/david/shared.nix` only spells them out.
- `rtk-posthook` builds on `rtk`, so it is inert in a harness where the `rtk` flag is off.
- Each supported pair is a declared boolean option, generated from `supported.nix`, so unknown plugins, unsupported pairs (e.g. `direnv.claude-code`) and non-boolean values are evaluation errors rather than ignored: a misspelt `false` would otherwise leave a plugin on.
- Layers merge per option, so a host can flip one flag (`dedsm.agent-harness.rtk.antigravity = false;`) without restating the rest.

direnv isn't offered for Claude Code because it doesn't need it: its Bash tool inherits the environment of the shell it was started from, which direnv has already loaded for the project.

## rtk's files track the pinned rtk

The awareness text rtk wants agents to read (`~/.claude/RTK.md`, Antigravity's `rules/AGENTS.md`) is **not written in this repo**. `lib.nix` builds `rtk-agent-files-<version>` by running the pinned rtk's own `rtk init -g` (and `--agent antigravity`) against a scratch `HOME` in the build sandbox, and home-manager links the results. The text therefore changes exactly when rtk is bumped. Before this, `RTK.md` was a file `rtk init` had written once by hand, and it still described 0.x commands (`rtk proxy`, renamed `rtk bypass` in 1.0) long after the upgrade. If upstream renames a flag or moves a file, the `install` step fails the build instead of shipping stale text.

Only prose comes from there. The hook entries are written in Nix, because reading rtk's generated JSON back into the evaluation would be import-from-derivation.

rtk is BUSL-1.1 since 1.0 (nixpkgs lists `asl20` + `bsl11`), so it only evaluates because it is named on `pkgs.unstable`'s unfree allowlist in `lib/pkgs.nix`. Upstream's Apache-only `rtk-oss` edition isn't in nixpkgs. rtk comes from unstable because it moves faster than stable, and nixpkgs carries no updater of our own for it: `nix flake update unstable` bumps it.

## rtk-posthook

rtk 1.0 added a compression engine (the BUSL-1.1 part of the binary; the Apache-only `rtk-oss` edition leaves it out) whose behaviour is described by pipeline files. With none, rtk runs `rtk:default`, which is only the PreToolUse rewrite. This plugin links `~/.config/rtk/pipeline.toml` (`~/Library/Application Support/rtk/` on macOS, which is where rtk looks there) containing just `extends = "rtk:posthook"`, and adds the matching `PostToolUse` hook. The pipeline then compresses output after the tool has run, including output of Claude Code's own tools rather than only rewritten shell commands:

- Bash output rtk had no filter for: ANSI codes and progress bars stripped, repeated lines collapsed (`[x40]`)
- `Read` of `package-lock.json`, `Cargo.lock`, `yarn.lock`, `pnpm-lock.yaml` (not `flake.lock`), replaced by a `name@version` list. The summary only covers what the `Read` returned: a ranged read, or one page of a large lockfile, is summarised on its own. A 40-line read of a pnpm v9 lockfile (whose `packages:` section starts after the importers) came back as `0 packages`, dropping the importer lines that had been asked for, and a full read of a 2,600-line one listed only the first page's 137 packages. To see a lockfile's actual text, use the recovery file or `rtk bypass cat`.
- Grep `content` results, grouped by file; Glob file lists pass untouched
- WebFetch / WebSearch pages

The rules are rtk's, not ours: `rtk pipeline show rtk:posthook` prints them for the pinned version. The two rules that would rewrite every `Read` (`strip-line-numbers`, `json-reads`) ship disabled, which matters because Claude Code's Edit tool needs the exact text it read. Only representation changes, except where the `cap` step fires on long Bash output (over 300 lines: the first 50 and last 200 are kept, the middle becomes `[N lines elided]`) and in the lockfile summaries, and then the hook appends a recovery hint (`[full output: …]`) — a tee file path under the legacy `[tee]` config, or `rtk recall <hash>` after `rtk config recall sqlite`.

It is all local: these rules use built-in transforms only. The pipeline features that call a model (tasks, judges, `rtk:delegate-reads`) need an API key and aren't enabled.

Two build-time guards: the pipeline file is checked with `rtk pipeline validate` while being built, so an rtk bump that drops or renames `rtk:posthook` fails the build instead of rtk silently falling back to its default; and the `PostToolUse` matcher (`Bash|Read|Grep|Glob|WebFetch|WebSearch`) is the tool list `rtk init` registers for this pipeline, so if a later rtk adds rules for another tool, `rtk pipeline validate`/`rtk gain` will report `hook needed: …` until the matcher in `lib.nix` is widened.

The plugin owns `~/.config/rtk/pipeline.toml` outright; a hand-written pipeline belongs in `~/.config/rtk/pipelines/*.toml` or in this module. Upstream applies pipeline hook rules to Claude Code only, hence no Antigravity flag.

## brain

The skill's source sits in the module (`skills/brain/`: `SKILL.md`, `brain.py`, `templates/`, `tests/`) and its build products in `brain.nix`: the CLI (built from `brain.py` and `templates/` alone, so a change to a test or a doc does not rebuild it, and `SKILL.md` is installed from a store path of its own, so neither changes the home generation; its build runs no test, only `brain --help` as a smoke check, and substitutes the `@self@`, `@brainTemplateDir@`, `@git@`, `@dstask@`, `@gitcrypt@` and `@nvim@` placeholders: an agent's hook has none of the user's profile on `PATH`, so git, dstask and git-crypt are baked in (git-crypt with one patch, `git-crypt-short-files.patch`, for plaintext files shorter than its header; see [`brain-skill.md`](./brain-skill.md), "Decrypting reads"; the same build is the one on `PATH` and in the tests), with `BRAIN_GIT`/`BRAIN_DSTASK`/`BRAIN_GITCRYPT` still overriding, and `@nvim@` is the editor `brain edit` falls back to when neither `VISUAL`/`EDITOR` nor a `nvim` on `PATH` is there: the Neovim of `modules/home/nvim` (`programs.neovim.finalPackage`, so its config, plugins and LSPs) when `dedsm.nvim` is on, a bare `pkgs.neovim` otherwise), the test suite exposed as the flake's `checks.<system>.brain` (every test) and `checks.<system>.brain-fast` (the fast tier), both run by the parallel runner `tests/prun.py`, one SessionStart hook per harness, and the notifier (`mkHealthNotify`: a wrapper with no logic around `brain notify --claim` and `brain health --notify`, tested against a fake `brain` and a recording sender by `notifyTests`). The `~/brain/.git/hooks` shims are no longer a build product: `brain hooks --install` writes four of them, `pre-commit` (the gate), `commit-msg` (generated messages only), `pre-push` (nothing unencrypted or free-text leaves) and `post-commit` (push, activity warm), each a three-line shim running `brain hook <name>` (the CLI build substitutes its own path for the `@self@` placeholder in `brain.py`, so a shim execs the build that installed it). What the skill and store do is in [`brain-skill.md`](./brain-skill.md). This section covers only how the module installs them.

- **One `SKILL.md`, unmodified, in every harness.** Both harnesses read the same skill format (a directory with `SKILL.md` and its `name`/`description` frontmatter), so the file isn't adapted per harness. It refers to its own files relative to itself (`templates/` beside this file), not by a harness's install path, and `templates/` is linked next to it in each harness. Claude Code gets `~/.claude/skills/brain/`. Antigravity gets a plugin at `~/.gemini/config/plugins/brain/` (`plugin.json`, `skills/brain/`, `hooks.json`) rather than a loose `~/.gemini/config/skills/brain/`, so the skill and its hook switch on and off as a unit.
- **The store machinery is per user, not per harness.** The CLI and git-crypt on `PATH`, the hook-refresh activation, and the systemd/launchd timer come in once whenever *any* harness has `brain` active, so Antigravity alone would still get a working store. The activation (`home.activation.bootstrapBrain`, name kept) runs `brain hooks --install` against an existing `~/brain` on every switch, with git on `PATH` (the activation has none), because the shims bake in the path of the current build, and then `brain encrypt --repoint`, because the store's git-crypt filter names git-crypt by store path too (it does nothing in a clone without a key). It does **not** seed a missing store: it prints "no store at ~/brain: run `brain init ~/brain`, or `brain clone <url> ~/brain`" and installs nothing, so the result never depends on whether a rebuild or a clone came first.
- **Two read-only values for the herdr module**: `dedsm.agent-harness.brainActive` (the brain plugin is active for some harness: the very condition that installs the CLI above) and `dedsm.agent-harness.brainHerdrMods` (`brain.herdrMod`: the brain space's herdr mods, one folder per mod, each assembled by `herdr-mod/tools/assemble.py` with this build's CLI and `nvim` named by store path in its `config.js`). `modules/home/herdr` reads them to decide its `dedsm.herdr.brain.enable` default (on with herdr and the brain plugin) and what it installs into the app folder; see [`brain-space.md`](./brain-space.md) ("Packaging") and [`herdr.md`](./herdr.md). `herdrModTests`, part of `checks.<system>.brain`, checks the built folders (no unreplaced token in any `config.js`, a `/nix/store/…/bin/brain`, no baked-in store, every shared file in every mod, no `brain-store-*` name); the toggle's default and its assertions are `checks.<system>.brain-herdr`.
- **SessionStart, Claude Code**: `lib.nix` exports `claudeCode.sessionStart`, which the claude-code module puts in `managedSettings.hooks.SessionStart`. That key is shared with other tools' entries and therefore array-merged (see [`claude-code.md`](./claude-code.md)). The merge drops every entry whose command lives under `~/.local/bin/claude-*` (the managed scripts' namespace) before appending the current set, which is why the script is linked at the stable `~/.local/bin/claude-brain-health.sh`; turning the flag off therefore also removes an entry merged earlier.
- **What both SessionStart hooks pass in** (since brain v17): the session's directory, for `brain where --hook`, and a session reference (`claude-code:<id>`, `antigravity:<id>`) for filing the session later. The CLI writes the instructions as plain text; the wrappers only translate harness input and output. Claude Code's hook input carries `cwd` and `session_id`. **Antigravity's is unverified**: its wrapper tries `cwd`, `workspaceRoot`, `workspace_root` and `workspacePath` for the directory and `sessionId`, `session_id`, `conversationId` and `conversation_id` for the session, then falls back to its own working directory and no reference. If Antigravity sessions are told about the wrong workspace, that list is the place to fix it. In Claude Code the workspace text goes into the context only; the user-visible `systemMessage` is health's text without the `PERSONAL.md` pointer line (that one is for the agent).
- **What the hooks run: `brain health --hook`.** The CLI decides everything the session is told, and Nix knows no token: when the run's store is not the default one, a `store: <path>` line comes first (brain v21; it names the store the session works in and is not an issue), then store issues one per line with their remedy, then at most one `Workload:` line (`Workload: 1 overdue · 1 owed past 3d · active 6/5 — run brain day`), then a pointer to `PERSONAL.md` when the owner has written to it. Nothing at all means a clean default store, and output no longer by itself means an issue (a clean non-default store prints just its `store:` line). A run that exits 2 (an internal error) or 1 with no text becomes the line `brain health failed — run: brain health`, and the hook still exits 0. Both hooks are functions of the `brain` binary in `brain.nix` so `hookTests` (run by `checks.<system>.brain`) can drive them with a fake one that crashes. The injected instruction is the same in both harnesses: offer a store issue's remedy once in the first reply and never nag twice; a `store:` line only names the store and is not an issue; the `Workload:` line is information, mentioned only if the user asks about their work. Sensitive items are only ever counts. The notifier fires every 15 minutes (systemd `OnCalendar = "*:0/15"`, `Persistent = true`; launchd `StartCalendarInterval` at minutes 0, 15, 30, 45); `brain notify --claim` decides whether the store's slot is due, and only then does it run `brain health --notify` (every token, workload first; under `notify.repeat = "change"` only when one is new). Both failures are said, never silent: a claim error sends `brain notify failed — run: brain notify --status`, a crashed health run `brain health failed — run: brain health`. Tokens, classes and the `brain.health/1` contract are in [`brain-skill.md`](./brain-skill.md) § Ambient surfacing.
- **SessionStart, Antigravity**: the plugin's own `hooks.json`. Antigravity's contract is JSON on stdout with the text as an `injectSteps` `systemMessage`, and `{}` when there is nothing to say.
- **Skipping the SessionStart hooks**: with `SKIP_BRAIN_HOOK` in the environment (any value, even empty) both hooks print nothing (`{}` for Antigravity) before running `brain`, so no health text, workspace line or session reference reaches the session. The notification timer is unaffected.
- **The manual**: `<store>/AGENTS.md` (`~/brain/AGENTS.md` for the default store), which Antigravity loads natively while it works in the store. `CLAUDE.md` beside it is only an `@AGENTS.md` (and `@PERSONAL.md`) import for Claude Code. Both come from `templates/` via `brain sync`; since v21 the topic rules include `app.md`, the brain space's.

## Claude Code

- **The hook**: `lib.nix` exports `claudeCode.preToolUse`, which the claude-code module splices into `managedSettings.hooks.PreToolUse`. The harness module does **not** write `~/.claude/settings.json` itself: the claude-code merge replaces arrays (see [`claude-code.md`](./claude-code.md) § Managed settings), so a second writer of `PreToolUse` would delete the other's entries on every switch. With the rtk flag off, the list is `[ ]`, which actively removes a previously merged entry. The command is the bare `rtk hook claude` that `rtk init` writes, so `rtk verify` and `rtk gain` still recognise it as rtk's own hook. That is also why the module puts rtk on `PATH`.
- **`PostToolUse`**: `claudeCode.postToolUse`, from the `rtk-posthook` flag, spliced in the same way and `[ ]` when off. `managedSettings` owns this key outright, so an entry anything else adds to `PostToolUse` is replaced on the next switch (nothing does today); if that changes, it needs the array-merge `SessionStart` already gets.
- **`RTK.md`**: linked from the generated files. Its text is the same with or without the posthook pipeline.
- **`CLAUDE.md`**: `~/.claude/CLAUDE.md` is your own global memory file and stays a regular, editable file. An activation step adds the `@RTK.md` import line when the rtk flag is on and removes exactly that line when it is off. It leaves a symlinked `CLAUDE.md` alone with a warning.

## Antigravity

Antigravity loads every directory under `~/.gemini/config/plugins/`. Apart from the `brain` plugin (above), the module installs one plugin whose `run_command` PreToolUse hook (`antigravity-hook.nix`) runs `rtk hook antigravity` first, then wraps the result in `eval "$(direnv export bash)" && …`. The two must be one hook, since the direnv wrap has to see rtk's rewrite. The plugin is named `rtk` (rtk's own name, as `rtk init --agent antigravity` would install it) whenever rtk is part of it, and `direnv` when only direnv is on. `rules/AGENTS.md` is the generated awareness text.

Antigravity checks permissions after hooks rewrite a command, so a command allowlist has to permit the rewritten form (`command(rtk *)`).

## Adding a harness

Taking Codex as the example (`rtk init -g --codex` writes `~/.codex/{AGENTS.md,RTK.md,hooks.json}`):

1. Add the harness name to the plugin's list in `supported.nix`; that also declares its flag.
2. Generate its files in `rtkAgentFiles`. `--codex` refuses `--auto-patch`, so feed it `</dev/null` instead. Its `AGENTS.md` imports `RTK.md` by absolute path (`@/build/.codex/RTK.md` in the sandbox), so that line has to be rewritten to the installed path.
3. Write the hook, through the harness's own module if it owns the config file (as with Claude Code), or directly from `default.nix` if the plugin directory is entirely ours (as with Antigravity).
4. Add the flag to the block in `users/david/shared.nix` and to the table above.
