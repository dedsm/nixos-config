# Shared definitions for the agent-harness module: which plugin is installed
# into which coding-agent harness. Imported by ./default.nix, which writes the
# files (docs/agent-harness.md).
{
  lib,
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
}
