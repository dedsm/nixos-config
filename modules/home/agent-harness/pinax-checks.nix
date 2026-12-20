# Eval-time checks of how Pinax is wired into a host's Home Manager user (docs/pinax.md): the
# per-harness flags turning programs.pinax and its parts on and off, the Claude Code hook entry
# reaching the managed settings, and the notifier's sender. Evaluated on the real host with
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

  # The command of every SessionStart entry a configuration hands the Claude Code merge.
  sessionStartCommands =
    u: lib.concatMap (e: map (h: h.command) e.hooks) u.programs.pinax.claudeCode.sessionStart;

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
      name = "the Claude Code SessionStart entry, at a path the claude-code merge owns";
      got = sessionStartCommands base;
      want = [ "~/.local/bin/claude-pinax-health.sh" ];
    }
    {
      name = "off in Claude Code only: still on, without the Claude Code part or its entry";
      got = [
        noClaude.programs.pinax.enable
        noClaude.programs.pinax.claudeCode.enable
        noClaude.programs.pinax.antigravity.enable
        (sessionStartCommands noClaude)
      ];
      want = [
        true
        false
        true
        [ ]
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
