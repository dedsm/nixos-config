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

  # Pinax comes from its own flake's Home Manager module (programs.pinax,
  # registered for every user in modules/common); this module only decides
  # where it is on, from the per-harness flags. See docs/pinax.md.
  pinaxAnywhere = lib.any lib.id (lib.attrValues active.pinax);

  # Both harnesses load MCP servers from a plugin directory, so the server is
  # declared in files Nix owns outright rather than in ~/.claude.json, which
  # Claude Code rewrites. Its environment (browser, profile directory) comes
  # from the playwright module's session variables.
  playwrightOn = harness: config.dedsm.playwright.enable && active.playwright.${harness};
  playwrightManifest = builtins.toJSON {
    name = "playwright";
    version = "1.0.0";
    description = "Nix-managed agent-harness plugin: Playwright MCP server";
  };
  playwrightServers = builtins.toJSON {
    mcpServers.playwright.command = lib.getExe pkgs.playwright-mcp;
  };
in
{
  # One flag per supported plugin/harness pair, all on by default; a plugin only
  # takes effect where that harness's own module is enabled. Unknown plugins and
  # unsupported pairs are rejected by the module system as undefined options.
  options.dedsm.agent-harness = lib.mapAttrs (
    plugin: harnesses:
    lib.genAttrs harnesses (
      h:
      lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Install the ${plugin} plugin into ${h}.";
      }
    )
  ) (import ./supported.nix);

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

    # Claude Code loads a directory under ~/.claude/skills that has a plugin
    # manifest as a plugin of its own (playwright@skills-dir).
    (lib.mkIf (playwrightOn "claude-code") {
      home.file.".claude/skills/playwright/.claude-plugin/plugin.json".text = playwrightManifest;
      home.file.".claude/skills/playwright/.mcp.json".text = playwrightServers;
    })

    (lib.mkIf (playwrightOn "antigravity") {
      home.file.".gemini/config/plugins/playwright/plugin.json".text = playwrightManifest;
      home.file.".gemini/config/plugins/playwright/mcp_config.json".text = playwrightServers;
    })

    # Pinax, the second brain the agents keep (docs/pinax.md). Its module
    # brings everything brain's plugin did here: the CLI (git, the patched
    # git-crypt, dstask and gnupg compiled in) with that git-crypt beside it,
    # the activation that re-installs ~/pinax's commit hooks and re-points its
    # git-crypt filter on every switch (it never seeds a store: `pinax init` or
    # `pinax clone` does), the 15-minute health notifier whose schedule the
    # store decides, and per harness the skill and its SessionStart hook. Its
    # own claudeCode/antigravity switches default to on whatever is installed,
    # so they follow the flags here, which hold only where that harness's
    # module is enabled. The Claude Code hook entry reaches settings.json
    # through the claude-code module's merge (lib.nix's claudeCode.sessionStart).
    #
    # `nvim` is left unset: the package bakes in a Neovim that no command uses
    # yet (no `pinax edit`), and handing it the configured one would rebuild
    # Pinax on every Neovim change for nothing.
    (lib.mkIf pinaxAnywhere {
      programs.pinax = {
        enable = true;
        claudeCode.enable = active.pinax.claude-code;
        antigravity.enable = active.pinax.antigravity;
        # On macOS, the CLINotify app the cli-notify module installs (and
        # Claude Code's notifications use), as brain's notifier did, rather
        # than the module's osascript default, whose notification comes from
        # Script Editor. launchd expands no $HOME, hence homeDirectory. The
        # message is appended as the last argument.
        notify.sender = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin [
          "${config.home.homeDirectory}/Applications/CLINotify.app/Contents/MacOS/cli-notify"
          "--title"
          "pinax"
          "--message"
        ];
      };
    })
  ];
}
