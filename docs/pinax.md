# Pinax

[Pinax](https://github.com/dedsm/pinax) is the second brain the coding agents keep: a git-crypt-encrypted, git-backed
markdown store at `~/pinax`, its `pinax` CLI (schema, gate, writers, hooks) and an agent skill. It replaced brain, the
Python skill this repo used to ship (removed once both machines had adopted the store; see "Brain, removed"). What
the skill and store do is Pinax's own documentation (`skills/pinax/SKILL.md` and the store's `AGENTS.md`); this page
covers how nixos-config installs it, what the switch from brain changed here, and how to set up a new machine.

## Where it comes from

- **The `pinax` flake input** (`github:dedsm/pinax`, locked in `flake.lock`), with its own `nixpkgs` (the one
  Pinax's `flake.lock` pins, on the same stable channel as ours) and `home-manager` following ours (Pinax uses it only
  for its own checks). Not following our `nixpkgs` makes the package exactly the one Pinax's CI builds on every merge
  to its `main`, for Linux and macOS, and pushes to its binary cache, `dedsm-pinax.cachix.org`, which both hosts
  trust by its public key (`modules/nixos/core`, `modules/darwin`): a bump downloads Pinax instead of compiling it.
  Only Pinax's CI on `main` writes that cache. The package's git, git-crypt and gnupg come from Pinax's pinned
  `nixpkgs`, so they can sit a little behind the system's; `scripts/update-system` prints how far behind after its
  `nix flake update`, and suggests updating Pinax's lock once it is a week or more.
- **Updating**: `nix flake update pinax` (or `scripts/update-system`, which updates every input), then rebuild. It is
  a flake input, so `scripts/update-packages.sh` has nothing to do with it.
- **The module**: Pinax's flake exports `homeManagerModules.default`, which `modules/common` registers for every
  user (`home-manager.sharedModules`) as `programs.pinax`, off until set.

## How it is wired

The agent-harness module turns it on through its `pinax` plugin, one flag per harness
(`dedsm.agent-harness.pinax.claude-code`, `.antigravity`; both default on), exactly where brain's flags used to be.
[`agent-harness.md`](./agent-harness.md) § pinax has the details; in short:

| What | From |
|---|---|
| `pinax` and its git-crypt on `PATH` | Pinax's module, once a harness has the flag |
| `pinax hooks --install` and `pinax encrypt --repoint` at every switch, on the store that `store` in `~/.config/pinax/local.toml` names, or `~/pinax` when it names none; the `pinax init` / `pinax clone` hint when there is no store; last, a line when the store's manual is behind the installed Pinax (run `pinax sync`) | Pinax's module (`home.activation.pinax`, `pinaxManual`) |
| The Pinax app: `pinax web` in an Electron window, in the menu as Pinax (`pinax-app` on Linux, `Pinax.app` on macOS) | Pinax's module, with `programs.pinax.app.enable` (off by default; set in `users/david/shared.nix`, so on both hosts) |
| The health notification every 15 minutes (the store's schedule decides) | Pinax's module: systemd `pinax-health.timer` on manwe, launchd `pinax-health` on morgoth, sent through CLINotify on macOS (set here) |
| `~/.claude/skills/pinax/` (skill and SessionStart hook), and `~/.local/bin/claude-pinax-health.sh`, which does nothing any more | Pinax's module, when the Claude Code flag holds (set here) |
| `~/.gemini/config/plugins/pinax/` (skill and SessionStart hook) | Pinax's module, when the Antigravity flag holds (set here) |

`checks.<system>.pinax-wiring` (`modules/home/agent-harness/pinax-checks.nix`) evaluates each host with the flags
flipped and fails evaluation if the wiring is wrong; Pinax's own flake checks its package, module and hooks.

## What the switch changed, file by file

| File | Brain's part | After the switch |
|---|---|---|
| `flake.nix` | `checks.<system>.brain`, `brain-fast` (brain's suite), `brain-herdr` (the brain space's packaging) | The `pinax` input. The three checks went: Pinax's flake tests Pinax, and brain's docs tests pin `docs/herdr.md` to the brain space this switch removed. `checks.<system>.pinax-wiring` is new. `packages.<system>.brain`, brain's CLI kept for the trial, went with brain |
| `modules/common/default.nix` | — | registers `pinax.homeManagerModules.default` |
| `modules/home/agent-harness/supported.nix` | the `brain` plugin | the `pinax` plugin, same harnesses |
| `modules/home/agent-harness/default.nix` | built and installed brain: CLI, git-crypt, `bootstrapBrain` activation, `brain-health` timer/agent, the skill per harness, `brainActive`/`brainHerdrMods` for herdr | sets `programs.pinax.*` from the flags; everything it installed moved to Pinax's module; the two read-only values went with the brain space |
| `modules/home/agent-harness/lib.nix` | built the SessionStart entry for `claude-brain-health.sh` | passed on Pinax's entry until Pinax 0.2.0 put the hook in its own plugin folder; now only the flags |
| `modules/home/agent-harness/brain.nix` | the build of everything above | removed with brain, and its git-crypt patch (Pinax's flake carries its own) |
| `modules/home/agent-harness/skills/brain/` | brain's source | removed with brain |
| `modules/home/claude-code/default.nix` | spliced in brain's entry | spliced in Pinax's until the same release; no part in it now |
| `modules/home/herdr/` | installed the brain space (mods, three keys), carried `BRAIN_DIR` in the resume report, packaging checks | retires the space's keys and mods on every switch; carries `PINAX_DIR` instead; `packaging-checks.nix` removed. See [`herdr.md`](./herdr.md), "The brain space, removed" |
| `pkgs/dstask-note/` | the brain skill sent agents to it for notes | kept at the switch, removed once Pinax took the tasks over ("Tasks, out of dstask") |
| `users/david/shared.nix` | `agent-harness.brain.antigravity` | `agent-harness.pinax.antigravity`; `dstask` came from Pinax's module until Pinax took the tasks over, and `dstask-note` went then |

What the first switch to Pinax does on a machine: Home Manager removes brain's links (`~/.claude/skills/brain`,
`~/.local/bin/claude-brain-health.sh`, `~/.gemini/config/plugins/brain`) and its `brain-health` timer or agent; the
Claude Code merge drops brain's SessionStart entry by its `~/.local/bin/claude-*` path; herdr's activation drops the
brain space's keys and mods; Pinax's activation prints "no store at ~/pinax" until a store is there.

What it leaves alone: `~/brain` (its commit hooks and git-crypt filter still name brain's CLI and git-crypt by store
path, which exist while an older generation does, so for at most the 30 days `nix.gc` keeps them), brain's machine
configuration (`~/.config/brain/local.toml`, its notify state) and `.git/brain/` caches. Adoption (below) says what to
move; nothing reads them otherwise.

## A new machine

The store lives on its remote; a machine that runs this configuration gets it with a clone, unlocked with the GPG
key:

```bash
pinax clone <the store's remote> ~/pinax
pinax encrypt --unlock                             # GPG key (YubiKey PIN)
pinax hooks --check && pinax check
```

Until a store is there, Pinax's activation prints the `pinax init` / `pinax clone` hint at every switch.

## Tasks, out of dstask

Pinax keeps personal tasks itself (`pinax task`), encrypted in the store on a branch of their own, `pinax-tasks`,
pushed with it. Its module no longer installs `dstask`, so `pkgs/dstask-note` (a pty wrapper for `dstask note`) went
too. A machine that still has a `~/.dstask` brings its tasks in once, open and finished:

```bash
pinax task import ~/.dstask                        # only reads the folder; dstask need not be installed
```

Nothing reads `~/.dstask` afterwards. Pages that name a task as `dstask:<id>` need no edit: Pinax reads that form
as well as `task:<id>`. morgoth's tasks were imported on 2026-12-26 and its `~/.dstask` removed.

## Brain, removed

Both machines adopted the store on 2026-12-21: `pinax sync` moved it from brain's format v22 to Pinax's v23 in one
pushed commit, and `~/brain` was removed on each once it held nothing the remote lacked. Brain's source
(`modules/home/agent-harness/skills/brain/`), its packaging (`brain.nix`, with its git-crypt patch), its docs
(`brain-skill.md`, `brain-space.md`), the `brain` package and `scripts/pinax-trial.sh` were removed after that.
They are in this repo's history at 377275c (`git show 377275c:modules/home/agent-harness/skills/brain/brain.py`).
The remote now holds a v23 store, which brain cannot read: going back would mean reverting the adoption commit with
brain from that history.
