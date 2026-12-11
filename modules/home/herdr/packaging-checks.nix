# Eval-time checks of how the brain space is wired into a host's Home Manager user
# (docs/brain-space.md, "Packaging"): the toggle's default and its assertions, evaluated on the
# real host with `extendModules`, so they follow whatever the host and users/ layers say.
# `nix flake check` builds the result (checks.<system>.brain-herdr, see flake.nix); a wrong
# default fails evaluation with the case named.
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
  brainOff = {
    dedsm.agent-harness.brain.claude-code = lib.mkForce false;
    dedsm.agent-harness.brain.antigravity = lib.mkForce false;
  };

  # The messages of the assertions that fail in a configuration.
  failing = u: map (a: a.message) (lib.filter (a: !a.assertion) u.assertions);

  cases = [
    {
      name = "on by default where herdr and the brain plugin are";
      got = base.dedsm.herdr.brain.enable;
      want = true;
    }
    {
      name = "off with herdr off";
      got = (extended { dedsm.herdr.enable = lib.mkForce false; }).dedsm.herdr.brain.enable;
      want = false;
    }
    {
      name = "off with the brain plugin off in every harness";
      got = (extended brainOff).dedsm.herdr.brain.enable;
      want = false;
    }
    {
      name = "still on with the brain plugin in one harness only";
      got =
        (extended { dedsm.agent-harness.brain.claude-code = lib.mkForce false; }).dedsm.herdr.brain.enable;
      want = true;
    }
    {
      name = "no assertion fails by default";
      got = failing base;
      want = [ ];
    }
    {
      name = "turned on without herdr: an assertion fails";
      got = lib.any (lib.hasInfix "needs dedsm.herdr.enable") (
        failing (extended {
          dedsm.herdr.enable = lib.mkForce false;
          dedsm.herdr.brain.enable = true;
        })
      );
      want = true;
    }
    {
      name = "turned on without the brain plugin: an assertion fails";
      got = lib.any (lib.hasInfix "needs the brain plugin") (
        failing (extended (lib.recursiveUpdate brainOff { dedsm.herdr.brain.enable = true; }))
      );
      want = true;
    }
  ];

  wrong = lib.filter (c: c.got != c.want) cases;
in
assert lib.assertMsg (wrong == [ ]) (
  "herdr brain packaging: "
  + lib.concatMapStringsSep "; " (c: "'${c.name}' is ${builtins.toJSON c.got}") wrong
);
pkgs.runCommandLocal "brain-herdr-packaging-checks" { } ''
  # the package the activation installs holds the mods, and the mods carry no store of their own
  for mod in brain brain-open brain-capture brain-undo brain-session; do
    test -f ${base.dedsm.herdr.brain.modsPackage}/$mod/main.js
  done
  touch $out
''
