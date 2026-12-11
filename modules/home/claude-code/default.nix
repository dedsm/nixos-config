{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.dedsm.claude-code;
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;

  # Claude Code package, pinned to an exact release.
  #
  # `claude-code` moves fast enough that whatever `pkgs.unstable` happens to
  # carry isn't reliable, so we pin. The pin is upstream's *own* release
  # manifest, stored verbatim as manifest.zst.json and fed back through the
  # package's `manifest` argument — nixpkgs derives the version, the download
  # URL and the per-platform checksum from it, exactly as it does for its
  # vendored copy. Overriding `src`/`version` by hand instead would re-state
  # upstream's URL scheme and artifact layout here, which is precisely how this
  # drifted before: upstream moved to zstd-compressed artifacts on a new host,
  # and the hand-rolled src kept fetching a raw binary that no longer unpacked.
  #
  # Bump with `scripts/update-packages.sh claude-code`, which runs
  # scripts/updaters/update-claude-code.sh to refetch the manifest.
  # unfree (lib/pkgs.nix)
  claudeCodePkg = pkgs.unstable.claude-code.override {
    manifest = lib.importJSON ./manifest.zst.json;
  };

  # Nix store paths for commands used only in this file
  jq = "${pkgs.jq}/bin/jq";
  mv = "${pkgs.coreutils}/bin/mv";
  cp = "${pkgs.coreutils}/bin/cp";
  mkdir = "${pkgs.coreutils}/bin/mkdir";

  # Import script modules
  claudeIcon = import ./icon.nix { inherit pkgs; };
  iconPath = if isDarwin then claudeIcon.pngPath else claudeIcon.svgPath;

  fileSuggestionScript = import ./file-suggestion.nix { inherit pkgs; };
  notifyScriptDefault = import ./notify.nix { inherit pkgs isDarwin iconPath; };
  dismissScriptDefault = import ./dismiss.nix { inherit pkgs isDarwin; };
  statusLineScript = import ./statusline.nix { inherit pkgs; };

  # Hook entries contributed by the shared agent-harness plugins. This module
  # stays the only writer of settings.json, so it splices them in itself.
  agentHarness = import ../agent-harness/lib.nix { inherit lib pkgs config; };

  inherit (cfg) notifyScript dismissScript;

  extraOwnedHooks = builtins.removeAttrs cfg.extraHooks [ "SessionStart" ];
  # The events this module owns itself, which `extraHooks` must leave alone.
  ownHookEvents = [
    "Stop"
    "PreToolUse"
    "PostToolUse"
    "Notification"
    "UserPromptSubmit"
  ];

  # === Managed Settings ===
  managedSettings = {
    fileSuggestion = {
      type = "command";
      command = "~/.local/bin/claude-file-suggestion.sh";
    };
    hooks = {
      Stop = [ ];

      # Owned by the agent-harness module (the rtk rewrite hook, when its
      # `agent-harness.rtk.claude-code` flag is on). An empty list when off,
      # which clears the entry: see the note on Notification below.
      PreToolUse = agentHarness.claudeCode.preToolUse;
      # Likewise, from `agent-harness.rtk-posthook.claude-code`. Owned outright
      # like the keys below, so an entry something else adds here is replaced.
      PostToolUse = agentHarness.claudeCode.postToolUse;

      # Desktop notification on permission prompts, idle and completion.
      # Herdr (herdr-desktop) draws its own toasts inside its window but sends
      # nothing to the system, so these are the only desktop notifications.
      Notification = [
        {
          hooks = [
            {
              type = "command";
              command = "~/.local/bin/claude-notify.sh";
            }
          ];
        }
      ];

      # Dismisses the notification above once the prompt is answered.
      UserPromptSubmit = [
        {
          matcher = "*";
          hooks = [
            {
              type = "command";
              command = "~/.local/bin/claude-dismiss-notification.sh";
            }
          ];
        }
      ];

      # The agent-harness module's (the brain plugin's health hook, when
      # `agent-harness.brain.claude-code` is on) and other modules', through
      # `extraHooks` below. Unlike the keys above, SessionStart is SHARED:
      # tools' agent integrations install their own entries here, so the merge
      # script array-merges this key instead of letting `*` replace it — user
      # entries survive, the managed entries are (re)appended.
      SessionStart = agentHarness.claudeCode.sessionStart ++ cfg.extraHooks.SessionStart or [ ];
    }
    # Every other event other modules hook (herdr's SessionEnd), owned outright.
    // extraOwnedHooks;
    statusLine = {
      type = "command";
      command = "~/.local/bin/claude-statusline.sh";
    };
    alwaysThinkingEnabled = true;
    # No auto memory: sessions neither load nor write
    # ~/.claude/projects/<project>/memory/. See docs/claude-code.md § Auto memory.
    autoMemoryEnabled = false;
    attribution = {
      commit = "";
      pr = "";
    };
    env = {
      # Exposes the TaskCreate/TaskGet/TaskList/TaskUpdate tools to the model.
      # For the models on Claude Code's gate list they are otherwise withheld
      # unless a server-side feature flag turns them on, and TodoWrite is gated
      # off by the same switch — so a session gets no task tracking at all.
      # See docs/claude-code.md § Task tools.
      CLAUDE_CODE_ENABLE_TODO_TOOLS = "1";
      # Raises the per-session WebSearch cap so long research sessions don't
      # hit it. See docs/claude-code.md § Web search cap.
      CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION = "10000";
    };
  }
  // cfg.extraSettings;

  managedSettingsFile = pkgs.writeText "claude-managed-settings.json" (
    builtins.toJSON managedSettings
  );

  # Deep-merge (`*`) recurses into objects but REPLACES arrays — fine for the
  # hook keys this module owns outright, wrong for hooks.SessionStart, which
  # agent integrations of other tools also write entries into: replacing the
  # array would silently delete their hooks on every switch. SessionStart is
  # therefore array-merged after the deep merge: user-installed entries
  # survive, and the managed entries are appended. A stale copy of a managed
  # entry is told apart by its command: every managed hook script is linked at
  # ~/.local/bin/claude-*, a path that stays put across rebuilds, so an entry
  # running one is dropped before the current set goes in, which also removes
  # the entry of a hook whose module or flag has since been turned off.
  managedHookPrefix = "~/.local/bin/claude-";

  # env keys this module used to set and no longer does. The deep merge would
  # leave a dropped key in settings.json forever, so the merge deletes these
  # explicitly. Telemetry was opted out until 2026-11 (docs/claude-code.md
  # § Telemetry); keep the entries so any machine still carrying them is
  # cleaned up on its next switch.
  retiredEnvKeys = [
    "DISABLE_TELEMETRY"
    "DISABLE_ERROR_REPORTING"
  ];
  delRetiredEnv = lib.concatMapStringsSep ", " (k: ".env[${builtins.toJSON k}]") retiredEnvKeys;

  mergeScript = pkgs.writeShellScript "merge-claude-settings" ''
    SETTINGS="$HOME/.claude/settings.json"
    ${mkdir} -p "$HOME/.claude"
    if [ -f "$SETTINGS" ] && ${jq} empty "$SETTINGS" 2>/dev/null; then
      ${jq} -s '
        (.[0] // {}) as $user | .[1] as $managed
        | ($user * $managed)
        | .hooks.SessionStart =
            ((($user.hooks.SessionStart // [])
              | map(select(any(.hooks[]?.command; startswith("${managedHookPrefix}")) | not)))
             + ($managed.hooks.SessionStart // []))
        | del(${delRetiredEnv})
      ' "$SETTINGS" ${managedSettingsFile} > "$SETTINGS.tmp" && ${mv} "$SETTINGS.tmp" "$SETTINGS"
    else
      ${cp} ${managedSettingsFile} "$SETTINGS"
    fi
  '';

in
{
  options.dedsm.claude-code = {
    enable = lib.mkEnableOption "Claude Code";
    extraSettings = lib.mkOption {
      type = lib.types.attrs;
      default = { };
      description = "Top-level keys merged over the managed settings (see docs/claude-code.md).";
    };
    notifyScript = lib.mkOption {
      type = lib.types.str;
      default = notifyScriptDefault;
      defaultText = lib.literalMD "the platform notifier from ./notify.nix";
      description = "Script text installed as ~/.local/bin/claude-notify.sh, run by the Stop and Notification hooks.";
    };
    extraHooks = lib.mkOption {
      type = lib.types.attrsOf (lib.types.listOf lib.types.attrs);
      default = { };
      example = lib.literalExpression ''
        { SessionEnd = [ { hooks = [ { type = "command"; command = "~/.local/bin/claude-foo.sh"; } ]; } ]; }
      '';
      description = ''
        Hook entries other modules add, by event. SessionStart entries are
        appended to the shared array; any other event is owned outright, like
        the hooks this module sets itself, so it must not be one of those.
        Link a command's script at ~/.local/bin/claude-* so the merge can drop
        a stale copy of it (see docs/claude-code.md).
      '';
    };
    dismissScript = lib.mkOption {
      type = lib.types.str;
      default = dismissScriptDefault;
      defaultText = lib.literalMD "the platform dismisser from ./dismiss.nix";
      description = "Script text installed as ~/.local/bin/claude-dismiss.sh, which clears the notification when work resumes.";
    };
  };

  config = lib.mkIf cfg.enable ({
    assertions = [
      {
        assertion = builtins.all (event: !(extraOwnedHooks ? ${event})) ownHookEvents;
        message = "dedsm.claude-code.extraHooks: ${lib.concatStringsSep ", " ownHookEvents} are set by the claude-code module itself.";
      }
    ];

    home.packages = [
      claudeCodePkg
    ]
    ++ lib.optionals (!isDarwin) [ pkgs.libnotify ];

    home.file.".local/bin/claude-file-suggestion.sh" = {
      executable = true;
      text = fileSuggestionScript;
    };

    home.file.".local/bin/claude-notify.sh" = {
      executable = true;
      text = notifyScript;
    };

    home.file.".local/bin/claude-statusline.sh" = {
      executable = true;
      text = statusLineScript;
    };

    home.file.".local/bin/claude-dismiss-notification.sh" = {
      executable = true;
      text = dismissScript;
    };

    home.activation.mergeClaudeSettings = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      $DRY_RUN_CMD ${mergeScript}
    '';
  });
}
