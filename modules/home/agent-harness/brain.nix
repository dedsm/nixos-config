# The `brain` plugin's build products: the CLI, the per-harness SessionStart
# health hooks and the notifier. Reference only since the switch to Pinax
# (docs/pinax.md): nothing installs them, and the one product still exposed is
# the CLI, as the flake's `packages.<system>.brain`, for reading a brain store
# beside Pinax. `tests`/`fastTests` are no flake checks any more; their docs
# tests pin docs/herdr.md to the brain space, which the switch removed, so they
# pass only at the last brain commit. The ~/brain commit hooks are not
# products of this file: `brain hooks --install` writes them (shims into the
# CLI). See docs/brain-skill.md.
{
  pkgs,
  # The editor `brain edit` falls back to: the user's configured Neovim (config,
  # plugins, LSP) when the host has one; a bare Neovim otherwise.
  nvim ? pkgs.neovim,
}:
let
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
  jq = "${pkgs.jq}/bin/jq";

  # git-crypt as the store uses it: the CLI bakes it in (and writes it into a
  # store's filter and textconv config), the tests run it, and the home
  # generation installs it. Patched: 0.8.0's `smudge` and `diff` print nothing
  # for a plaintext file shorter than git-crypt's 22-byte header (a
  # `.brain-version`, a short capture), which hid such a file's staged change
  # from the gate's hunks and from `git diff --quiet` (see the patch).
  gitCrypt = pkgs.git-crypt.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./git-crypt-short-files.patch ];
  });

  # The skill's source: SKILL.md (the mechanism), brain.py (the CLI),
  # templates/ (the canonical manual + store scaffold) and tests/. Only the
  # test checks below take it whole; what gets installed comes from the
  # per-file paths that follow.
  skillDir = ./skills/brain;

  # What the home generation installs from the skill: the CLI's only inputs
  # (brain.py and the canonical template) and SKILL.md. Each is its own store
  # path, so editing a test, a schema or a doc changes none of them: neither
  # the CLI nor the home generation rebuilds (SKILL.md, though, is copied into
  # the generation, so editing it rebuilds that, not the CLI).
  skillMd = builtins.path {
    name = "brain-SKILL.md";
    path = ./skills/brain/SKILL.md;
  };
  brainPy = builtins.path {
    name = "brain.py";
    path = ./skills/brain/brain.py;
  };
  templates = builtins.path {
    name = "brain-templates";
    path = ./skills/brain/templates;
  };

  # `brain` CLI — deterministic frontmatter tooling for the ~/brain store
  # (schema/check/reindex/query + the constrained writers new/set/done). Stdlib
  # Python only, so no dependency wiring; patchShebangs points it at the Nix
  # python3. This binary is the single source of truth for the store schema and
  # the commit gate (`brain hook pre-commit`); it must only ever change via this
  # repo.
  #
  # No test runs here: a system rebuild must not pay for the suite. The suite
  # is `checks.<system>.brain` (and the fast tier alone `brain-fast`, both in
  # flake.nix); this build only proves the binary parses and starts.
  #
  # Precompiled: brain.py is installed as a module (lib/brain/brain.py) with its
  # bytecode next to it, and bin/brain is a three-line launcher that runs it as
  # __main__. Python never caches the bytecode of a script it is given to run,
  # so a bin/brain holding the whole source compiled ~15k lines on every call
  # (about half a second): three times per commit, through the hooks. The
  # bytecode is checked against the source's hash, not its mtime (which the
  # store resets), so a stale one is never used.
  cli = pkgs.runCommandLocal "brain-cli" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    lib=$out/lib/brain
    install -Dm644 ${brainPy} $lib/brain.py
    # `brain sync` refreshes the store from the canonical template; bake in
    # where this build's template lives (BRAIN_TEMPLATE_DIR still overrides).
    substituteInPlace $lib/brain.py \
      --replace-fail '@brainTemplateDir@' '${templates}'
    # git, dstask and git-crypt are baked in too: an agent's hook has none of
    # the user's profile on PATH. BRAIN_GIT / BRAIN_DSTASK / BRAIN_GITCRYPT
    # still override, and a placeholder left unsubstituted counts as absent
    # (so PATH is used). git-crypt's path is the one `brain init` and
    # `brain encrypt --unlock`/`--repoint` write into the store's filter config.
    # nvim (the configured one, see the `nvim` argument) is what `brain edit`
    # falls back to when neither VISUAL nor EDITOR is set and none is on PATH.
    substituteInPlace $lib/brain.py \
      --replace-fail '@git@' '${pkgs.git}/bin/git' \
      --replace-fail '@dstask@' '${pkgs.dstask}/bin/dstask' \
      --replace-fail '@gitcrypt@' '${gitCrypt}/bin/git-crypt' \
      --replace-fail '@nvim@' '${nvim}/bin/nvim'
    # The commit-hook shims `brain hooks --install` writes exec this very
    # binary, so they always name the build that installed them.
    substituteInPlace $lib/brain.py --replace-fail '@self@' "$out/bin/brain"
    python3 -m compileall -q --invalidation-mode checked-hash $lib/brain.py
    # sys.path[0] is the launcher's own directory: point it at the module's,
    # so nothing else is importable from there.
    mkdir -p $out/bin
    cat > $out/bin/brain <<EOF
    #!${pkgs.python3}/bin/python3
    import runpy, sys
    sys.path[0] = "$lib"
    runpy.run_module("brain", run_name="__main__", alter_sys=True)
    EOF
    chmod 755 $out/bin/brain
    # Smoke check: it parses, imports and builds its argument parser.
    HOME=$TMPDIR $out/bin/brain --help >/dev/null
  '';

  # The brain space's herdr mods (skills/brain/herdr-mod; docs/brain-space.md): the view mod,
  # the opener and the capture dialogs, each folder assembled by tools/assemble.py with the shared
  # `common/` files and a `config.js` naming this build's CLI and editor by store path. Never
  # PATH: herdr's `exec` uses the person's environment, which may hold an older `brain` during
  # a rebuild. No STORE is baked in, so the mods work in the CLI's own store (BRAIN_DIR, else
  # ~/brain). The tests and render snapshots stay in the source tree: they change none of this.
  herdrModSrc = builtins.path {
    name = "brain-herdr-mod-src";
    path = ./skills/brain/herdr-mod;
    filter =
      path: type:
      !(builtins.elem (baseNameOf path) [
        "tests"
        "__pycache__"
      ]);
  };
  herdrMod = pkgs.runCommandLocal "brain-herdr-mods" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    python3 ${herdrModSrc}/tools/assemble.py --all \
      --brain ${cli}/bin/brain --nvim ${nvim}/bin/nvim --out $out
  '';

  # What `herdrMod` must be, whatever assemble.py does: every config.js has its tokens
  # replaced and names store paths, every folder holds the shared files and its own, and
  # no folder can be mistaken for a store-shipped mod (`brain-store-*`, which the herdr
  # module never installs or removes). Part of `tests`.
  herdrModTests =
    pkgs.runCommandLocal "brain-herdr-mod-tests"
      {
        nativeBuildInputs = [ pkgs.gnugrep ];
      }
      ''
        src=${herdrModSrc}
        fail() { echo "herdr mods: $*" >&2; exit 1; }
        mods=0
        for dir in ${herdrMod}/*/; do
          name=$(basename "$dir"); mods=$((mods + 1))
          [ -d "$src/$name" ] || fail "$name is not a mod of the source tree"
          case "$name" in brain-store-*) fail "$name looks like a store-shipped mod" ;; esac
          [ -f "$dir/main.js" ] && [ -f "$dir/mod.json" ] || fail "$name lacks main.js or mod.json"
          for f in "$src"/common/*; do
            case "$f" in */config.js.in) continue ;; esac
            [ -f "$dir/$(basename "$f")" ] || fail "$name lacks the shared $(basename "$f")"
          done
          cfg=$dir/config.js
          [ -f "$cfg" ] || fail "$name has no config.js"
          ! grep -q '@' "$cfg" || fail "$name/config.js keeps a @token@"
          grep -q '^export const BRAIN = \["/nix/store/[^"]*/bin/brain"\];$' "$cfg"             || fail "$name/config.js does not name the nix-store brain"
          grep -q '^export const STORE = null;$' "$cfg" || fail "$name/config.js bakes in a store"
          grep -q '^export const NVIM = "/nix/store/[^"]*/bin/nvim";$' "$cfg"             || fail "$name/config.js does not name the nix-store nvim"
        done
        # every mod of the source tree is built, and the four the design lists are there
        for d in "$src"/*/; do
          name=$(basename "$d")
          [ -f "$d/main.js" ] || continue
          [ -d ${herdrMod}/$name ] || fail "$name was not built"
        done
        for want in brain brain-open brain-capture brain-undo brain-session; do
          [ -d ${herdrMod}/$want ] || fail "mod $want is missing"
        done
        [ "$mods" -ge 5 ] || fail "only $mods mods built"
        touch $out
      '';

  # What the agent should do about `brain health --hook`'s output. Shared by
  # both harnesses' SessionStart hooks; only the skill's invocation differs. The
  # CLI owns every token, its class and its remedy (see `brain health --json`):
  # nothing here knows one. (The other half of each hook, `brain where --hook`,
  # is plain text the CLI writes itself — nothing harness-specific lives in it.)
  healthContext =
    syncHint:
    ''"brain store health (lines below come from `brain health --hook`):\n" + $m + "\nOffer the remedy of a store issue once in your first reply (a sync issue: offer ${syncHint}), even if the user asked about something else. If they decline or ignore it, drop it for the rest of the session - never nag twice. A `store:` line only names the store this session works in; it is not an issue and has no remedy. The Workload line is information: mention it only if the user asks about their work."'';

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
      # SKIP_BRAIN_HOOK in the environment (any value): say nothing.
      [ -z "''${SKIP_BRAIN_HOOK+x}" ] || exit 0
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
      [ -z "''${SKIP_BRAIN_HOOK+x}" ] || { echo '{}'; exit 0; }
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
      # SKIP_BRAIN_HOOK (even empty): both hooks silent, even where health would fail.
      got=$(echo '{}' | SKIP_BRAIN_HOOK=1 ${mkClaudeHealthHook crash})
      [ -z "$got" ] || { echo "skip: claude hook output: $got"; exit 1; }
      got=$(echo '{}' | SKIP_BRAIN_HOOK= ${mkAntigravityHealthHook crash})
      [ "$got" = '{}' ] || { echo "skip: antigravity hook output: $got"; exit 1; }
      touch $out
    '';

  # The wrapper the notification timer runs. It holds no logic: `brain notify
  # --claim` decides whether a slot is due (the store's days and time; see
  # `brain notify --status`), `brain health --notify` says what there is (and
  # applies the repeat policy), and every failure is said, never silent. `send`
  # is a command taking the message as its one argument, so a test can pass a
  # recorder. Health's exit-code contract: 0 clean, 1 with text = tokens to
  # send, anything else (2, or 1 with no text) = health itself broke.
  mkHealthNotify =
    { brain, send }:
    pkgs.writeShellScript "brain-health-notify" ''
      ${brain} notify --claim; rc=$?
      [ "$rc" = 3 ] && exit 0
      if [ "$rc" != 0 ]; then
        ${send} "brain notify failed — run: brain notify --status"
        exit 0
      fi
      out=$(${brain} health --notify 2>&1); hrc=$?
      [ "$hrc" = 0 ] && exit 0
      if [ "$hrc" = 1 ] && [ -n "$out" ]; then
        ${send} "$out"
      else
        ${send} "brain health failed — run: brain health"
      fi
      exit 0
    '';

  # The platform's sender; the notification's title is "brain".
  notifySend = pkgs.writeShellScript "brain-notify-send" (
    if isDarwin then
      ''"$HOME/Applications/CLINotify.app/Contents/MacOS/cli-notify" --title brain --message "$1"''
    else
      ''${pkgs.libnotify}/bin/notify-send -a brain brain "$1"''
  );

  # The notify wrapper against a fake `brain` (claim and health exit codes
  # chosen per case) and a sender that records its message: each failure path
  # must reach the sender, a quiet one must not. Part of `tests`.
  notifyTests =
    let
      fake =
        name: claim: health:
        pkgs.writeShellScript "fake-brain-${name}" ''
          case "$1" in
            notify) exit ${toString claim} ;;
            health) ${health} ;;
          esac
        '';
      recorder = pkgs.writeShellScript "record" ''printf '%s\n' "$1" >> "$SENT"'';
      wrapper =
        name: claim: health:
        mkHealthNotify {
          brain = fake name claim health;
          send = recorder;
        };
    in
    pkgs.runCommandLocal "brain-notify-tests" { } ''
      export SENT=$TMPDIR/sent
      # case_ NAME WRAPPER WANT: the wrapper exits 0 and sent exactly WANT (empty = nothing).
      case_() {
        : > "$SENT"
        "$2" || { echo "$1: wrapper exited non-zero"; exit 1; }
        got=$(cat "$SENT")
        [ "$got" = "$3" ] || { echo "$1: sent '$got', wanted '$3'"; exit 1; }
      }
      case_ not-due ${wrapper "notdue" 3 "echo unused; exit 1"} ""
      case_ claim-error ${wrapper "claimerr" 1 "exit 0"} "brain notify failed — run: brain notify --status"
      case_ claim-unexpected ${wrapper "claimodd" 2 "exit 0"} "brain notify failed — run: brain notify --status"
      case_ clean ${wrapper "clean" 0 "exit 0"} ""
      case_ tokens ${wrapper "tokens" 0 "echo '1 overdue'; exit 1"} "1 overdue"
      case_ health-crash ${
        wrapper "crash" 0 "echo boom >&2; exit 2"
      } "brain health failed — run: brain health"
      case_ health-tokenless ${wrapper "tokenless" 0 "exit 1"} "brain health failed — run: brain health"
      touch $out
    '';

  # The test suite, run by the parallel runner (tests/prun.py) on every core
  # the builder grants: `nix build .#checks.<system>.brain` (flake.nix) runs
  # every test, fast and slow; `.#checks.<system>.brain-fast` only the fast
  # tier (no git, no dstask, no git-crypt, no gnupg: the fixture stubs them
  # out). The slow tier drives real git history, the real dstask against a
  # temp DSTASK_GIT_REPO, and (from the encryption work on) git-crypt and
  # gnupg. All of it runs in the sandbox with HOME=$TMPDIR, no system git
  # config and a git identity of its own; each test also builds its own
  # isolated environment (tests/fixture.py). GNUPGHOME stays short because
  # gpg-agent's socket path must fit sun_path (104 bytes on macOS): the GPG
  # test fails, never skips, when the agent cannot start. Nothing here is a
  # dependency of the CLI: a red check never blocks a rebuild, so run it
  # before committing (docs/brain-skill.md, "Writing tests").
  mkTests =
    name: runnerArgs:
    pkgs.runCommandLocal name
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.git
          pkgs.dstask
          gitCrypt
          pkgs.gnupg
        ];
      }
      ''
        export HOME=$TMPDIR GIT_CONFIG_NOSYSTEM=1 PYTHONDONTWRITEBYTECODE=1
        # The sandbox has no /usr/share/zoneinfo: without the tz database a
        # zone named in TZ (the DST tests' Europe/Amsterdam) silently reads as
        # UTC. glibc looks in TZDIR; macOS reads its own /usr/share/zoneinfo.
        export TZDIR=${pkgs.tzdata}/share/zoneinfo
        export GIT_AUTHOR_NAME=brain-test GIT_AUTHOR_EMAIL=brain-test@example.invalid
        export GIT_COMMITTER_NAME=brain-test GIT_COMMITTER_EMAIL=brain-test@example.invalid
        git config --global user.name brain-test
        git config --global user.email brain-test@example.invalid
        export GNUPGHOME=$(mktemp -d "$TMPDIR/g.XXXXXX")
        cp -R ${skillDir} src
        chmod -R u+w src
        # The docs tests (the doc names every config key; the placeholder scan)
        # read docs/brain-skill.md, docs/brain-space.md (the mod's rule scan
        # covers it too) and docs/herdr.md, which live outside the skill
        # directory.
        mkdir docs
        cp ${../../../docs/brain-skill.md} docs/brain-skill.md
        cp ${../../../docs/brain-space.md} docs/brain-space.md
        cp ${../../../docs/herdr.md} docs/herdr.md
        export BRAIN_DOCS_DIR=$PWD/docs
        cd src
        python3 tests/prun.py -j "''${NIX_BUILD_CORES:-1}" --times none ${runnerArgs}
        # The SessionStart hooks' and the notify wrapper's own tests (built above;
        # a failure fails this check).
        test -e ${hookTests}
        test -e ${notifyTests}
        test -e ${herdrModTests}
        touch $out
      '';
  tests = mkTests "brain-tests" "";
  fastTests = mkTests "brain-tests-fast" "--fast";
in
{
  inherit
    skillMd
    templates
    cli
    gitCrypt
    tests
    fastTests
    hookTests
    notifyTests
    herdrMod
    herdrModTests
    ;

  # Claude Code SessionStart hook: surface `brain health --hook` — deterministic
  # text: a leading `store: <path>` line when the run's store is not the default
  # one (v21; it names the store, it is not an issue), a line per store issue
  # with its remedy, one Workload line, and the PERSONAL.md pointer (the tokens
  # are in `brain health --json`) — at the start of every session. No model in
  # the loop, silent when the default store is clean or absent (so output no
  # longer by itself means an issue), and fail-open (always exits 0) so a broken
  # store can't block a session; a crashed `brain health` is said, never silent
  # (`healthRun`).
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

  # The notifier: the timer fires every 15 minutes and the store decides
  # (`brain notify --claim`, see mkHealthNotify), so the schedule needs no rebuild.
  healthNotify = mkHealthNotify {
    brain = "${cli}/bin/brain";
    send = notifySend;
  };
}
