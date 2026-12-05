{
  config,
  lib,
  pkgs,
  ...
}:
let
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;
in
with lib;
{
  options.dedsm.nvim = {
    enable = lib.mkEnableOption "Neovim";
  };

  config = lib.mkIf config.dedsm.nvim.enable {
    xdg.configFile.nvim = {
      recursive = true;
      source = ./config;
    };
    programs.neovim = {
      viAlias = true;
      vimAlias = true;
      vimdiffAlias = true;
      withNodeJs = true;
      withPython3 = true;
      withRuby = false;
      enable = true;
      defaultEditor = true;
      package = pkgs.unstable.neovim-unwrapped;
      extraPackages = with pkgs; [
        pkgs.unstable.lua-language-server
        # Nix Language server
        # nil

        # HTML, CSS, JSON
        pkgs.unstable.vscode-langservers-extracted

        # LazyVim defaults
        stylua
        shfmt

        # Markdown extra
        markdownlint-cli2

        # Docker extra
        typescript-language-server
        pkgs.dockerfile-language-server
        hadolint
        docker-compose-language-service

        # JSON and YAML extras
        yaml-language-server

        # Nix formatter. `pkgs.nixfmt` *is* nixfmt-rfc-style since the RFC 166
        # rename — the pre-RFC style is `nixfmt-classic`. Same package the
        # `core` module puts on PATH system-wide, so `<leader>f` in Neovim and
        # `nixfmt` in a shell cannot disagree.
        nixfmt

        # Tree-sitter CLI for nvim-treesitter
        tree-sitter
      ];
      #    extraLuaPackages = ps: [
      #      ps.tiktoken_core
      #    ];
      plugins = with pkgs.unstable.vimPlugins; [
        vim-sleuth
        gitsigns-nvim
        which-key-nvim
        todo-comments-nvim
        vim-tmux-navigator
        nui-nvim
        fidget-nvim

        # async helpers for nvim plugins
        plenary-nvim

        # File Tree

        neo-tree-nvim

        # Telescope

        plenary-nvim
        telescope-nvim
        telescope-fzf-native-nvim
        telescope-ui-select-nvim
        nvim-web-devicons

        # Colorscheme

        catppuccin-nvim
        (pkgs.unstable.vimUtils.buildVimPlugin {
          pname = "solarized-nvim";
          version = "3.6.0";
          src = pkgs.fetchFromGitHub {
            owner = "maxmx03";
            repo = "solarized.nvim";
            rev = "v3.6.0";
            sha256 = "sha256-fNytlDlYHqX1W1pqt8xLoud+AtMQDlmtUkbwZArj4bs=";
          };
          meta.homepage = "https://github.com/maxmx03/solarized.nvim/";
        })

        # Autocompletion

        nvim-cmp
        luasnip
        cmp_luasnip
        cmp-nvim-lsp
        cmp-path

        luvit-meta
        lazydev-nvim

        # small one-purpose plugins

        mini-nvim

        # Syntax coloring
        pkgs.unstable.vimPlugins.nvim-treesitter.withAllGrammars

        # LSP
        nvim-lspconfig

        # Formatter
        conform-nvim

        # Linting
        nvim-lint

        # open files at last edit position
        vim-lastplace

        # Claude Code integration
        pkgs.unstable.vimPlugins.claude-code-nvim

        # dark-notify neovim plugin. macOS only in practice: it spawns a
        # `dark-notify` binary (installed by homebrew there, see the theme
        # module's launchd agent) and there is no Linux build — on Linux nvim's
        # own TUI queries the terminal background (OSC 11) and sets 'background'
        # itself, so it follows foot with no plugin involved.
        (pkgs.unstable.vimUtils.buildVimPlugin {
          pname = "dark-notify";
          version = "0.1.3";
          src = pkgs.fetchFromGitHub {
            owner = "cormacrelf";
            repo = "dark-notify";
            rev = "v0.1.3";
            sha256 = "sha256-TZuuXeolzx3kby2qO9e/FTf+1g39gKk9NzXQxmjN/UA=";
          };
          meta.homepage = "https://github.com/cormacrelf/dark-notify";
        })
      ];
    };
  };
}
