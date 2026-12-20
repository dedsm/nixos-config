# Plugins shared across coding-agent harnesses (Claude Code, Antigravity),
# each switchable per harness via `agent-harness.<plugin>.<harness>` in the
# user config. See docs/agent-harness.md.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  harness = import ./lib.nix { inherit lib pkgs config; };
  inherit (harness) active;

  antigravityDirenv = active.direnv.antigravity;

  antigravityPluginName = "direnv";
  antigravityHook = import ./antigravity-hook.nix {
    inherit pkgs;
    direnv = antigravityDirenv;
    direnvPkg = config.programs.direnv.package;
  };

  brain = import ./brain.nix {
    inherit pkgs;
    # `brain edit` opens the Neovim the user configured (modules/home/nvim), not a bare one
    nvim = if config.dedsm.nvim.enable then config.programs.neovim.finalPackage else pkgs.neovim;
  };
  brainAnywhere = lib.any lib.id (lib.attrValues active.brain);
in
{
  # One flag per supported plugin/harness pair, all on by default; a plugin only
  # takes effect where that harness's own module is enabled. Unknown plugins and
  # unsupported pairs are rejected by the module system as undefined options.
  options.dedsm.agent-harness =
    lib.mapAttrs (
      plugin: harnesses:
      lib.genAttrs harnesses (
        h:
        lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Install the ${plugin} plugin into ${h}.";
        }
      )
    ) (import ./supported.nix)
    // {
      # Read by modules/home/herdr, which installs the brain space's mods only where
      # the CLI they run is installed (docs/brain-space.md, "Packaging").
      brainActive = lib.mkOption {
        type = lib.types.bool;
        readOnly = true;
        default = brainAnywhere;
        description = "Whether the brain plugin is active for at least one harness.";
      };
      brainHerdrMods = lib.mkOption {
        type = lib.types.package;
        readOnly = true;
        default = brain.herdrMod;
        defaultText = lib.literalMD "the herdr mods of the brain space, built with this CLI";
        description = "The brain space's herdr mod folders (one subfolder per mod), config.js naming this build's CLI.";
      };
    };

  config = lib.mkMerge [
    # Antigravity loads every directory under ~/.gemini/config/plugins.
    (lib.mkIf antigravityDirenv {
      home.file.".gemini/config/plugins/${antigravityPluginName}/plugin.json".text = builtins.toJSON {
        name = antigravityPluginName;
        version = "1.0.0";
        description = "Nix-managed agent-harness plugin: direnv environment loading";
      };

      home.file.".gemini/config/plugins/${antigravityPluginName}/hooks.json".text = builtins.toJSON {
        "${antigravityPluginName}-rewrite" = {
          enabled = true;
          PreToolUse = [
            {
              matcher = "run_command";
              hooks = [
                {
                  type = "command";
                  command = "${antigravityHook}";
                  timeout = 10;
                }
              ];
            }
          ];
        };
      };
    })

    # Personal "brain" tracking store. Whichever harness has the skill, we manage
    # exactly three things:
    #   1. the skill + its canonical template (the mechanism and the latest conventions),
    #   2. the `brain` CLI (schema/gate/writers/hooks), and
    #   3. idempotent (re)installation of the commit hooks on every switch, and
    #      the re-point of the store's git-crypt filter at this build's git-crypt.
    # The four hooks (pre-commit gate, commit-msg generated-message check,
    # pre-push check, post-commit auto-push and activity warm) are three-line
    # shims `brain hooks --install` writes into ~/brain/.git/hooks; they exec
    # this CLI's store path, so each switch re-points them at the current build.
    # The filter names git-crypt by absolute store path too (a hook's PATH has
    # no git-crypt), so `brain encrypt --repoint` follows it on every switch
    # (it does nothing in a store without a key: a locked clone). The store
    # itself is never seeded here: `brain init ~/brain` creates one and `brain clone`
    # fetches one, and each installs its own hooks. The store's living content
    # (pages, index, log) is mutable user data - never symlinked/managed here.
    # Existing stores catch up to template changes via `/brain --sync`.
    (lib.mkIf brainAnywhere {
      # git-crypt for `git-crypt status` and the manual's fallbacks: the
      # patched build the CLI bakes in (brain.nix), so a fallback that writes
      # the filter config names the same git-crypt.
      home.packages = [
        brain.cli
        brain.gitCrypt
      ];

      home.activation.bootstrapBrain = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
        brain="$HOME/brain"
        if [ -d "$brain/.git" ]; then
          # git on PATH: the CLI shells out to it, and the activation's PATH has none.
          $DRY_RUN_CMD env PATH="${pkgs.git}/bin:$PATH" BRAIN_DIR="$brain" \
            ${brain.cli}/bin/brain hooks --install >/dev/null \
            || echo "brain: could not install the commit hooks in $brain; run \`brain hooks --install\`" >&2
          $DRY_RUN_CMD env PATH="${pkgs.git}/bin:$PATH" BRAIN_DIR="$brain" \
            ${brain.cli}/bin/brain encrypt --repoint >/dev/null \
            || echo "brain: could not point $brain's git-crypt filter at this build; \`brain encrypt --status\` names the remedy" >&2
        elif [ ! -d "$brain" ]; then
          echo "no store at ~/brain: run \`brain init ~/brain\`, or \`brain clone <url> ~/brain\`" >&2
        fi
      '';
    })

    # The `brain health` notification — the ambient half of the surfacing
    # story: the SessionStart hooks cover sessions, this covers the days when
    # none happen. The timer fires every 15 minutes; the store decides whether
    # a slot is due (`brain notify --claim`, schedule from brain.toml and
    # local.toml), so changing the days or time needs no rebuild. mkIf on the platform, not optionalAttrs: in a module, `pkgs`
    # comes from config, so attribute names must not depend on it. Home Manager
    # declares both systemd.user and launchd.agents on every platform.
    (lib.mkIf brainAnywhere {
      systemd.user = lib.mkIf (!pkgs.stdenv.hostPlatform.isDarwin) {
        services.brain-health = {
          Unit.Description = "brain store health check";
          Service = {
            Type = "oneshot";
            ExecStart = "${brain.healthNotify}";
          };
        };
        timers.brain-health = {
          Unit.Description = "brain store health notification (every 15 minutes; the store decides)";
          Timer = {
            OnCalendar = "*:0/15";
            Persistent = true; # laptop: fire on next wake if the slot was missed
          };
          Install.WantedBy = [ "timers.target" ];
        };
      };
      launchd.agents.brain-health = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin {
        enable = true;
        config = {
          ProgramArguments = [ "${brain.healthNotify}" ];
          StartCalendarInterval = map (m: { Minute = m; }) [
            0
            15
            30
            45
          ];
        };
      };
    })

    # Claude Code: the skill under ~/.claude/skills, and the health hook at the
    # stable path the claude-code module's SessionStart merge keys on (lib.nix).
    (lib.mkIf active.brain.claude-code {
      home.file.".claude/skills/brain/SKILL.md".source = brain.skillMd;
      home.file.".claude/skills/brain/templates".source = brain.templates;
      home.file.".local/bin/claude-brain-health.sh".source = brain.claudeHealthHook;
    })

    # Antigravity: a plugin rather than a loose ~/.gemini/config/skills entry, so
    # the skill and its health hook switch on and off together.
    (lib.mkIf active.brain.antigravity {
      home.file.".gemini/config/plugins/brain/plugin.json".text = builtins.toJSON {
        name = "brain";
        version = "1.0.0";
        description = "Nix-managed agent-harness plugin: the ~/brain personal tracking store skill and its session-start health line";
      };

      home.file.".gemini/config/plugins/brain/skills/brain/SKILL.md".source = brain.skillMd;
      home.file.".gemini/config/plugins/brain/skills/brain/templates".source = brain.templates;

      home.file.".gemini/config/plugins/brain/hooks.json".text = builtins.toJSON {
        brain-health = {
          enabled = true;
          SessionStart = [
            {
              type = "command";
              command = "${brain.antigravityHealthHook}";
              timeout = 15;
            }
          ];
        };
      };
    })
  ];
}
