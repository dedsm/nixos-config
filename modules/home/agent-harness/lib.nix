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

in
{
  inherit active supported;

  # The pinax plugin's health hook, as Pinax's module exposes it (read-only,
  # `[ ]` unless programs.pinax and its Claude Code part are on, which
  # ./default.nix sets from `active.pinax.claude-code`). SessionStart is shared
  # with other tools' entries, so the claude-code merge array-merges it,
  # dropping any stale copy of a managed entry by its ~/.local/bin/claude-*
  # command path. Pinax links its script at ~/.local/bin/claude-pinax-health.sh,
  # inside that prefix, so a rebuild replaces its entry, a flag turned off
  # removes it, and the switch dropped brain's claude-brain-health.sh entry.
  claudeCode.sessionStart = config.programs.pinax.claudeCode.sessionStart;
}
