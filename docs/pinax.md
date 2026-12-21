# Pinax

[Pinax](https://github.com/dedsm/pinax) is the second brain the coding agents keep: a git-crypt-encrypted, git-backed
markdown store at `~/pinax`, its `pinax` CLI (schema, gate, writers, hooks) and an agent skill. It replaced brain, the
Python skill this repo used to ship (`modules/home/agent-harness/skills/brain/`, now kept only as the reference
Pinax was built against; see [`brain-skill.md`](./brain-skill.md)). What the skill and store do is Pinax's own
documentation (`skills/pinax/SKILL.md` and the store's `AGENTS.md`); this page covers how nixos-config installs it,
what the switch from brain changed here, and how to move a store across.

## Where it comes from

- **The `pinax` flake input** (`github:dedsm/pinax`, locked in `flake.lock`), with `nixpkgs` following this flake's
  `nixpkgs` (the stable channel the system runs) and `home-manager` following ours (Pinax uses it only for its own
  checks). The package is therefore built with the Rust toolchain, git, git-crypt, dstask and gnupg of the same
  channel as the `git-crypt` on `PATH` (the `dstask` on `PATH` is the package's own, which the module installs), and has no binary cache: the first rebuild after a bump compiles it (crane builds the
  crates' dependencies in one derivation and Pinax in another, so a bump that leaves Pinax's `Cargo.lock` alone recompiles only Pinax).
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
| `pinax` and its patched git-crypt on `PATH` | Pinax's module, once a harness has the flag |
| `pinax hooks --install` and `pinax encrypt --repoint` on `~/pinax` at every switch, or the `pinax init` / `pinax clone` hint when there is no store | Pinax's module (`home.activation.pinax`) |
| The health notification every 15 minutes (the store's schedule decides) | Pinax's module: systemd `pinax-health.timer` on manwe, launchd `pinax-health` on morgoth, sent through CLINotify on macOS (set here) |
| `~/.claude/skills/pinax/`, `~/.local/bin/claude-pinax-health.sh` | Pinax's module, when the Claude Code flag holds (set here) |
| The SessionStart entry in `~/.claude/settings.json` | the claude-code module's merge, from Pinax's read-only `programs.pinax.claudeCode.sessionStart` |
| `~/.gemini/config/plugins/pinax/` (skill and SessionStart hook) | Pinax's module, when the Antigravity flag holds (set here) |
| `dstask` on `PATH` | Pinax's module: the dstask the package is built with, the same store path |
| `dstask-note` on `PATH` | `users/david/shared.nix`, as before (built from the same `pkgs.dstask`) |

`checks.<system>.pinax-wiring` (`modules/home/agent-harness/pinax-checks.nix`) evaluates each host with the flags
flipped and fails evaluation if the wiring is wrong; Pinax's own flake checks its package, module and hook scripts.

## What the switch changed, file by file

| File | Brain's part | After the switch |
|---|---|---|
| `flake.nix` | `checks.<system>.brain`, `brain-fast` (brain's suite), `brain-herdr` (the brain space's packaging) | The `pinax` input. The three checks went: Pinax's flake tests Pinax, and brain's docs tests pin `docs/herdr.md` to the brain space this switch removed. `checks.<system>.pinax-wiring` is new. `packages.<system>.brain` exposes brain's CLI, installed nowhere, for reading a brain store beside Pinax |
| `modules/common/default.nix` | — | registers `pinax.homeManagerModules.default` |
| `modules/home/agent-harness/supported.nix` | the `brain` plugin | the `pinax` plugin, same harnesses |
| `modules/home/agent-harness/default.nix` | built and installed brain: CLI, git-crypt, `bootstrapBrain` activation, `brain-health` timer/agent, the skill per harness, `brainActive`/`brainHerdrMods` for herdr | sets `programs.pinax.*` from the flags; everything it installed moved to Pinax's module; the two read-only values went with the brain space |
| `modules/home/agent-harness/lib.nix` | built the SessionStart entry for `claude-brain-health.sh` | passes on Pinax's entry |
| `modules/home/agent-harness/brain.nix` | the build of everything above | stays, as the reference's packaging; only its `cli` is used (`packages.<system>.brain`) |
| `modules/home/agent-harness/skills/brain/` | brain's source | stays, untouched, as Pinax's reference |
| `modules/home/claude-code/default.nix` | spliced in brain's entry | unchanged code; splices in Pinax's (comment updated) |
| `modules/home/herdr/` | installed the brain space (mods, three keys), carried `BRAIN_DIR` in the resume report, packaging checks | retires the space's keys and mods on every switch; carries `PINAX_DIR` instead; `packaging-checks.nix` removed. See [`herdr.md`](./herdr.md), "The brain space, removed" |
| `pkgs/dstask-note/` | the brain skill sent agents to it for notes | stays: Pinax's skill forbids a headless `dstask note` but names no way to write one, and this is the one that works |
| `users/david/shared.nix` | `agent-harness.brain.antigravity` | `agent-harness.pinax.antigravity`; `dstask` now comes from Pinax's module, `dstask-note` stays |

What the first switch to Pinax does on a machine: Home Manager removes brain's links (`~/.claude/skills/brain`,
`~/.local/bin/claude-brain-health.sh`, `~/.gemini/config/plugins/brain`) and its `brain-health` timer or agent; the
Claude Code merge drops brain's SessionStart entry by its `~/.local/bin/claude-*` path; herdr's activation drops the
brain space's keys and mods; Pinax's activation prints "no store at ~/pinax" until a store is there.

What it leaves alone: `~/brain` (its commit hooks and git-crypt filter still name brain's CLI and git-crypt by store
path, which exist while an older generation does, so for at most the 30 days `nix.gc` keeps them), brain's machine
configuration (`~/.config/brain/local.toml`, its notify state) and `.git/brain/` caches. Adoption (below) says what to
move; nothing reads them otherwise.

## Trying Pinax on a copy

On a copy, so nothing reaches `~/brain`, its remote or this machine's configuration. Once the machine runs the switch
and `~/brain` is unlocked and committed, run from the nixos-config checkout:

```bash
scripts/pinax-trial.sh          # --keep leaves the copies in ~/tmp/pinax-trial-run for a look
```

It exits 0 when the trial passed, 1 on a failed step or a difference left, 2 when a prerequisite is missing. In order:

1. Copies `~/brain` into `~/tmp/pinax-trial-run/store` with `pinax clone` and a key file exported from `~/brain` (no
   GPG prompt; the file is deleted on exit), and removes the copy's remote, so nothing it commits is pushed.
2. Builds brain's activity cache on the copy (`brain activity --warm`, into the copy's `.git/brain`), then saves brain's
   `day`, `check`, `q`, `health`, `review` and `activity`, and `day`, `q` and `health` as `--json`, of the copy. A fresh
   clone has no cache, and brain gives its activity clock 2 s per read before reporting it degraded and dropping what
   it feeds (`day`'s "deep on" line, `health`'s quiet count), which would show up as differences that are brain's
   alone; the real `~/brain` keeps the cache warm from its post-commit hook. brain's CLI comes from this repo (built
   once from `.#brain`, not `nix run` per call, so its timings hold no Nix start-up), since the switch took it off
   `PATH`.
3. Adopts the copy with `pinax sync --dry-run`, then `pinax sync`: one adoption commit, the copy clean after it. The
   machine moves `pinax sync` prints (brain's `local.toml` table, its notify state) are never run: they belong to the
   real adoption.
4. Saves Pinax's same views of the adopted copy and compares them with brain's, with what the switch changes on
   purpose taken out: the name, the version, brain's "commit gate not installed" (brain runs after the clone installed
   Pinax's hooks), the adoption's own log entry (and the oldest entry it pushes out of `review`), JSON's generation
   time, and `day --json`'s action lists, empty in Pinax since they fed brain's herdr space. Every other line must
   match. Then it prints each view's wall time in brain and in Pinax, one run each: information, not a check.
5. Captures a note through Pinax and commits it through Pinax's gate, and checks it is stored encrypted.
6. Rehearses going back to brain on a second clone of the adopted copy: `brain hooks --install`, a revert of the
   adoption commit, `brain commit` of the revert, `brain check`, and `brain version` reading v22.

Without `--keep` it deletes the copies at the end: they hold the store decrypted.

## Adopting the real store

Once the trial reads right. The store moves from `~/brain` to `~/pinax` (Pinax's default store) as a fresh clone of
the remote, unlocked with the GPG key, and is adopted there. `~/brain` is then only an older clone of the same
history: once it holds nothing the remote lacks, remove it.

```bash
# on both machines: nothing uncommitted or unpushed in ~/brain
git -C ~/brain status -sb

# on one machine (manwe, say)
pinax clone "$(git -C ~/brain remote get-url origin)" ~/pinax
pinax encrypt --unlock                             # GPG key (YubiKey PIN)
pinax sync --dry-run
pinax sync                                         # the adoption commit, auto-pushed
#   then run the moves it prints for ~/.config/brain/local.toml and the notify state
pinax hooks --check && pinax check && pinax day
retire-brain                                       # below

# on the other machine (morgoth)
pinax clone "$(git -C ~/brain remote get-url origin)" ~/pinax
pinax encrypt --unlock
pinax hooks --check && pinax check
retire-brain
```

`retire-brain` stands for removing `~/brain` once it is shown to hold nothing of its own (the adoption rewrites no
history, so its last commit is already in `~/pinax`):

```bash
git -C ~/brain status --porcelain --ignored        # nothing printed: no untracked or ignored files
git -C ~/brain stash list                          # nothing printed
git -C ~/brain log --branches --not --remotes      # nothing printed: nothing unpushed
rm -rf ~/brain
```

`brain`'s `local.toml` keys a store's table by its path (`[stores."/home/david/brain"]`), and `pinax sync` names the
table of the store it adopts, so a table for `~/brain` may not be named for `~/pinax`: if
`~/.config/brain/local.toml` holds one, put it in `~/.config/pinax/local.toml` as
`[stores."/home/david/pinax"]` (`/Users/david/pinax` on morgoth), then remove `~/.config/brain/`.

## Going back to brain

- **Before the adoption commit is pushed** (any time during the trial): roll the system back, `sudo nixos-rebuild
  switch --rollback` on manwe or `sudo darwin-rebuild switch --rollback` on morgoth (or check out the commit before
  the switch and rebuild). brain's activation reinstalls its hooks in `~/brain` and re-points its filter, and its
  skill, timer and herdr space come back. `~/pinax`, if made, is unused; remove it.
- **After the adoption is pushed**: the remote now holds a v23 store, which brain does not read. Undo the adoption
  with brain, in a fresh clone: roll the system back as above, `brain clone <the remote> ~/brain` (it installs
  brain's hooks and unlocks with the GPG key), `git -C ~/brain revert --no-commit <the adoption commit>`,
  `brain commit $(git -C ~/brain diff --cached --name-only)`, `brain check`; the post-commit hook pushes it. Move
  `local.toml` back the way `pinax sync` moved it (the notify state `pinax sync` deleted; brain starts a new one), and
  remove `~/pinax` on both machines. `scripts/pinax-trial.sh` rehearses the revert and brain's commit of it on a copy
  (step 6 above).

## What stayed of brain

The source (`modules/home/agent-harness/skills/brain/`) and its packaging (`brain.nix`) stay as the reference Pinax
was written against: each Pinax story cites the `brain.py` lines whose behaviour it matches. Nothing installs them.
brain's own docs, [`brain-skill.md`](./brain-skill.md) and [`brain-space.md`](./brain-space.md), stay with them and
describe brain as it last shipped. Its suite is no flake check any more; it passes at the last commit before the
switch.
