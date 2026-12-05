{
  pkgs,
  config,
  lib,
  ...
}:
with lib;
let
  cfg = config.dedsm.fingerprintPolicy;

  # /run is a tmpfs, so "no state" and "nothing since the last boot" are the
  # same thing — that is the "password after a restart" condition, for free,
  # with nothing to reset and nothing to forget.
  stateDir = "/run/fingerprint-policy";
  passwordStamp = "${stateDir}/password-auth";
  fprintStamp = "${stateDir}/fingerprint-unlock";
  failures = "${stateDir}/failures";
  group = "fingerprint-policy";

  # One window for the machine rather than one per user, deliberately. The
  # polkit subject is the *calling process*, and pam_fprintd runs inside sudo,
  # which is root — so a per-user window would ask for root's stamp on a sudo
  # fingerprint while sudo's own PAM stack wrote david's.

  # Reads the counter into $n. The file is only ever replaced atomically, so
  # unreadable content is not a torn write — it is a broken invariant, and
  # `unreadable` says what that costs the caller.
  readFailures = unreadable: ''
    if n=$(${pkgs.coreutils}/bin/cat ${failures} 2>/dev/null); then
      case "$n" in
        "" | *[!0-9]*) ${unreadable} ;;
      esac
    else
      # Not written yet this boot: nothing has failed.
      n=0
    fi
  '';

  # Both clocks, as seconds-since. $sincePw is always valid past this point;
  # $sinceFp is -1 for "never" — which includes a stamp dated in the future,
  # because a backwards clock step (an NTP correction, a bad RTC across a
  # suspend) leaves elapsed time not worth handing a security decision to.
  readClocks = missingPassword: ''
    now=$(${pkgs.coreutils}/bin/date +%s)

    pw=$(${pkgs.coreutils}/bin/stat -c %Y ${passwordStamp} 2>/dev/null) || { ${missingPassword}; }
    sincePw=$(( now - pw ))
    [ "$sincePw" -ge 0 ] || { ${missingPassword}; }

    if fp=$(${pkgs.coreutils}/bin/stat -c %Y ${fprintStamp} 2>/dev/null); then
      sinceFp=$(( now - fp ))
      [ "$sinceFp" -ge 0 ] || sinceFp=-1
    else
      sinceFp=-1
    fi

    sinceUnlock=$sincePw
    if [ "$sinceFp" -ge 0 ] && [ "$sinceFp" -lt "$sinceUnlock" ]; then
      sinceUnlock=$sinceFp
    fi
  '';

  # Spawned by the polkit rule below. Prints "yes" while fingerprint auth is
  # permitted, "no" otherwise. Always exits 0: polkit.spawn turns a non-zero
  # exit into a JS exception, and an exception must not be the only thing
  # standing between a stale window and a granted fingerprint (the rule treats
  # one as "no" too, but this is not the place to lean on that).
  gate = pkgs.writeShellScript "fingerprint-gate" ''
    # Anything but a bare "yes" is a denial, and what follows says why: the
    # rule below puts that in the journal. On stdout because polkit.spawn
    # already reads it — logging from here would mean a second process inside
    # polkitd's blocking window, which this script is explicitly not to grow.
    deny() { echo "no: $1"; exit 0; }

    ${readClocks ''deny "no password authentication since boot"''}

    # No unlock of any kind for too long.
    [ "$sinceUnlock" -lt ${toString cfg.maxTimeSinceUnlock} ] ||
      deny "nothing has unlocked it in $(( sinceUnlock / 3600 ))h"

    # No password for too long *and* no fingerprint unlock recently enough to
    # extend it. A grace of 0 makes the password interval a hard cap.
    if [ "$sincePw" -ge ${toString cfg.maxTimeSincePassword} ]; then
      [ "$sinceFp" -ge 0 ] || deny "no password in $(( sincePw / 3600 ))h, and no fingerprint unlock to extend it"
      [ "$sinceFp" -lt ${toString cfg.fingerprintGrace} ] ||
        deny "no password in $(( sincePw / 3600 ))h, and the ${
          toString (cfg.fingerprintGrace / 3600)
        }h fingerprint grace lapsed $(( sinceFp / 3600 ))h ago"
    fi
    ${optionalString (cfg.failureLimit > 0) ''
      ${readFailures ''deny "failure counter unreadable"''}
      [ "$n" -lt ${toString cfg.failureLimit} ] || deny "$n consecutive failed matches"
    ''}

    echo yes
  '';

  # pam_exec target for a successful password authentication.
  #
  # It does *not* run as root for every service: the DMS lock screen is an
  # ordinary user process running its own PAM conversation, so its stack — the
  # one that matters most here — executes this as the user. Hence the group-writable,
  # setgid state directory. Anything running as that user could therefore forge
  # a stamp, which is inherent rather than a shortcut: the unlock signal itself
  # originates inside a process that user controls. It buys nothing against the
  # attacker this policy is for — someone holding a locked laptop, with no code
  # running as its owner.
  stampScript = pkgs.writeShellScript "fingerprint-policy-stamp" ''
    [ "''${PAM_TYPE:-}" = "auth" ] || exit 0

    # Group-writable so both root's stacks (sudo, login, greetd) and the
    # user's (dankshell) can refresh it; the group comes from the setgid
    # directory. World-readable because polkitd runs the gate as itself.
    ${pkgs.coreutils}/bin/install -m 0664 /dev/null ${passwordStamp}
    ${optionalString (cfg.failureLimit > 0) ''
      # Written, not truncated: to the gate an empty counter is a broken
      # invariant, and it fails closed on one.
      ${pkgs.coreutils}/bin/printf '0' > ${failures}.pam
      ${pkgs.coreutils}/bin/chmod 0664 ${failures}.pam
      ${pkgs.coreutils}/bin/mv -f ${failures}.pam ${failures}
    ''}
  '';

  # pam_exec target for the *session* stack of whatever opens the graphical
  # session: logging out drops every clock, so the next login is a password
  # one. Only session-opening services get this — a tty login closing its
  # session must not revoke the window under a running desktop.
  clearScript = pkgs.writeShellScript "fingerprint-policy-clear" ''
    [ "''${PAM_TYPE:-}" = "close_session" ] || exit 0
    ${optionalString (cfg.users != [ ]) ''
      # Only a *human* logging out counts. greetd runs its greeter through the
      # same PAM service as the session it starts, so tuigreet's own session
      # closing would otherwise land here — right after the password typed
      # into it had refreshed the clock, and wipe it.
      case "''${PAM_USER:-}" in
        ${concatMapStringsSep " | " (u: ''"${u}"'') cfg.users}) ;;
        *) exit 0 ;;
      esac
    ''}
    ${pkgs.coreutils}/bin/rm -f ${passwordStamp} ${fprintStamp} ${failures}
  '';

  # The same checks as the gate, phrased for a human. Silent when fingerprint
  # auth is available: there is nothing to say while the reader works.
  #
  # This used to be rendered on the lock screen itself, in a hyprlock `cmd[]`
  # label. DMS's lock screen has no equivalent slot — every lock-screen setting
  # it exposes is a show/hide toggle — so when the policy denies the sensor the
  # lock silently offers only the password field, and the reason has to be
  # asked for here. `-v` also reports the open case, with the tightest clock.
  status = pkgs.writeShellScriptBin "fingerprint-status" ''
    say() { echo "$1"; exit 0; }

    ${readClocks ''say "Password required — no unlock since boot"''}

    [ "$sinceUnlock" -lt ${toString cfg.maxTimeSinceUnlock} ] ||
      say "Password required — not unlocked in over ${toString (cfg.maxTimeSinceUnlock / 3600)}h"

    left=$(( ${toString cfg.maxTimeSincePassword} - sincePw ))
    if [ "$left" -le 0 ]; then
      [ "$sinceFp" -ge 0 ] && [ "$sinceFp" -lt ${toString cfg.fingerprintGrace} ] ||
        say "Password required — over ${
          toString (cfg.maxTimeSincePassword / 3600)
        }h since your password"
      # Riding the grace period: what is left is the grace, not the password
      # interval that already lapsed.
      left=$(( ${toString cfg.fingerprintGrace} - sinceFp ))
    fi
    ${optionalString (cfg.failureLimit > 0) ''
      ${readFailures ''say "Password required — too many failed fingerprint attempts"''}
      [ "$n" -lt ${toString cfg.failureLimit} ] ||
        say "Password required — too many failed fingerprint attempts"
    ''}

    idleLeft=$(( ${toString cfg.maxTimeSinceUnlock} - sinceUnlock ))
    [ "$idleLeft" -lt "$left" ] && left=$idleLeft

    [ "''${1:-}" = "-v" ] && echo "Fingerprint available for $(( left / 3600 ))h$(( left % 3600 / 60 ))m"
    exit 0
  '';

  # polkit only ever sees an attempt *start*, never how it ended, and counting
  # VerifyStart calls would be wrong: a resume issues one without anyone having
  # touched the sensor. The result comes from fprintd's VerifyStatus signal
  # instead, which it broadcasts and whose D-Bus policy does not restrict who
  # may receive it — so this needs no monitor privileges, just a match rule.
  # stdbuf matters: without it glib's stdio sits on the lines in the pipe.
  #
  # A `verify-no-match` alone is not a failed match: fprintd reports a
  # *cancelled* verify under the same name, and pam_fprintd cancels on its 30s
  # timeout — so an untouched lock screen, re-arming every 30s, used to spend
  # all five strikes in two and a half minutes. Only a no-match during an
  # attempt that saw `finger-present` counts. VerifyFingerSelected marks the
  # start of each attempt.
  monitor = pkgs.writeShellScript "fingerprint-failure-monitor" ''
    write() {
      ${pkgs.coreutils}/bin/printf '%s' "$1" > ${failures}.new
      ${pkgs.coreutils}/bin/chmod 0664 ${failures}.new
      ${pkgs.coreutils}/bin/mv -f ${failures}.new ${failures}
    }

    touched=0
    ${pkgs.coreutils}/bin/stdbuf -oL \
      ${pkgs.glib.bin}/bin/gdbus monitor --system --dest net.reactivated.Fprint |
      while IFS= read -r line; do
        case "$line" in
          *VerifyFingerSelected*)
            touched=0
            ;;
          *PropertiesChanged*"'finger-present': <true>"*)
            touched=1
            ;;
          *VerifyStatus*"'verify-no-match'"*)
            # Untouched: a timeout or a cancel, not a finger that failed.
            [ "$touched" = 1 ] || continue
            touched=0
            ${readFailures "n=0"}
            n=$(( n + 1 ))
            write "$n"
            echo "failed match $n/${toString cfg.failureLimit}" >&2
            ;;
          *VerifyStatus*"'verify-match'"*)
            # Any successful match, which includes a sudo one — close enough
            # to "the fingerprint unlocked it", and the permissive direction.
            ${pkgs.coreutils}/bin/install -m 0664 /dev/null ${fprintStamp}
            write 0
            ;;
        esac
      done
  '';

  # NixOS generates `auth sufficient pam_unix.so`, and `sufficient` returns
  # from the stack the moment it succeeds — anything appended after it never
  # runs on the one path we care about. Rewrite that one control so a
  # successful password falls through to the stamp and then to pam_permit,
  # while every failure still terminates the stack:
  #
  #   success          -> ok    (continue to the stamp)
  #   new_authtok_reqd -> done  (as `sufficient` did: return, do not stamp)
  #   anything else    -> die   (fail now, as falling through to pam_deny did)
  #
  # Orders are relative to pam_unix's own, per the warning on the `order`
  # option: the built-in values differ per service (sudo's stack is packed
  # tighter than dankshell's) and are explicitly not stable.
  stampService = service: {
    ${service}.rules.auth =
      let
        unixOrder = config.security.pam.services.${service}.rules.auth.unix.order;
      in
      {
        unix.control = mkForce "[success=ok new_authtok_reqd=done default=die]";
        fingerprint-policy-stamp = {
          order = unixOrder + 10;
          control = "optional";
          modulePath = "${pkgs.pam}/lib/security/pam_exec.so";
          args = [
            "quiet"
            "${stampScript}"
          ];
        };
        fingerprint-policy-permit = {
          order = unixOrder + 20;
          control = "sufficient";
          modulePath = "${pkgs.pam}/lib/security/pam_permit.so";
        };
      };
  };

  # After pam_unix on a service with NixOS' default stack. A service that
  # defines its whole stack itself (`useDefaultRules = false` — greetd since
  # 26.11, whose session is `include login`) has no pam_unix of its own, so the
  # hook goes after its last rule instead: after the included stack has run.
  clearOnLogout =
    service:
    let
      svc = config.security.pam.services.${service};
      others = filterAttrs (name: _: name != "fingerprint-policy-clear") svc.rules.session;
      lastOrder = foldl' max 0 (
        mapAttrsToList (_: rule: rule.order) (filterAttrs (_: r: r.enable) others)
      );
    in
    {
      ${service}.rules.session.fingerprint-policy-clear = {
        order = (if svc.useDefaultRules then svc.rules.session.unix.order else lastOrder) + 10;
        control = "optional";
        modulePath = "${pkgs.pam}/lib/security/pam_exec.so";
        args = [
          "quiet"
          "${clearScript}"
        ];
      };
    };
in
{
  options.dedsm.fingerprintPolicy = {
    enable = mkOption {
      description = ''
        Time and failure limits on fingerprint auth, enforced for every fprintd
        consumer at once. Modelled on the conditions Apple documents for Touch
        ID; see docs/login-flow.md for the mapping.
      '';
      type = with types; bool;
      default = false;
    };

    maxTimeSinceUnlock = mkOption {
      description = ''
        Seconds without *any* unlock — password or fingerprint — after which a
        password is required. Apple's equivalent is 48 hours.
      '';
      type = with types; ints.positive;
      default = 48 * 60 * 60;
    };

    maxTimeSincePassword = mkOption {
      description = ''
        Seconds since the last password authentication after which a password
        is required again, unless `fingerprintGrace` is still running.
        Apple's equivalent is 156 hours (six and a half days).
      '';
      type = with types; ints.positive;
      default = 156 * 60 * 60;
    };

    fingerprintGrace = mkOption {
      description = ''
        Once `maxTimeSincePassword` has lapsed, seconds after a *fingerprint*
        unlock during which the reader still works — so continued use extends
        itself, up to `maxTimeSinceUnlock`. Apple's equivalent is 4 hours.
        0 makes `maxTimeSincePassword` a hard cap.
      '';
      type = with types; ints.unsigned;
      default = 4 * 60 * 60;
    };

    failureLimit = mkOption {
      description = ''
        Consecutive failed matches after which fingerprint auth is withdrawn
        until the next password authentication. Apple's equivalent is 5.
        0 disables the counter, and the service that keeps it.
      '';
      type = with types; ints.unsigned;
      default = 5;
    };

    passwordServices = mkOption {
      description = ''
        PAM services whose successful password authentication refreshes the
        password clock. Each needs a `unix` rule in its auth stack, so NixOS'
        default rule stack. greetd is not listed because it has no stack of its
        own since 26.11: its auth is `substack login`, so a greeter login is
        stamped by `login`'s rules.
      '';
      type = with types; listOf str;
      default = [
        "dankshell"
        "sudo"
        "login"
      ];
    };

    sessionServices = mkOption {
      description = ''
        PAM services whose session *closing* clears every clock, so that a
        logout forces a password — Apple's "the user has logged out of their
        Mac account". Only whatever opens the desktop session belongs here: a
        tty login ending must not revoke the window under a running desktop.
      '';
      type = with types; listOf str;
      default = [ "greetd" ];
    };

    users = mkOption {
      description = ''
        Users whose PAM stacks run unprivileged and therefore need write
        access to the state — in practice, whoever runs the screen locker,
        since a locker authenticates as itself rather than as root. Without
        this their password unlock cannot refresh the clock, and the reader
        stays off (`fingerprint-status` says so).
      '';
      type = with types; listOf str;
      default = [ ];
    };
  };

  config = mkIf cfg.enable {
    assertions = [
      {
        assertion = config.services.fprintd.enable;
        message = "dedsm.fingerprintPolicy gates fprintd, which is not enabled.";
      }
      {
        assertion = config.security.polkit.enable;
        message = "dedsm.fingerprintPolicy is enforced by a polkit rule, and polkit is disabled.";
      }
    ]
    ++ map (service: {
      # Checked before the stack is rendered, which would otherwise fail on the
      # missing rule with "rules.auth.unix.order … has no value defined".
      assertion = config.security.pam.services.${service}.useDefaultRules;
      message = ''
        dedsm.fingerprintPolicy.passwordServices: `${service}` defines its own PAM
        rule stack (useDefaultRules = false), so it has no pam_unix rule to stamp
        after. List the service its auth stack includes or substacks instead.
      '';
    }) cfg.passwordServices
    ++ [
      {
        assertion = cfg.fingerprintGrace < cfg.maxTimeSinceUnlock;
        message = "dedsm.fingerprintPolicy.fingerprintGrace is longer than maxTimeSinceUnlock, which can never be reached.";
      }
    ];

    users.groups.${group} = { };
    users.users = genAttrs cfg.users (_: {
      extraGroups = [ group ];
    });

    # setgid, so a file written by the user's locker still lands in the shared
    # group and stays rewritable by root's stacks (and the other way round).
    systemd.tmpfiles.rules = [ "d ${stateDir} 2775 root ${group} -" ];

    # For asking why a password is being demanded: `fingerprint-status -v`.
    # See the note on `status` above for why the lock screen cannot show it.
    environment.systemPackages = [ status ];

    security.pam.services = mkMerge (
      map stampService cfg.passwordServices ++ map clearOnLogout cfg.sessionServices
    );

    # The gate. fprintd checks polkit on *every* invocation of a method that
    # needs a permission, and caches nothing for a NO. VerifyStart needs
    # `verify` — so this is re-evaluated on each attempt and on each resume,
    # including for a locker that has been up since before the clocks lapsed.
    #
    # `enroll` has to be denied alongside `verify`, and not because enrolling
    # matters here: Claim requires verify *or* enroll, and fprintd's check
    # returns on the first permission that authorizes. Deny only verify and a
    # locker's Claim falls through to enroll, whose default is auth_self_keep
    # — with ALLOW_USER_INTERACTION set, that pops an agent dialog underneath
    # the lock screen.
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if (action.id != "net.reactivated.fprint.device.verify" &&
            action.id != "net.reactivated.fprint.device.enroll")
          return polkit.Result.NOT_HANDLED;
        try {
          var verdict = polkit.spawn(["${gate}"]).trim();
          if (verdict == "yes")
            return polkit.Result.NOT_HANDLED; // fprintd's own defaults apply
          // Nothing else records a denial: pam_fprintd turns it into a bare
          // PAM_AUTHINFO_UNAVAIL and logs nothing, which looks exactly like a
          // reader that is broken rather than withheld. This line is what
          // tells those two apart after the fact.
          polkit.log("fingerprint-policy: denying " + action.id + ": " + verdict);
        } catch (e) {
          polkit.log("fingerprint-policy: gate failed, denying: " + e);
        }
        return polkit.Result.NO;
      });
    '';

    systemd.services.fingerprint-failure-monitor = mkIf (cfg.failureLimit > 0) {
      description = "Track fingerprint match results for dedsm.fingerprintPolicy";
      wantedBy = [ "multi-user.target" ];
      after = [ "dbus.service" ];
      # Nothing to reconcile on restart: the state is files in /run, and a
      # missed signal only ever fails open (the clocks still apply).
      serviceConfig = {
        ExecStart = "${monitor}";
        Restart = "always";
        RestartSec = 2;
        # Reads one bus, writes two files.
        CapabilityBoundingSet = "";
        LockPersonality = true;
        MemoryDenyWriteExecute = true;
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectControlGroups = true;
        ProtectHome = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        ProtectSystem = "strict";
        ReadWritePaths = [ stateDir ];
        RestrictAddressFamilies = "AF_UNIX";
        RestrictNamespaces = true;
        RestrictRealtime = true;
        SystemCallArchitectures = "native";
        SystemCallFilter = [ "@system-service" ];
      };
    };
  };
}
