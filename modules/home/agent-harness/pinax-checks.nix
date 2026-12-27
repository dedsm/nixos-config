# Eval-time checks of how Pinax is wired into a host's Home Manager user (docs/pinax.md): the
# per-harness flags turning programs.pinax and its parts on and off, the Claude Code hook
# in Pinax's plugin folder, and the notifier's sender. Evaluated on the real host with
# `extendModules`, so they follow whatever the host and users/ layers say. `nix flake check`
# builds the result (checks.<system>.pinax-wiring, see flake.nix); a wrong value fails
# evaluation with the case named.
{
  lib,
  pkgs,
  host,
  user,
}:
let
  extended =
    mods:
    (host.extendModules {
      modules = [ { home-manager.users.${user} = mods; } ];
    }).config.home-manager.users.${user};

  base = host.config.home-manager.users.${user};
  pinaxOff = {
    dedsm.agent-harness.pinax.claude-code = lib.mkForce false;
    dedsm.agent-harness.pinax.antigravity = lib.mkForce false;
  };
  noClaude = extended { dedsm.agent-harness.pinax.claude-code = lib.mkForce false; };

  # Pinax's Claude Code plugin folder holds its SessionStart hook; nothing goes in settings.json.
  hasClaudeHook = u: u.home.file ? ".claude/skills/pinax/hooks/hooks.json";

  cases = [
    {
      name = "on by default, in both harnesses";
      got = with base.programs.pinax; [
        enable
        claudeCode.enable
        antigravity.enable
      ];
      want = [
        true
        true
        true
      ];
    }
    {
      name = "the Claude Code SessionStart hook, in Pinax's plugin folder";
      got = hasClaudeHook base;
      want = true;
    }
    {
      name = "off in Claude Code only: still on, without the Claude Code part or its hook";
      got = [
        noClaude.programs.pinax.enable
        noClaude.programs.pinax.claudeCode.enable
        noClaude.programs.pinax.antigravity.enable
        (hasClaudeHook noClaude)
      ];
      want = [
        true
        false
        true
        false
      ];
    }
    {
      name = "off in every harness: off";
      got = (extended pinaxOff).programs.pinax.enable;
      want = false;
    }
    {
      name = "the Claude Code part follows the claude-code module";
      got = (extended { dedsm.claude-code.enable = lib.mkForce false; }).programs.pinax.claudeCode.enable;
      want = false;
    }
    {
      name = "the notifier's sender: CLINotify on macOS, the module's notify-send elsewhere";
      got = lib.any (lib.hasInfix "CLINotify.app") base.programs.pinax.notify.sender;
      want = pkgs.stdenv.hostPlatform.isDarwin;
    }
  ];

  wrong = lib.filter (c: c.got != c.want) cases;
in
assert lib.assertMsg (wrong == [ ]) (
  "pinax wiring: " + lib.concatMapStringsSep "; " (c: "'${c.name}' is ${builtins.toJSON c.got}") wrong
);
pkgs.runCommandLocal "pinax-wiring-checks" { } "touch $out"
