# One line in ~/.claude/CLAUDE.md that has a session inside herdr load the
# herdr-core skill: its listing alone doesn't get a blank session to. The file
# is the user's own, so as with agent-harness's `@RTK.md` only that line is
# added, or removed once dedsm.herdr is off. See docs/herdr.md.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  line = lib.escapeShellArg "When `HC_TERMINAL_ID` is set, load the `herdr-core` skill at the start of the session.";
  grep = "${pkgs.gnugrep}/bin/grep";
  script = pkgs.writeShellScript "herdr-claude-md" ''
    f="$HOME/.claude/CLAUDE.md"
    if [ -L "$f" ]; then
      echo "herdr: $f is a symlink, not touching its herdr-core line" >&2
      exit 0
    fi
    ${
      if config.dedsm.herdr.enable then
        ''
          ${grep} -qxF ${line} "$f" 2>/dev/null && exit 0
          ${pkgs.coreutils}/bin/mkdir -p "$HOME/.claude"
          # Don't glue the line onto a last line that lacks its newline.
          if [ -s "$f" ] && [ -n "$(${pkgs.coreutils}/bin/tail -c1 "$f")" ]; then
            echo >> "$f"
          fi
          printf '%s\n' ${line} >> "$f"
        ''
      else
        ''
          ${grep} -qxF ${line} "$f" 2>/dev/null || exit 0
          ${grep} -vxF ${line} "$f" > "$f.tmp" || true
          ${pkgs.coreutils}/bin/mv "$f.tmp" "$f"
        ''
    }
  '';
in
{
  config = lib.mkIf config.dedsm.claude-code.enable {
    home.activation.herdrClaudeMd = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      $DRY_RUN_CMD ${script}
    '';
  };
}
