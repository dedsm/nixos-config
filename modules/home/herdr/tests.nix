# Checks of the herdr module's own scripts, run by `nix flake check` (checks.<system>.herdr-hook,
# see flake.nix): no herdr, no Claude Code and no terminal needed.
{ pkgs }:
let
  hook = pkgs.writeText "claude-herdr-session.sh" (
    import ./claude-session-hook.nix {
      jq = pkgs.lib.getExe pkgs.jq;
      core = pkgs.coreutils;
    }
  );
in
{
  # The resume hook against a recorded terminal: CLAUDE_HERDR_TTY names a file the hook writes
  # its OSC 7577 report to (instead of Claude's terminal). The report is decoded and its
  # argv compared; the MAC is recomputed, since herdr-core ignores a report that does not match.
  claudeHook =
    pkgs.runCommandLocal "herdr-claude-hook-tests"
      {
        nativeBuildInputs = [
          pkgs.coreutils
          pkgs.jq
        ];
      }
      ''
        sh=${pkgs.runtimeShell}
        tty=$TMPDIR/tty
        fail() { echo "FAIL: $*" >&2; exit 1; }

        # run VERB [VAR=value ...]: the hook with a session on stdin, its report left in $tty.
        run() {
          verb=$1; shift
          : > "$tty"
          printf '{"session_id":"abc-123","cwd":"/work/x","reason":"other"}' \
            | env -i PATH="$PATH" OSC7577_TOKEN=tok CLAUDE_CODE_ENTRYPOINT=cli \
                CLAUDE_PID=$$ CLAUDE_HERDR_TTY="$tty" "$@" "$sh" ${hook} "$verb"
        }

        # field NAME: the report's NAME=value field.
        field() { tr -d '\033' < "$tty" | sed 's/^\]7577;//; s/\\$//' | tr ':' '\n' | sed -n "s/^$1=//p"; }

        # argv: the report's argv, decoded, one word per line.
        argv() { field argv | tr ',' '\n' | while read -r w; do printf '%s' "$w" | base64 -d; echo; done; }

        want() { # want NAME EXPECTED-ARGV-WORDS...
          name=$1; shift
          got=$(argv | tr '\n' ' ')
          exp="$* "
          [ "$got" = "$exp" ] || fail "$name: argv '$got', wanted '$exp'"
        }

        run start
        want "no PINAX_DIR" claude --resume abc-123

        run start PINAX_DIR=
        want "empty PINAX_DIR" claude --resume abc-123

        run start PINAX_DIR=/scratch/store
        want "PINAX_DIR set" env PINAX_DIR=/scratch/store claude --resume abc-123

        # brain's variable is no longer carried: nothing installed reads it since the switch to Pinax
        run start BRAIN_DIR=/scratch/store
        want "BRAIN_DIR set" claude --resume abc-123

        # a path with a space or a colon-free odd character survives (it is base64)
        run start "PINAX_DIR=/scratch/my store"
        [ "$(argv | sed -n 2p)" = "PINAX_DIR=/scratch/my store" ] || fail "PINAX_DIR with a space"

        # the report is signed: SHA-256 of the body, ":" and the token
        run start PINAX_DIR=/scratch/store
        report=$(tr -d '\033' < "$tty" | sed 's/^\]7577;//; s/\\$//')
        body=''${report%:mac=*}
        mac=$(printf '%s:%s' "$body" tok | sha256sum | cut -c1-64)
        [ "''${report##*:mac=}" = "$mac" ] || fail "the MAC does not verify"
        [ "$(field cwd | base64 -d)" = /work/x ] || fail "cwd not reported"

        # the end of a session: a kill ("other") keeps the report, a quit withdraws it
        run end
        [ ! -s "$tty" ] || fail "an 'other' end must keep the report"
        : > "$tty"
        printf '{"session_id":"abc-123","reason":"prompt_input_exit"}' \
          | env -i PATH="$PATH" OSC7577_TOKEN=tok CLAUDE_CODE_ENTRYPOINT=cli CLAUDE_PID=$$ \
              CLAUDE_HERDR_TTY="$tty" PINAX_DIR=/scratch/store "$sh" ${hook} end
        [ "$(field clear)" = 1 ] || fail "a quit must clear the report"

        # silent without a token, in a non-interactive session, or for an unknown verb
        : > "$tty"
        printf '{"session_id":"abc-123"}' | env -i PATH="$PATH" CLAUDE_CODE_ENTRYPOINT=cli \
          CLAUDE_PID=$$ CLAUDE_HERDR_TTY="$tty" "$sh" ${hook} start
        [ ! -s "$tty" ] || fail "no token: nothing to report to"
        run start CLAUDE_CODE_ENTRYPOINT=sdk-cli
        [ ! -s "$tty" ] || fail "only interactive sessions report"
        run bogus
        [ ! -s "$tty" ] || fail "unknown verb"
        touch $out
      '';
}
