# The `brain` plugin's build products: the CLI, the per-harness SessionStart
# health hooks and the weekly notifier. Imported by ./default.nix, which installs
# them. The ~/brain commit hooks are not products of this file: `brain hooks
# --install` writes them (shims into the CLI). See docs/brain-skill.md.
{ pkgs }:
let
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
  jq = "${pkgs.jq}/bin/jq";

  # The skill's source: SKILL.md (the mechanism), brain.py (the CLI) and
  # templates/ (the canonical manual + store scaffold).
  skillDir = ./skills/brain;

  # `brain` CLI — deterministic frontmatter tooling for the ~/brain store
  # (schema/check/reindex/query + the constrained writers new/set/done). Stdlib
  # Python only, so no dependency wiring; patchShebangs points it at the Nix
  # python3. This binary is the single source of truth for the store schema and
  # the commit gate (`brain hook pre-commit`); it must only ever change via this
  # repo.
  #
  # The fast tests (tests/test_fast_*.py: no git, no dstask, no git-crypt, which
  # the fixture also stubs out on a dev machine) run first, so a red fast test
  # fails the rebuild. The slow tier is `tests` below.
  cli = pkgs.runCommandLocal "brain-cli" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    cp -R ${skillDir} src
    chmod -R u+w src
    (cd src && HOME=$TMPDIR PYTHONDONTWRITEBYTECODE=1 \
      python3 -m unittest discover -s tests -p 'test_fast_*.py')
    install -Dm755 ${skillDir}/brain.py $out/bin/brain
    # `brain sync` refreshes the store from the canonical template; bake in
    # where this build's template lives (BRAIN_TEMPLATE_DIR still overrides).
    substituteInPlace $out/bin/brain \
      --replace-fail '@brainTemplateDir@' '${skillDir}/templates'
    # git and dstask are baked in too: an agent's hook has none of the user's
    # profile on PATH. BRAIN_GIT / BRAIN_DSTASK still override, and a
    # placeholder left unsubstituted counts as absent (so PATH is used).
    substituteInPlace $out/bin/brain \
      --replace-fail '@git@' '${pkgs.git}/bin/git' \
      --replace-fail '@dstask@' '${pkgs.dstask}/bin/dstask'
    # The commit-hook shims `brain hooks --install` writes exec this very
    # binary, so they always name the build that installed them.
    substituteInPlace $out/bin/brain --replace-fail '@self@' "$out/bin/brain"
    patchShebangs $out/bin/brain
  '';

  # What the agent should do about `brain health --hook`'s output. Shared by
  # both harnesses' SessionStart hooks; only the skill's invocation differs. The
  # CLI owns every token, its class and its remedy (see `brain health --json`):
  # nothing here knows one. (The other half of each hook, `brain where --hook`,
  # is plain text the CLI writes itself — nothing harness-specific lives in it.)
  healthContext =
    syncHint:
    ''"~/brain store health (lines below come from `brain health --hook`):\n" + $m + "\nOffer the remedy of a store issue once in your first reply (a sync issue: offer ${syncHint}), even if the user asked about something else. If they decline or ignore it, drop it for the rest of the session - never nag twice. The Workload line is information: mention it only if the user asks about their work."'';

  # `brain health --hook`, run the way both SessionStart hooks run it. Exit 2 is
  # the CLI's "internal error" (nothing on stdout), so a crash is not mistaken
  # for a clean store: it, or a token exit with no text, becomes one line the
  # session is shown. The hook itself still exits 0 (fail-open for the session).
  healthRun = brain: ''
    out=$(${brain} health --hook 2>/dev/null); hrc=$?
    if [ "$hrc" -ge 2 ] || { [ "$hrc" -eq 1 ] && [ -z "$out" ]; }; then
      out='brain health failed — run: brain health'
    fi
  '';

  # The two SessionStart hooks, as functions of the `brain` binary they run so
  # `hookTests` can drive them with a fake one. The installed hooks (below) pass
  # the CLI built here.
  mkClaudeHealthHook =
    brain:
    pkgs.writeShellScript "claude-brain-health" ''
      input=
      [ -t 0 ] || input=$(cat 2>/dev/null) || true
      dir=$(printf '%s' "$input" | ${jq} -r '.cwd // empty' 2>/dev/null) || true
      sid=$(printf '%s' "$input" | ${jq} -r '.session_id // empty' 2>/dev/null) || true
      [ -n "$dir" ] || dir=$PWD
      ${healthRun brain}
      ws=$(${brain} where --hook --dir "$dir" ''${sid:+--session "claude-code:$sid"} 2>/dev/null) || true
      if [ -n "$out$ws" ]; then
        ${jq} -n --arg m "$out" --arg w "$ws" '
          ([ (if $m != "" then (${healthContext "/brain --sync"}) else empty end),
             (if $w != "" then $w else empty end) ] | join("\n\n")) as $ctx
          | ($m | split("\n") | map(select(startswith("Brain owner") | not)) | join("\n")) as $news
          | (if $news != "" then { systemMessage: ("brain health: " + $news) } else {} end)
          + { hookSpecificOutput: { hookEventName: "SessionStart", additionalContext: $ctx } }'
      fi
      exit 0
    '';

  mkAntigravityHealthHook =
    brain:
    pkgs.writeShellScript "antigravity-brain-health" ''
      input=
      [ -t 0 ] || input=$(cat 2>/dev/null) || true
      dir=$(printf '%s' "$input" | ${jq} -r '.cwd // .workspaceRoot // .workspace_root // .workspacePath // empty' 2>/dev/null) || true
      sid=$(printf '%s' "$input" | ${jq} -r '.sessionId // .session_id // .conversationId // .conversation_id // empty' 2>/dev/null) || true
      [ -n "$dir" ] || dir=$PWD
      ${healthRun brain}
      ws=$(${brain} where --hook --dir "$dir" ''${sid:+--session "antigravity:$sid"} 2>/dev/null) || true
      if [ -n "$out$ws" ]; then
        ${jq} -n --arg m "$out" --arg w "$ws" '{ injectSteps: (
          [ (if $m != "" then (${healthContext "to run the brain skill with --sync"}) else empty end),
            (if $w != "" then $w else empty end) ]
          | map({ systemMessage: { systemMessage: . } })) }'
      else
        echo '{}'
      fi
      exit 0
    '';

  # Both hooks against a fake `brain` whose `health --hook` crashes (exit 2),
  # exits 1 with no text, or is clean: a broken run must reach the session as
  # the failure line, never as silence. Part of `tests` (the flake check).
  fakeBrain =
    name: health:
    pkgs.writeShellScript "fake-brain-${name}" ''
      [ "$1" = health ] || exit 0
      ${health}
    '';
  hookTests =
    let
      crash = fakeBrain "crash" "echo boom >&2; exit 2";
      tokenless = fakeBrain "tokenless" "exit 1";
      clean = fakeBrain "clean" "exit 0";
    in
    pkgs.runCommandLocal "brain-hook-tests" { nativeBuildInputs = [ pkgs.jq ]; } ''
      fail='brain health failed — run: brain health'
      # failed NAME CLAUDE-HOOK ANTIGRAVITY-HOOK: both hooks exit 0 and carry the line.
      failed() {
        got=$(echo '{}' | "$2") || { echo "$1: claude hook exited non-zero"; exit 1; }
        printf '%s' "$got" | jq -e --arg f "$fail" \
          '(.systemMessage | contains($f)) and (.hookSpecificOutput.additionalContext | contains($f))' \
          >/dev/null || { echo "$1: claude hook output: $got"; exit 1; }
        got=$(echo '{}' | "$3") || { echo "$1: antigravity hook exited non-zero"; exit 1; }
        printf '%s' "$got" | jq -e --arg f "$fail" \
          '.injectSteps[0].systemMessage.systemMessage | contains($f)' \
          >/dev/null || { echo "$1: antigravity hook output: $got"; exit 1; }
      }
      failed crash ${mkClaudeHealthHook crash} ${mkAntigravityHealthHook crash}
      failed tokenless ${mkClaudeHealthHook tokenless} ${mkAntigravityHealthHook tokenless}
      # Clean: silent in Claude Code, `{}` in Antigravity.
      got=$(echo '{}' | ${mkClaudeHealthHook clean})
      [ -z "$got" ] || { echo "clean: claude hook output: $got"; exit 1; }
      got=$(echo '{}' | ${mkAntigravityHealthHook clean})
      [ "$got" = '{}' ] || { echo "clean: antigravity hook output: $got"; exit 1; }
      touch $out
    '';

  # Every test, fast and slow: `nix build .#checks.<system>.brain` (flake.nix).
  # The slow tier drives real git history, the real dstask against a temp
  # DSTASK_GIT_REPO, and (from the encryption work on) git-crypt and gnupg. All
  # of it runs in the sandbox with HOME=$TMPDIR, no system git config and a git
  # identity of its own; each test also builds its own isolated environment
  # (tests/fixture.py). GNUPGHOME stays short because gpg-agent's socket path
  # must fit sun_path (104 bytes on macOS): the GPG test fails, never skips,
  # when the agent cannot start.
  tests =
    pkgs.runCommandLocal "brain-tests"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.git
          pkgs.dstask
          pkgs.git-crypt
          pkgs.gnupg
        ];
      }
      ''
        export HOME=$TMPDIR GIT_CONFIG_NOSYSTEM=1 PYTHONDONTWRITEBYTECODE=1
        export GIT_AUTHOR_NAME=brain-test GIT_AUTHOR_EMAIL=brain-test@example.invalid
        export GIT_COMMITTER_NAME=brain-test GIT_COMMITTER_EMAIL=brain-test@example.invalid
        git config --global user.name brain-test
        git config --global user.email brain-test@example.invalid
        export GNUPGHOME=$(mktemp -d "$TMPDIR/g.XXXXXX")
        cp -R ${skillDir} src
        chmod -R u+w src
        # The docs tests (the doc names every config key; the placeholder scan)
        # read docs/brain-skill.md, which lives outside the skill directory.
        mkdir docs
        cp ${../../../docs/brain-skill.md} docs/brain-skill.md
        export BRAIN_DOCS_DIR=$PWD/docs
        cd src
        python3 -m unittest discover -s tests -p 'test_*.py' -v
        # The SessionStart hooks' own test (built above; a failure fails this check).
        test -e ${hookTests}
        touch $out
      '';
in
{
  inherit
    skillDir
    cli
    tests
    hookTests
    ;

  # Claude Code SessionStart hook: surface `brain health --hook` — deterministic
  # text: a line per store issue with its remedy, one Workload line, and the
  # PERSONAL.md pointer (the tokens are in `brain health --json`) — at the start
  # of every session. No model in the loop, silent when the store is clean or
  # absent, and fail-open (always exits 0) so a broken store can't block a
  # session; a crashed `brain health` is said, never silent (`healthRun`).
  #
  # The output is JSON rather than plain text because the two audiences need
  # different channels: a SessionStart hook's plain stdout is only added to
  # Claude's *context*, so the user never sees the flag until Claude's first
  # reply. `systemMessage` is rendered to the user directly, while
  # `hookSpecificOutput.additionalContext` carries the context injection — so
  # the flag lands in both places from one run. `brain health --hook`'s text is
  # arbitrary text, so jq builds the object rather than string interpolation.
  # The user-facing message leaves out the PERSONAL.md pointer: that line is for
  # the agent.
  #
  # Since v17 the hook also tells the session which brain page its workspace
  # belongs to (`brain where --hook`): the hook input's `cwd` is resolved to a
  # repo identity shared by every worktree and machine, and `session_id` is
  # passed along as `claude-code:<id>` so the session can be filed later. That
  # text goes to the context only — it is instructions for the agent, not news
  # for the user. The script keeps its name: the claude-code module's settings
  # merge keys on its path.
  claudeHealthHook = mkClaudeHealthHook "${cli}/bin/brain";

  # The same for Antigravity, whose SessionStart contract is a JSON object on
  # stdout (`{}` when there is nothing to say) with the text as a step to
  # inject. Same fail-open, always-exit-0 behaviour. What its hook input
  # carries is not documented here, so the directory and session id are read
  # from the likely fields and the directory falls back to the hook's own
  # working directory (UNVERIFIED — see docs/agent-harness.md).
  antigravityHealthHook = mkAntigravityHealthHook "${cli}/bin/brain";

  # The weekly ambient check: health's whole reason to exist is that pull-only
  # signals were never seen when no session happened. Exit-code contract:
  # `brain health --notify` is silent+0 when clean, prints every token (workload
  # first, counts only for anything sensitive) and exits 1 on any breach.
  healthNotify = pkgs.writeShellScript "brain-health-notify" ''
    out=$(${cli}/bin/brain health --notify 2>/dev/null) && exit 0
    [ -n "$out" ] || exit 0
    ${
      if isDarwin then
        ''"$HOME/Applications/CLINotify.app/Contents/MacOS/cli-notify" --title "brain health" --message "$out"''
      else
        ''${pkgs.libnotify}/bin/notify-send -a brain "brain health" "$out"''
    }
  '';
}
