# The Claude Code hook that reports a session's resume command to herdr-core (OSC 7577, the
# Program Resume Protocol): `start` (SessionStart) or `end` (SessionEnd), with the hook's JSON
# on stdin. Fail-open and silent: it never blocks a session. A function of the two tools it
# calls, so ./tests.nix can run it against a recorded terminal. See docs/herdr.md.
#
# `jq` is the jq executable's path; `core` is coreutils, for base64 and sha256sum on both
# platforms.
{ jq, core }:
''
  #!/bin/sh
  # No token, no resume support in this terminal: nothing to report to.
  [ -n "''${OSC7577_TOKEN:-}" ] || exit 0
  input=$(cat) || exit 0
  session=$(printf '%s' "$input" | ${jq} -r '.session_id // empty' 2>/dev/null)
  [ -n "$session" ] || exit 0
  # Interactive sessions only (`claude -p` and the SDK set another).
  [ "''${CLAUDE_CODE_ENTRYPOINT:-}" = cli ] || exit 0

  # The owner of the report is Claude itself. A Claude that another one
  # started from its Bash tool reports too: herdr-core prefers the ancestor.
  claude=''${CLAUDE_PID:-}
  if [ -z "$claude" ]; then
    pid=$PPID
    for _ in 1 2 3 4; do
      case "$(ps -o comm= -p "$pid" 2>/dev/null)" in *claude*) claude=$pid; break ;; esac
      pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
      [ -n "$pid" ] || break
    done
  fi
  [ -n "$claude" ] || exit 0

  # A hook has no controlling terminal, so write to Claude's own: what goes
  # there reaches herdr-core's pty as output of the program. (CLAUDE_HERDR_TTY
  # names a file to write to instead: the tests' recorded terminal.)
  if [ -n "''${CLAUDE_HERDR_TTY:-}" ]; then
    tty=$CLAUDE_HERDR_TTY
  else
    tty=$(ps -o tty= -p "$claude" 2>/dev/null | tr -d ' ')
    case "$tty" in pts/* | tty*) tty=/dev/$tty ;; *) exit 0 ;; esac
  fi
  [ -w "$tty" ] || exit 0

  b64() { printf '%s' "$1" | ${core}/bin/base64 -w0; }

  body="pid=$claude:time=$(${core}/bin/date +%s)"
  case "''${1:-}" in
    start)
      argv="$(b64 claude),$(b64 --resume),$(b64 "$session")"
      # A session working in another brain store (BRAIN_DIR, set by the brain space) must
      # come back in it: a restored `claude` would otherwise start in the default store.
      [ -z "''${BRAIN_DIR:-}" ] || argv="$(b64 env),$(b64 "BRAIN_DIR=$BRAIN_DIR"),$argv"
      body="$body:argv=$argv"
      cwd=$(printf '%s' "$input" | ${jq} -r '.cwd // empty' 2>/dev/null)
      [ -z "$cwd" ] || body="$body:cwd=$(b64 "$cwd")"
      ;;
    end)
      # A kill (SIGHUP or SIGTERM as the session or the holder ends) ends a
      # session with reason "other": keep the report, it is what brings the
      # session back. Any other reason is a quit (/exit, ctrl-d, logout) or a
      # switch (/clear, /resume, which report the next session themselves).
      [ "$(printf '%s' "$input" | ${jq} -r '.reason // empty')" = other ] && exit 0
      body="$body:clear=1"
      ;;
    *) exit 0 ;;
  esac

  # SHA-256 of the body, ":" and the token, token on stdin of a builtin
  # printf so it never shows in a process list.
  mac=$(printf '%s:%s' "$body" "$OSC7577_TOKEN" | ${core}/bin/sha256sum | cut -c1-64)
  printf '\033]7577;%s:mac=%s\033\\' "$body" "$mac" > "$tty" 2>/dev/null
  exit 0
''
