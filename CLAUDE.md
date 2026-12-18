# CLAUDE.md

## Documentation mandate

**This file, `README.md`, and everything under `docs/` must stay accurate.** Whenever a change touches something they describe — a module moves/renames, a toggle's default changes, a host is added/removed, a script's behavior changes, `lib/nixos-host.nix`'s `mkHost` signature changes, a host module moves, etc. — update the relevant doc **in the same change**, not as follow-up. If a subsystem is significant enough to need explaining and isn't covered by an existing doc, add one under `docs/` and link it from the "Further documentation" section below and from `README.md`. A stale doc is worse than no doc: don't leave one behind.

## Project Overview

This is a **Nix configuration flake** for David's personal systems, supporting both **NixOS (Linux)** and **nix-darwin (macOS)**. Built around Nix Flakes with Home Manager integration. The configuration is designed to be:

- **Declarative**: Every aspect of the system and user environment is specified in code
- **Reproducible**: Flake locks ensure consistent builds across different machines and times
- **Modular**: Organized into reusable, individually-toggleable system and user modules
- **Multi-platform**: Supports both NixOS and Darwin/macOS systems
- **Multi-host ready**: Hardware config and module enablement are per-host, so adding a host doesn't require touching another host's config

### Current Hosts
- **manwe** (NixOS): Framework laptop, `x86_64-linux`, Hyprland. On `linuxPackages_latest`; it was pinned to 7.3.4 until the 26.11 move because the AX210 failed to resume on 7.3.5 (suspected: the AMD IOMMU device-table backport, see the comment above `boot.kernelPackages` in `hosts/manwe/hardware-configuration.nix`)
- **morgoth** (Darwin): macOS, `aarch64-darwin`, Aerospace window manager

### Key Technologies
- **NixOS 26.11** / **nix-darwin 26.11** / **Home Manager 26.11**
- **Hyprland**: Wayland compositor (Linux) — the only Linux WM this repo supports (sway was dropped); from nixpkgs, with its portal
- **Aerospace**: Tiling window manager (macOS)
- **Ghostty**: Terminal emulator (macOS)
- **Framework laptop hardware**: Via a `nixos-hardware` module, wired per-host (see "Host Configuration Management" below)
- **Custom overlays**: For packages not in nixpkgs (`cli-notify`, `dstask-note`, `herdr-app-edge-nav`, and `granola` — the macOS Electron app repackaged for Linux, see [`docs/granola.md`](./docs/granola.md))

## Architecture Overview

```
flake.nix                # Inputs, each host's system config and Home Manager users, outputs
├── lib/                 # Host builders and the package set
│   ├── default.nix        # Exports nixosHost and darwinHost
│   ├── nixos-host.nix      # NixOS host builder (mkHost): shared modules + the host's own
│   ├── darwin-host.nix     # Darwin host builder (mkDarwinHost)
│   └── pkgs.nix            # mkPkgs: nixpkgs plus the pkgs.unstable/.unfree/.local overlay
├── hosts/                # One module per machine: hardware, dedsm toggles, users, Home Manager users
│   ├── manwe/
│   │   ├── default.nix
│   │   └── hardware-configuration.nix
│   └── morgoth/
│       └── default.nix
├── users/                # Home Manager modules for each user, layered with `imports`
│   ├── david/
│   │   ├── shared.nix       # every host: toggles, git, shell tools, common packages
│   │   ├── nixos.nix        # imports shared.nix; Linux toggles and packages
│   │   └── darwin.nix       # imports shared.nix; macOS toggles and packages
│   └── root.nix           # root on NixOS: shell and editor only
├── modules/              # Modular configuration components
│   ├── common/             # System modules used by both NixOS and nix-darwin
│   │   ├── default.nix       # nix registry, fonts.nix, the Home Manager settings every user gets
│   │   └── fonts.nix          # System fonts
│   ├── home/               # Home Manager modules, each declaring dedsm.<name>.enable — tmux,
│   │                         herdr, nvim, zsh, hyprland, dms, ghostty, theme, claude-code,
│   │                         playwright, antigravity, hex, share-picker, agent-harness (rtk/direnv/brain skill
│   │                         per coding agent; the skill's `herdr-mod/` is the brain space, installed by the
│   │                         herdr module), ... Registered for every user, off by default (herdr's
│   │                         `dedsm.herdr.brain` follows herdr and the brain plugin)
│   ├── nixos/               # NixOS system-level modules, each an opt-in dedsm.<name>.enable
│   │   ├── core/               # Always-on baseline (no toggle): networking, xserver/xkb,
│   │   │                         dbus, xdg portals, audio, home-manager wiring, base packages
│   │   ├── laptop/ performance/ gnome-services/ gnome-programs/
│   │   ├── hyprland/ greetd/ bluetooth/ printing/ scanning/ fingerprint-policy/
│   │   ├── virtualisation/ onepassword/ gnupg/ peripherals/ fwupd/ ddclient/
│   │   ├── local-llm/          # llama.cpp router on loopback; models pinned in models.json
│   │   └── dms/                # DankMaterialShell (Dux Shell since 2.0): package, PAM stack, geoclue entry
│   └── darwin/              # Darwin system-level modules
│       ├── default.nix       # macOS system defaults
│       └── aerospace/         # Aerospace window manager
├── pkgs/                  # Custom package overlays
│   ├── cli-notify/ dstask-note/ herdr-app-edge-nav/ granola/
│   └── default.nix          # The overlay exposed as pkgs.local.*
└── docs/                  # Deeper docs for specific subsystems — see "Further documentation"
```

### Key Design Patterns

1. **Users are Home Manager modules, layered with `imports`**:
   - `users/david/shared.nix`: settings for every host (toggles, `programs.git`, shell tools, common packages)
   - `users/david/nixos.nix` / `darwin.nix`: import `shared.nix` and add the platform's toggles and packages
   - Each host's `home-manager.users` entries (in `hosts/<name>/default.nix`) import a layer and add host-specific settings
   - The module system merges the layers: lists such as `home.packages` and `programs.git.includes` concatenate, nested attrsets merge, so an override names only what it changes

2. **Hosts are modules too**: `hosts/<name>/default.nix` is a NixOS (or nix-darwin) module holding everything specific to that machine — its hardware imports (so hardware is never shared across hosts by accident), `dedsm.*` toggles, `users.users`, `home-manager.users` and `system.stateVersion`. The builders add what every host gets:
   - `nixosHost.mkHost { name, system, modules }` — `modules/nixos`, the Home Manager NixOS module, the read-only `nixpkgs.pkgs` from `mkPkgs system`, `networking.hostName`, `modules/common`, and `modules` (normally `[ ./hosts/<name> ]`)
   - `darwinHost.mkDarwinHost { name, system, user, modules }` — the same for nix-darwin, plus `users.users.<user>.home` and the `user` special argument
   - Flake inputs reach every module as special arguments, which is how `hosts/manwe` imports `nixos-hardware`

3. **Conditional Module Loading**: Both NixOS system modules and Home Manager modules are opt-in through typed `dedsm.<name>.enable` options: in the host module for system modules, in a user's Home Manager module for Home Manager modules (e.g. `dedsm.hyprland.enable`, `dedsm.ghostty.enable`). A misspelt toggle is an evaluation error, not a silent no-op. Only `modules/nixos/core` is unconditional.

4. **Custom Namespace**: System and Home Manager modules use `dedsm.*` options to avoid conflicts with standard NixOS/Darwin/Home Manager options.

5. **Package Overlays**: `lib/pkgs.nix` (`mkPkgs`) builds the one package set every host and output uses. Custom packages are exposed via `pkgs.local.*`, unstable packages via `pkgs.unstable.*`, unfree packages from this nixpkgs via `pkgs.unfree.*`.

6. **Unfree licences are allowed by name, never wholesale**: `pkgs.unstable` and `pkgs.unfree` each carry an `allowUnfreePredicate` listing the exact unfree packages in use (with a comment naming the user), and the base set allows none. A new unfree package fails evaluation ("Refusing to evaluate package … because it has an unfree license") until it is added to the right list in `lib/pkgs.nix`; mark the place that uses it with `# unfree (lib/pkgs.nix)`.

## Setup Commands

### Darwin/macOS Setup (morgoth)
```bash
# Prerequisites:
# 1. Install upstream nix: https://nix.dev/install-nix.html
# 2. Install Homebrew: https://brew.sh (nix-darwin manages its packages, not brew itself)
#
# After the first switch, by hand: select the US AltGr International layout under
# System Settings > Keyboard > Input Sources (log out first if it isn't listed),
# and give Hyperkey Accessibility permission. The layout file, the Hyperkey cask
# and its Caps Lock setting come from modules/darwin/default.nix.

# Initial nix-darwin install
sudo nix --extra-experimental-features "nix-command flakes" run nix-darwin/nix-darwin-26.11#darwin-rebuild -- switch --flake .#morgoth

# Subsequent rebuilds
sudo darwin-rebuild switch --flake .#morgoth
```

### NixOS Setup (manwe)
```bash
# Clone the repository
git clone git@github.com:dedsm/nixos-config.git ~/nixos-config
cd ~/nixos-config

# Backup existing system config and create symlink
sudo mv /etc/nixos /etc/nixos.bak
sudo ln -s ~/nixos-config /etc/nixos

# Deploy the configuration
sudo nixos-rebuild switch --flake .#manwe
```

### Regular Operations
```bash
# NixOS rebuild
sudo nixos-rebuild switch --flake .#manwe

# Darwin rebuild
sudo darwin-rebuild switch --flake .#morgoth

# Update flake inputs
nix flake update

# Update everything and rebuild this machine: nix flake update, then
# scripts/update-packages.sh, then nixos-rebuild (build shown through `nom`, then a plain --sudo run for activation
# so its password prompt stays visible) or sudo darwin-rebuild through `nom` (run with `nix shell`, not installed).
# Modes: switch (default), boot (NixOS only), build; --no-update, --host, -n
scripts/update-system

# Check flake without building
nix flake check --no-build

# Test configuration before switching (NixOS only)
sudo nixos-rebuild test --flake .#manwe
```

### Development Workflow
```bash
# Format Nix files — `formatter` is declared in flake.nix, so this is the
# authoritative invocation, and it needs no path: the formatter is
# `pkgs.nixfmt-tree` (nixfmt behind treefmt), which walks the tree itself
nix fmt

# Verify formatting in CI. Note this is NOT read-only: treefmt rewrites the
# offending files and *then* exits non-zero, unlike `nixfmt --check`
nix fmt -- --ci

# Validate flake structure
nix flake show

# Build specific configuration without activating
nix build .#nixosConfigurations.manwe.config.system.build.toplevel --dry-run
nix build .#darwinConfigurations.morgoth.config.system.build.toplevel --dry-run

# Run the brain CLI's whole test suite (fast and slow tiers, in parallel; see
# docs/brain-skill.md). `brain-fast` is the fast tier alone. While editing the
# skill, run the touched files in place: `python3 tests/prun.py <files>` from
# modules/home/agent-harness/skills/brain/
nix build .#checks.aarch64-darwin.brain     # or .#checks.x86_64-linux.brain
nix build .#checks.aarch64-darwin.brain-fast
```

**Before/after comparisons for a refactor**: if a change is supposed to be behavior-preserving, don't just trust `nix flake check` (with `--no-build` it only evaluates, the `checks` outputs included; the brain tests run only when `checks.<system>.brain` is built). Build the real `system.build.toplevel` for the affected host before and after (e.g. via a throwaway `git worktree` for "before") and run `nix store diff-closures <before> <after>` — an empty diff means no package/version changes made it through.

## Code Style & Conventions

### Nix Style Guidelines
- **Format with `nix fmt`** (nixfmt, the RFC 166 standard style — `pkgs.nixfmt`, *not* `nixfmt-classic`). The flake's `formatter` is `pkgs.nixfmt-tree`, which is that same nixfmt binary driven by treefmt so that a bare `nix fmt` formats the whole tree; the Neovim `conform` config runs `nixfmt` directly, so the editor and the CLI cannot disagree. The repo was formatted with alejandra until the switch; don't reintroduce it
- Prefer explicit imports over `with` statements in module headers
- Use descriptive variable names, especially for `let` bindings
- Comment complex module logic and conditional expressions

### Module Organization
- **NixOS system modules**: Located in `modules/nixos/`, use `dedsm.*` options namespace
- **Darwin system modules**: Located in `modules/darwin/`, use `dedsm.*` options namespace
- **Home Manager modules**: Located in `modules/home/`
- **Each module**: Should have a clear enable option and sensible defaults — the one exception is `modules/nixos/core`, which is the unconditional baseline every NixOS host gets
- **Combining configurations**: `imports` for whole modules, `lib.mkMerge` for several config blocks inside one

### Configuration Patterns
```nix
# Module pattern: the same for NixOS, Darwin and Home Manager modules
{ config, lib, pkgs, ... }:
let
  cfg = config.dedsm.mymodule;
in
{
  options.dedsm.mymodule.enable = lib.mkEnableOption "my module";

  config = lib.mkIf cfg.enable {
    # configuration here
  };
}

# In a Home Manager module, `config` is the Home Manager config; the system
# config is `osConfig`. `pkgs` is the system's (useGlobalPkgs), overlays
# included. Attribute *names* under `config` must not depend on `pkgs` or
# `config` (no `lib.optionalAttrs pkgs.stdenv.isDarwin { ... }`): use `mkIf`
# on the value instead, or evaluation recurses.
```

### User Configuration Pattern
```nix
# users/david/shared.nix
{ pkgs, ... }:
{
  dedsm.tmux.enable = true;
  programs.git = { enable = true; /* settings */ };
  home.packages = with pkgs; [ /* common packages */ ];
}

# users/david/darwin.nix
{ pkgs, ... }:
{
  imports = [ ./shared.nix ];
  dedsm.ghostty.enable = true;
  home.stateVersion = "25.11";
  home.packages = with pkgs; [ /* darwin packages */ ];
}

# hosts/morgoth/default.nix
{
  dedsm.aerospace.enable = true;
  home-manager.users.david = {
    imports = [ ../../users/david/darwin.nix ];
    programs.git.includes = [ /* host-specific, merged with shared.nix's git */ ];
  };
}
```

## Testing Instructions

### Flake Validation
```bash
# Check flake syntax and structure; evaluates the `checks` outputs (the brain
# CLI's test suite) without running them
nix flake check --no-build

# Run the brain CLI's test suite. A rebuild runs none of it (the CLI's build
# only checks that the binary starts), so run it before committing a change
# to the skill: `brain` is every test, `brain-fast` the fast tier (no git,
# dstask, gnupg or git-crypt)
nix build .#checks.aarch64-darwin.brain     # or .#checks.x86_64-linux.brain
nix build .#checks.aarch64-darwin.brain-fast

# Show flake outputs
nix flake show

# Validate NixOS configuration
nix build .#nixosConfigurations.manwe.config.system.build.toplevel --dry-run

# Validate Darwin configuration
nix build .#darwinConfigurations.morgoth.config.system.build.toplevel --dry-run
```

### System Testing
```bash
# Test NixOS configuration without switching
sudo nixos-rebuild test --flake .#manwe

# Build NixOS configuration without activating
sudo nixos-rebuild build --flake .#manwe

# Check for warnings/errors (Linux)
journalctl -b | grep -i error
```

### Module Testing
- Each system module should have an enable option that defaults to sensible values (except `core`, see above)
- Test modules individually by temporarily enabling/disabling in host config
- Verify Home Manager modules activate properly by checking generated config files in `~/.config/`

## Host Configuration Management

### Adding a New NixOS Host
1. Run `nixos-generate-config` on the target machine, copy the resulting `hardware-configuration.nix` into `hosts/<hostname>/`.
2. Write `hosts/<hostname>/default.nix` (start from `hosts/manwe/`): import `./hardware-configuration.nix` and any matching `nixos-hardware` module, enable the `dedsm.*` modules the host needs (`laptop`, `hyprland`, `printing`, `bluetooth`, etc. are all opt-in), and set `users.users`, `home-manager.users` (each user imports a layer from `users/`) and `system.stateVersion`.
3. Add to `nixosConfigurations` using `nixosHost.mkHost { name = "<hostname>"; system = ...; modules = [ ./hosts/<hostname> ]; }`.
4. Deploy: `sudo nixos-rebuild switch --flake .#<hostname>`.

### Adding a New Darwin Host
1. Write `hosts/<hostname>/default.nix` (start from `hosts/morgoth/`)
2. Set the system options (`dedsm.aerospace.enable`, etc.) and `home-manager.users`
3. Add to `darwinConfigurations` using `darwinHost.mkDarwinHost { name; system; user; modules = [ ./hosts/<hostname> ]; }`
4. Deploy: `sudo darwin-rebuild switch --flake .#<hostname>`

### Adding a New User
1. Add the user to `users.users` in the host's module (`hosts/<hostname>/default.nix`)
2. Create the user's layers under `users/<name>/` (a `shared.nix` plus a platform layer that imports it, like `users/david/`), setting `home.stateVersion` and the `dedsm.<name>.enable` toggles they need
3. Add the user to the host's `home-manager.users`, importing the platform layer
4. Override or extend settings there; the module system merges them with the layers

### Module Development
- System modules go in `modules/nixos/` or `modules/darwin/`
- Home Manager modules go in `modules/home/` and must be added to the `imports` list in its `default.nix`
- Use the existing module patterns (enable options, conditional config)
- Test new modules on a single host before generalizing

## Custom Packages

### Package Development
Custom packages are defined in `pkgs/` with an overlay system:

```bash
# Package locations
pkgs/cli-notify/          # Native notification helper (used by the claude-code module on Darwin)
pkgs/dstask-note/         # pty-wrapped `dstask note` (bare command silently no-ops without a TTY)
pkgs/herdr-app-edge-nav/  # herdr-desktop mod + Neovim plugin: vim-aware ctrl+h/j/k/l, installed by the herdr module
pkgs/granola/             # Granola's macOS build on nixpkgs' Electron (x86_64-linux, manwe only); update.sh is its updateScript

# Testing custom packages — the `pkgs/` overlay is exposed as the flake's
# `packages` output, filtered per system (cli-notify is Darwin-only)
nix build .#herdr-app-edge-nav
nix build .#dstask-note
nix flake show
```

### Updating pinned packages

```bash
scripts/update-packages.sh --list        # what can be updated, and how
scripts/update-packages.sh               # update everything
scripts/update-packages.sh claude-code   # or just one
```

The runner collects two kinds of updater and needs no list of its own for the first:

- **`passthru.updateScript` on a `pkgs/` package** — the nixpkgs convention, discovered
  from the flake's `packages` output. In practice a `nix-update --flake <attr>` invocation
  (`--version=branch` for pins that follow a branch rather than tags). Adding one to a
  package is all that's needed for the runner to pick it up.
- **`scripts/updaters/update-<name>.sh`** — for things that aren't packages in `pkgs/`.
  The directory *is* the registry: any executable script matching that name is discovered
  and exposed as `<name>`. Currently `local-llm-models`, which moves each model in
  `modules/nixos/local-llm/models.json` to its Hugging Face repo's newest commit and hash, and
  `claude-code`, which is pinned by storing upstream's release manifest (`manifest.zst.json`) verbatim and feeding it back through
  nixpkgs' `manifest` package argument — a whole JSON file, not a hash in a `.nix` file, so
  `nix-update` can't touch it; nixpkgs' own `claude-code` uses a bespoke `update.sh` for the
  same reason.

`MANUAL_ONLY` records anything that deliberately has no updater, with the reason, so a pin
that isn't automated is documented rather than silently missing. It currently holds
`us-altgr-intl`, the keyboard layout fetched in `modules/darwin/default.nix`.

Two traps worth knowing: a package that *wraps* a nixpkgs package inherits **nixpkgs'**
`updateScript`, which would try to update a nixpkgs checkout — strip it with
`passthru = builtins.removeAttrs (oldAttrs.passthru or { }) [ "updateScript" ];`. And
nothing here runs automatically: review with `git diff`, then rebuild.

Packages taken from nixpkgs as they are (including `pkgs.unstable.*`) are updated by
`nix flake update`, not by this runner.

### Package Access
- Custom packages: `pkgs.local.granola`, `pkgs.local.herdr-app-edge-nav`, `pkgs.local.dstask-note`
- Unstable packages: `pkgs.unstable.spotify`, `pkgs.unstable.vscode`
- Unfree packages: `pkgs.unfree._1password-cli` (stable) or `pkgs.unstable.spotify` (unstable), each also named on that set's allowlist in `lib/pkgs.nix`

### Adding New Packages
1. Create package directory in `pkgs/`
2. Write `default.nix` with proper meta attributes
3. If the source is pinned by `rev`/`hash`, add `passthru.updateScript` (see "Updating
   pinned packages" above) so `scripts/update-packages.sh` picks it up — or add it to that
   script's `MANUAL_ONLY` with the reason it can't be automated
4. Add to `pkgs/default.nix` overlay
5. Reference in user packages list via `pkgs.local.<package-name>`

## Security Considerations

- **Login/lock flow**: greetd runs DankMaterialShell's greeter (`dedsm.greetd`), which authenticates before the Hyprland session exists and unlocks gnome-keyring on greetd's own PAM stack; plymouth covers the boot so no console text shows between splash, greeter and session — see [`docs/login-flow.md`](./docs/login-flow.md)
- **Fingerprint policy**: `dedsm.fingerprintPolicy` gates *all* fprintd use (the lock screen, sudo, login) from a single polkit rule, implementing Apple's documented Touch ID conditions (restart, logout, 48h idle, password interval + 4h biometric grace, 5 failed matches) — see [`docs/login-flow.md`](./docs/login-flow.md)
- **The brain store is encrypted**: `~/brain` is a git-crypt repository in which every file but `.gitattributes`, `.gitignore` and `.git-crypt/` is ciphertext in git, the key encrypted to the GPG key; the CLI's gate and pre-push check refuse plaintext, foreign attribute sources and free-text commit messages, and the activation re-points the store's filter at the current git-crypt on every switch. File contents only: paths, sizes, commit times and metadata and the recipient's fingerprint stay readable, an unlocked clone's `.git` holds the key, and a plain `git clone` (no hooks) or `--no-verify` on both commit and push runs no brain check — see [`docs/brain-skill.md`](./docs/brain-skill.md) ("Encryption", "What this does not protect")
- **SSH keys**: Managed through Home Manager SSH configuration
- **GPG setup**: Configured for git signing with a specified key ID (one key whose UIDs cover every address in use: a `gitdir:` include in the host module switches `user.email` per directory and restates the signing key: `~/Develop/stoda/` on manwe, `~/Develop/Glopros/` on morgoth, and `~/Develop/Carv/` on morgoth via its own file); agent enablement is opt-in via the `gnupg` NixOS module on Linux and `programs.gnupg.agent` in `modules/darwin/default.nix` on macOS. The `ssh` home-manager module points `SSH_AUTH_SOCK` at that agent on both platforms and refreshes its pinentry when an activation changes it, because the agent resolves pinentry to a `/nix/store` path once at startup and nothing otherwise recycles it across a rebuild: an agent that outlives a gnupg or pinentry bump fails every passphrase prompt with "No pinentry" once GC drops the old path — while still answering pings and looking healthy — and takes ssh down with it, not just signing. The remedy differs per platform: NixOS keeps the path in `/etc/gnupg/gpg-agent.conf`, so `gpgconf --reload` (SIGHUP) suffices and leaves socket activation alone. SIGHUP flushes the agent's whole cache, though, YubiKey PINs included, so the reload only fires when that file differs from the copy saved at the last reload (`~/.local/state/gpg-agent.conf.loaded`). When one does fire, the module first checks which PINs are unlocked (pinentry mode `cancel`, so no prompt and no retry used; the sign PIN's check makes a discarded signature) and asks for those again right away from a transient user unit, `gpg-card-unlock`, so the switch doesn't block; Darwin has no `gpg-agent.conf` at all and uses gnupg's compiled-in default, so the process itself must be killed and is restarted on demand by the module's zsh hook. That kill is targeted: it only fires when the running agent's executable isn't this generation's `${pkgs.gnupg}` store path (pinentry is a build input of gnupg, so a pinentry bump counts), because killing scdaemon also resets the YubiKey and costs a PIN prompt per key (sign and auth are verified separately) — a no-op rebuild must not do that
- **1Password integration**: CLI + GUI, opt-in via the `onepassword` NixOS module
- **Drawing tablet** (One by Wacom M, CTL-672): driven by the in-kernel `wacom` driver, not OpenTabletDriver (dropped: it blacklists `wacom` and pins its mapping to one monitor layout in an unmanaged settings file). Hyprland maps it in `modules/home/hyprland` (`input.tablet`): to the focused monitor, with the active area trimmed to 16:9
- **YubiKey / fingerprint / Ledger / game controllers**: Opt-in via the `peripherals` NixOS module. The controller rules (`hardware.steam-hardware`) exist for the `hidraw` node — rumble, LEDs, gyro, battery — which, unlike the evdev nodes, gets no ACL from logind on its own; they must also sort before systemd's `73-seat-late.rules`, which is why `pkgs.game-devices-udev-rules` (installed unprefixed by nixpkgs) does not work here
- **Firmware updates**: Opt-in via the `fwupd` NixOS module
- **Firewall**: Review settings for production use — `core` currently disables it for the trusted-network laptop use case

## Development Environment Tips

### Nix Development
- Use `nix develop` for temporary development environments
- Leverage Home Manager for consistent developer tooling
- Custom packages should include proper `meta` information

### Editor Integration
- Neovim: hand-rolled config (no plugin manager, all plugins declared in Nix), LSP/formatting/linting all Nix-provisioned — see [`docs/nvim.md`](./docs/nvim.md)
- Claude Code: pinned version, managed-but-mergeable settings, auto memory off, hooks, status line — see [`docs/claude-code.md`](./docs/claude-code.md)
- Playwright MCP: points at a Nix-managed Chromium instead of downloading its own — see [`docs/playwright-mcp.md`](./docs/playwright-mcp.md)
- Agent harness plugins: rtk, rtk's `rtk:posthook` output-compression pipeline (Claude Code only), direnv and the personal `brain` skill (CLI with git, a patched git-crypt and dstask baked in, commit hooks written by `brain hooks --install` and re-installed by the activation on every switch (the activation seeds no store: `brain init` does), SessionStart hooks that run `brain health --hook`: store issues with their remedies plus one workload line, and a desktop notification on a 15-minute timer whose schedule the store decides through `brain notify --claim`) installed into Claude Code and Antigravity from one module, with a `dedsm.agent-harness.<plugin>.<harness>` flag for each pair; rtk's awareness text (`~/.claude/RTK.md`) is generated from the pinned rtk at build time — see [`docs/agent-harness.md`](./docs/agent-harness.md)
- Google Antigravity (hub + IDE + `agy` CLI): from `pkgs.unstable` (a third-party flake input until nixpkgs caught up), both hosts (enabled in `users/david/shared.nix`; the IDE's keyring flag is Linux-only) — see [`docs/antigravity.md`](./docs/antigravity.md)

### Debugging
```bash
# Check Nix daemon logs (Linux)
journalctl -u nix-daemon

# Home Manager logs (Linux)
journalctl --user -u home-manager-<username>

# System generation comparison (NixOS)
nix profile diff-closures --profile /nix/var/nix/profiles/system

# Darwin system profile
ls -la /nix/var/nix/profiles/system*
```

## Backup and Recovery

### Configuration Backup
```bash
# Git-based backup (recommended)
git add . && git commit -m "Update configuration"
git push origin main
```

### System Recovery (NixOS)
```bash
# Rollback to previous generation
sudo nixos-rebuild switch --rollback

# List available generations
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system

# Boot into specific generation
sudo nixos-rebuild switch --switch-generation <generation-number>
```

### System Recovery (Darwin)
```bash
# Rollback to previous generation
sudo darwin-rebuild switch --rollback

# List available generations
ls -la /nix/var/nix/profiles/system-*-link
```

### Git Workflow
- Commit configuration changes before major system updates
- Use descriptive commit messages for tracking changes
- Default branch is `main`
- Consider branching for experimental configurations

## Troubleshooting

### Common Issues
- **Flake evaluation errors**: Check syntax with `nix flake check`
- **Module conflicts**: Verify option namespacing in custom modules
- **"Refusing to evaluate package … because it has an unfree license"**: add the package's name to the allowlist of the set it comes from in `lib/pkgs.nix`, and mark its use site `# unfree (lib/pkgs.nix)`
- **Home Manager activation**: Verify user has write access to config directories
- **Darwin rebuild fails**: Ensure nix-daemon is running, try `sudo launchctl kickstart -k system/org.nixos.nix-daemon`

### Performance Tips
- Build parallelism is `max-jobs = "auto"` / `cores = 0` (all CPUs) on both platforms: the NixOS defaults on manwe, and set explicitly in `modules/darwin/default.nix` (morgoth used to pin 4/4). A build that still runs on one core comes from the derivation itself (no `enableParallelBuilding`, or a serial link step), not from Nix's config
- `home-manager.useUserPackages = true` (`modules/nixos/core`, `lib/darwin-host.nix`) installs home packages through the system profile, which is what lets system GC reclaim old home closures. `home-manager.useGlobalPkgs = true` (`modules/common`, both platforms) makes Home Manager evaluate with the system `pkgs`, overlays included, instead of importing a second nixpkgs
- `nix.settings.auto-optimise-store = true` (NixOS) / `nix.optimise.automatic = true` (Darwin) dedupe the store
- Garbage collection is automatic via `nix.gc` — weekly `--delete-older-than 30d` in `modules/nixos/core` (systemd timer) and in `modules/darwin/default.nix` (launchd, `interval` instead of `dates`). Because home-manager is embedded in the system generation (`useUserPackages`, `enableLegacyProfileManagement` left at its default `false`), pruning system generations reclaims old home closures too — no separate user-context GC is needed. NixOS also caps the boot menu via `boot.loader.systemd-boot.configurationLimit`, at **5** — manwe's ESP is 510 MiB and each distinct kernel+initrd pair costs ~80 MiB, so a longer menu fills `/boot` and wedges the next rebuild. GC pressure and boot-menu length are separate problems: the weekly job cannot free `/boot`, and `--delete-older-than` cannot touch dev-shell gcroots (see the direnv note above), which is why a store that looks stuck usually is not.
- **Dev shells are not reclaimed by GC while their `.direnv` exists**: `nix-direnv` (`use flake`) registers the devShell closure and its flake inputs as live gcroots under `/nix/var/nix/gcroots/auto/`, which are protected regardless of `--delete-older-than`. They are reclaimed automatically only after the flake input is superseded (on `flake.lock` update + reload) or the `.direnv` is removed. To reclaim a stale project's shell, `rm -rf <project>/.direnv` then let the next GC run
- For a manual sweep you can still run `nix-collect-garbage -d`

### Getting Help
- Check NixOS manual: `nixos-help`
- Home Manager manual: Available online at nix-community/home-manager
- nix-darwin manual: Available online at LnL7/nix-darwin
- Nix language reference: `nix --help` and online documentation

## Further documentation

- [`README.md`](./README.md) — human-facing overview and setup instructions
- [`docs/claude-code.md`](./docs/claude-code.md) — Claude Code package pinning, settings-merge strategy, auto memory off, hooks, status line
- [`docs/playwright-mcp.md`](./docs/playwright-mcp.md) — Playwright MCP browser wiring
- [`docs/antigravity.md`](./docs/antigravity.md) — the three Google Antigravity components, from `pkgs.unstable`: why the `antigravity-nix` input they used to come from was dropped (and how nixpkgs' builds differ — no FHS sandbox, no google-chrome), the IDE's keyring flag (Linux-only), and macOS
- [`docs/agent-harness.md`](./docs/agent-harness.md) — plugins shared across coding agents (rtk, rtk-posthook, direnv, brain): the per-harness flags and their validation, what the BUSL compression engine's `rtk:posthook` pipeline compresses (and its lockfile-summary caveat) and the build-time `rtk pipeline validate` guard, why rtk's `RTK.md`/`AGENTS.md` are generated by the pinned rtk's own `rtk init` in the build sandbox, why the Claude Code hook goes through the claude-code module's `managedSettings` instead of a second writer of `settings.json`, the `@RTK.md` line kept in an otherwise unmanaged `~/.claude/CLAUDE.md`, the combined rtk+direnv Antigravity hook, the brain plugin (one `SKILL.md` for both harnesses, store machinery installed once, and the two read-only values the herdr module reads to install the brain space's mods), rtk's BUSL licence, and how to add a harness such as Codex
- [`docs/nvim.md`](./docs/nvim.md) — Neovim configuration
- [`docs/herdr.md`](./docs/herdr.md) — Herdr (`dedsm.herdr`, both hosts): herdr-desktop and herdr-core straight from nixpkgs (on macOS with the `keys.macos.json` base and `HC_QUIET_MS` set through a launchd agent), how to tell the running core or app is older than the installed one and restart it, how Claude Code sessions come back in terminals herdr-core restarted after a reboot or logout (a `SessionStart`/`SessionEnd` hook reports `claude --resume <id>` as an OSC 7577 resume command, which herdr-core 0.1.23 and later runs after a loss; Claude Code sends none itself as of 2.1.340, and herdr-core has no trust rules), why desktop notifications come from Claude Code's hooks (the app only toasts in its own window), herdr-app's own shortcuts and the one surviving key sequence, Solarized theme and foot's font merged into the app's own `keys.json`/`settings.json` the way Claude Code's settings are, the edge-nav mod for Neovim-aware `ctrl+h/j/k/l` (the `herdr-nav` layout it needs, since the app never docks a mod into a shipped layout, and the `after/plugin` shim that beats vim-tmux-navigator), the core's typing pause cut to 250 ms (`HC_QUIET_MS`), the brain space's mods (`dedsm.herdr.brain`: copied into `mods/` with a stamp per folder and removed when the option goes off, never touching `brain-store-*`; on by default where herdr and the brain plugin are; the keys `ctrl-shift-a`, `ctrl-shift-i` and `ctrl-shift-s`, checked against herdr's shipped keys at build; the resume command carrying `BRAIN_DIR`), notes for pinning upstream releases, and what went with the terminal herdr when it was removed
- [`docs/brain-skill.md`](./docs/brain-skill.md) — the personal "second brain" agent skill (Claude Code + Antigravity; the CLI's two-tier test suite, run in parallel by `tests/prun.py` in `checks.<system>.brain` and `brain-fast` and never by a rebuild, the rules every new test follows ("Writing tests": in-process, store templates built once per run, CPU-time budgets, no sleeps, every spawn through the fixture, each behaviour tested once (subTest tables, slow scenarios of named subTests), every `--json` output checked against its schema by the fixture, enforced by meta-tests), and the test clock only `BRAIN_TEST=1` unlocks; manual in `AGENTS.md` since v15, split since v18 into an always-loaded core plus topic files in `.agents/rules/` following Antigravity's rules conventions and size limits), including the v14 state-reading gate (no tracker standings in a page body) and how it is scoped to a commit's added lines, and the v16 organisation layer (areas as the durable `parent` of goals and `brain q --under`, org pages with a generated `mocs/orgs.md` column, event notes, digests pinned to their `raw/` source by hash, and the gate refusing in-place `raw/` edits), and v17's workspaces (`brain where`/`track`/`ignore`/`snooze`, identity by git remote so worktrees and machines agree, harness-agnostic session hooks, the FILE A SESSION workflow) and concurrent-session safety (`brain commit` with explicit paths, log entries written into the staged `log.md`, generated files rebuilt from the staged tree, no auto-rebase over others' uncommitted work), and v19's ignored `tmp/` scratch directory, and v20's encryption (git-crypt over every store file but `.gitattributes`, `.gitignore` and `.git-crypt/`, both of those fixed files written by the CLI, `sync` moving a store's extra `.gitignore` lines to `info/exclude`; the unlocked/locked/plain states, the decrypting reads, the gate's G1–G7, the pre-push check P1, generated commit messages only, `brain init`/`clone`/`encrypt`, the auto-unlock a writer or page read runs itself in a store locked for want of the key when a pinentry can ask (never from hooks, `check`, `do`, `--json` reads, the timer or status commands; one prompt under an flock), and the CLI refusing the default store under `BRAIN_TEST` or from a checkout), and v20's `brain day` (a ranked pick list over dated items, owed and waiting dstask tasks, limits and quiet work; the activity clock that decides what is quiet, from git history by author date (a body or `status:` change, or a log line naming the page, never a `verified`/`next`/`due` stamp; an area by its descendants, a goal only through STALLED), cached in `.git/brain/` and warmed by the post-commit hook, degraded to `created` past a 2 s budget or in a shallow clone, with `index.md` free of any date-dependent marker; the `brain.day/1` and `brain.health/1` JSON contracts; workload tokens beside the store tokens, each class with its remedy table; the dstask reader with `show-open --`; goal `horizon` with its nesting rule and dated milestones), and the commit path (`brain commit` classifying every path so `git rm`, `brain mv` and typos behave, the generated `<bucket>: N files` message and the `GENERATED_MESSAGES` exemption, the refusal of a store newer than the CLI, the CLI-written hook shims and their `hooks` check, link and claims lints read from the staged tree), and the v20 store config (`brain.toml`, plaintext and tracked, and the per-machine `local.toml`, validated by one `CONFIG_KEYS` registry and shown by `brain config`; precedence from the built-in default through ancestors and pages to a flag, with the worked `quiet_days` table), the `FIELDS` registry for page fields (shape rules, `with`/`subject` as links, `brain tag`, parent cycles, near-miss and unknown keys, unreadable frontmatter lines) and `PERSONAL.md` (the owner's standing instructions, checked by `brain check`), and v20's 1:1 series and meetings (`brain meet`: topics carried between meetings with a stable identity, a generated Promises region from dstask, the carry rule in the gate, a generated `mocs/meetings.md`), performance reviews and evidence (`brain evidence`, the prepend-only gate, `brain perf` windows and `--write`, review cycles and the `review_missing` token) and neutral IDs for the pages whose names would say who they are about (N1 in the gate, N2 keeping a sensitive page and its person in separate commits, `brain mv` refusing a rename and `--neutral` replacing a readable stem), and v20's manual (a 22 KB `AGENTS.md` core plus sixteen topic files, among them `encryption.md`, whose fenced commands the slow tests run as a rehearsal ("Two machines changed the same file"); a plain, never-encrypted store is refused by every writer and by `brain sync` (the one-time move of v19 stores into new encrypted ones is history: its procedure left the manual), and a sync runs in place, never on a copy; `CLAUDE.md` imports `AGENTS.md` then the owner's `PERSONAL.md`; the v19 to v20 bump is mechanical), and v22's one file per inbox capture (`raw/inbox/<stamp>-<id>.md` with `captured`/`about`/`item`/`from`/`module` frontmatter replacing `raw/inbox.md`, `capture --item/--from`, `ids.path`, `file_entry` carrying the path, the mechanical v21 to v22 migration in `brain sync`; a task's `context` in `brain.day/1`, the pages that name it by uuid, its project page and its creation date, with the manual's rule that a session writes where a task came from), and v21 (the store's UI as a herdr-desktop space, drawn by a mod from versioned JSON read models that brain.py computes, the `CONTRACTS` registry and the global `--store` flag; one write path, `brain do <verb>` plus `tick`, `capture --commit/--drop` and `edit`, which plans its write set, commits exactly that through the gate and either answers `brain.write/1` or refuses with one of the codes (`dirty`, `staged`, `locked`, `plain`, `hooks`, `busy`, `gate`, `sign`, ...) and its remedy, leaving the store as it was, every write path checking the same preconditions, the raw capture form included; store-declared modules in `modules/<name>.toml` (calendar, list, table or board); `brain ui` and `brain.toml` `[ui]`, with `session.agent` in `local.toml`; and a manual of seventeen topic files, `app.md` added to v20's sixteen (sixteen again in v22, when `moving-a-store.md` left after the move); the v20 to v21 bump is mechanical too; see also [`docs/brain-space.md`](./docs/brain-space.md))
- [`docs/brain-space.md`](./docs/brain-space.md) — the brain store's UI as a herdr-desktop space (brain v21, inbox as one file per capture since v22; the herdr mod is in `skills/brain/herdr-mod/`: its views, actions, capture with undo and the session hand-offs, installed by the herdr module (`dedsm.herdr.brain`, on by default where herdr and the brain plugin are) with the keys `ctrl-shift-a` (the space), `ctrl-shift-i` (capture) and `ctrl-shift-s` (the session strip over any tab)): brain.py computes every view as versioned JSON (the `CONTRACTS` registry) and the mod only renders it (a source scan forbids sorting, counting, date arithmetic and literals for statuses, tags, buckets, paths or view ids in the mod; render snapshots from the golden documents; the "Brain: open" overlay finds or creates the space and never closes a tab; buttons and mnemonics run `brain do` in a dialog that shows a refusal with its remedy; capture is a dialog with a visible target (every capture one file in `raw/inbox/`, v22) and a toast whose Undo deletes the file; hand-offs are typed into the labelled agent terminal whatever it is doing (`hc send`, never forced; a busy agent queues them), else a new session starts with them); the handshake `brain ui --json` (`brain.ui/1`: the views this store has, detected from its pages, with the reason for each and for every hidden one; the session argv `env BRAIN_DIR=<store> <agent>` from `local.toml`'s `session.agent`; hand-off templates, capture forms, reserved keys, watch patterns), `brain.toml` `[ui]` (`order`, `show`, `hide`), store modules (`modules/<name>.toml`: a calendar, list, table or board over a filter of the store's own pages with an optional capture template, validated by `check` and the gate, `brain module`, `brain capture --module`, invented examples under `templates/examples/` that `init` and `sync` never copy), the read models (`brain pages`, `page`, `inbox`, `links --to`, `meet --series`/`--prep`/`--list`, `perf --list`, `evidence --list`, each `--json` with a schema and golden; a locked store answers `--json` with its own state and the text forms refuse), the global `--store` flag, the writes (`brain do <verb>`, `tick`, `meet --topic`, `capture --about/--item/--from/--commit/--drop`, `edit`: the write set planned before anything is written and refused when another session has touched it, exactly those paths committed with a generated message, everything put back on any refusal, the push reported, all as `brain.write/1` with its refusal codes), and the SessionStart hooks' `store:` line and other-store warning
- [`docs/dms.md`](./docs/dms.md) — DankMaterialShell (Dux Shell since 2.0): what it replaced, the 2.0 rename, the `programs.dux-shell` module and why Quickshell must come from the same package set as the shell (Qt must match the wrapped QML modules), how settings are split between a declared `config.d/` drop-in and a writable `settings.json` (and why the declared file must be in the current schema version), the Screencast rule seeded into `notificationRules` so the notification menu's mutes persist, `session.json` seeding, the `dankshell` PAM stack, the `pkill -HUP -f 'gtk'` that killed the settings portal on every light/dark transition (patched out until 2.1.1 dropped it upstream; the package is now unpatched, with how to patch the embedded shell if needed again), the fingerprint duty-cycle bug that two former patches worked around until upstream fixed it in 1.6.3, the `dms ipc` keybind targets, the screenshot and screen-recording pickers (`dms dmenu` scripts; recording via gpu-screen-recorder in a transient unit, with the setcap `gsr-kms-server` wrapper it needs), Wellbeing being off, and the panels and commands it must not be allowed to own
- [`docs/theme.md`](./docs/theme.md) — scheduled dark/light switching: DMS as the **sole** owner of the `color-scheme` dconf key (and the list of home-manager options that must therefore stay unset), the DMS → dconf → xdg-desktop-portal-gtk → Firefox/Slack chain, why `gtk-theme` is pinned to `adw-gtk3` in both modes (any change snaps every running Chromium/Electron app — Slack — back to the mode it was launched in), why GTK3 reaches the palette only through the `dank-colors.css` import in `gtk.css` (and what `GTK_USE_PORTAL=1` adds on top, which isn't the mode), the post-`dconfSettings` activation guard, and the matugen templates that carry a transition to foot and tmux
- [`docs/login-flow.md`](./docs/login-flow.md) — the DMS greeter as the auth gate (and why it beat autologin plus a boot lock), the fprintd/polkit fingerprint policy (Apple's Touch ID conditions, mapped) and why it can't live in PAM, greetd's PAM delegating to `login` since 26.11 (so the greeter's keyring unlock, no-fingerprint and password stamp all come from `login`), gnome-keyring PAM unlock, boot-speed rationale
- [`docs/performance.md`](./docs/performance.md) — the `dedsm.performance` module: sched_ext/`scx_lavd` through scx_loader (`services.scx-loader` since 26.11), ananicy-cpp with CachyOS rules, writeback sysctls sized for 128 GiB, what was deliberately *not* ported from CachyOS, and the frequency limit `powertop` leaves behind
- [`docs/granola.md`](./docs/granola.md) — Granola (meeting notes) repackaged from the macOS auto-update zip: the platform-label patch the API needs, why `ELECTRON_FORCE_IS_PACKAGED` and the `process.resourcesPath` rewrite are needed (dev mode otherwise registers `granola-dev://`), building its SQLite fork (npm sources plus a patch, since 7.749 stopped bundling the C++) against `electron.headers` past nixpkgs' `node-gyp` wrapper, `patchelfUnstable` for `drag.node`, the Electron-major guard, how system-audio capture works on Linux (default-output monitor, tested), what doesn't work, and the feed-driven updater
- [`docs/local-llm.md`](./docs/local-llm.md) — the local model server (`dedsm.localLlm`): llama.cpp's router behind `services.llama-cpp`, loading and idle unloading, how to call it, adding and updating models through `models.json`, why they're in the Nix store, and the service environment the router needs
- [`docs/hex.md`](./docs/hex.md) — Hex local voice dictation from its own flake: the cleanup flow (Labs toggles, the two-model `cleanup` transform and its rules, its cold and warm timings, why the term list isn't a set of replacements, the trust prompt, why Nix copies the transform rather than linking it, and why streaming and OpenCode don't help), why the input is pinned to a release tag and follows `nixpkgs` (it followed `unstable` until 26.11 for a newer Rust), the Hyprland keys (toggle, not hold, and why the key in Hex's Settings does nothing), Annotate and how it differs from `dms-screencast`, how the pen finds the picked screen since v3.4.0 (the local patches that did it on v3.3.0 are gone), why it stops at the bar, and why window picks stay offset, the declared settings (Parakeet Unified English, terminal paste, mic released when idle), why the live text lab needs a streaming model, the `hex-model` download service, the "Speakers (loopback)" device (a `pw-loopback` service plus an ALSA entry in `~/.asoundrc`, because Hex's list shows ALSA devices only), why models stay out of the Nix store, and what Dux Shell does and doesn't do for it
- [`docs/share-picker.md`](./docs/share-picker.md) — the macOS-style screen share overlay (`dedsm.sharePicker`) that replaces `hyprland-share-picker`: how xdph runs it and what it must print, why keyboard focus is on demand, the fallback to the stock picker, repeat prompts, and `share-picker --preview`
- [`docs/hibernation.md`](./docs/hibernation.md) — s2idle drain floor on 128 GiB RAM, suspend-then-hibernate settings, why `boot.resumeDevice` must be set explicitly with a systemd initrd, `pm_async=0` resume workaround

Remember the mandate at the top of this file: these all need to stay current.
