{
  config,
  lib,
  pkgs,
  ...
}:
let
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
  homeDir = config.home.homeDirectory;

  # Base plugins for all systems
  basePlugins = with pkgs.tmuxPlugins; [
    vim-tmux-navigator
    resurrect
    {
      plugin = continuum;
      extraConfig = ''
        set -g @continuum-restore 'on'
        set -g @continuum-save-interval '15'
      '';
    }
  ];

  # Darwin-only plugins
  darwinPlugins = [ ];

  # Platform-specific terminal configuration
  terminalConfig =
    if isDarwin then
      ''
        # True color and OSC passthrough for ghostty
        set-option -ga terminal-overrides ",ghostty:Tc"
        set -g allow-passthrough all
      ''
    else
      ''
        # True color for xterm-compatible terminals
        set-option -ga terminal-overrides ",xterm*:Tc"
      '';

  # Theme configuration
  themeConfig = ''
    # Source the managed theme symlink (created/updated by theme scripts)
    if-shell "test -e ${homeDir}/.local/state/tmux/current-theme.conf" \
      "source-file ${homeDir}/.local/state/tmux/current-theme.conf"
  '';
in
with lib;
{
  options.dedsm.tmux = {
    enable = lib.mkEnableOption "tmux";
  };

  config = lib.mkIf config.dedsm.tmux.enable {
    programs.tmux = {
      enable = true;
      baseIndex = 1;
      clock24 = true;
      escapeTime = 0;
      extraConfig = terminalConfig + builtins.readFile ./tmux.conf + themeConfig;
      historyLimit = 30000;
      prefix = "C-f";
      resizeAmount = 5;
      terminal = "screen-256color";
      tmuxinator.enable = true;
      plugins = basePlugins ++ darwinPlugins;
    };
  };
}
