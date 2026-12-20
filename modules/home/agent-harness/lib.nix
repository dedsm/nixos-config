# Shared definitions for the agent-harness module: which plugin is installed
# into which coding-agent harness, and what each plugin consists of. Imported
# by ./default.nix (which writes the files) and by the claude-code module
# (which owns ~/.claude/settings.json and so must splice the hook entries into
# its own managedSettings — see docs/agent-harness.md § Claude Code).
{
  lib,
  pkgs,
  config,
}:
let
  cfg = config.dedsm.agent-harness;

  supported = import ./supported.nix;

  # A plugin is active in a harness when that harness's module is enabled and
  # the plugin's flag for it isn't turned off. Flags default to on.
  flagOn = plugin: harness: config.dedsm.${harness}.enable && cfg.${plugin}.${harness};
  active = lib.mapAttrs (plugin: harnesses: lib.genAttrs harnesses (flagOn plugin)) supported;

  brainHealthCommand = "~/.local/bin/claude-brain-health.sh";

in
{
  inherit active supported;

  # The brain plugin's health hook. SessionStart is shared with other tools'
  # entries, so the claude-code merge array-merges it, dropping any stale copy
  # of a managed entry by its ~/.local/bin/claude-* command path — which
  # therefore stays stable across rebuilds (./default.nix links the script
  # there), and which also removes a previously merged entry once the flag is
  # off.
  claudeCode.sessionStart = lib.optional active.brain.claude-code {
    # Deliberately not "compact": the line would repeat mid-task.
    matcher = "startup|resume|clear";
    hooks = [
      {
        type = "command";
        command = brainHealthCommand;
      }
    ];
  };
}
