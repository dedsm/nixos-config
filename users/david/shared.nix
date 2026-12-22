# david's settings on every host; imported by ./nixos.nix and ./darwin.nix.
# Each dedsm.<name> toggle is declared by modules/home/<name>.
{ pkgs, ... }:
{
  dedsm = {
    tmux.enable = true;
    # herdr-desktop and herdr-core (docs/herdr.md).
    herdr.enable = true;
    nvim.enable = true;
    zsh.enable = true;
    starship.enable = true;
    claude-code.enable = true;
    playwright.enable = true;
    theme.enable = true;
    direnv.enable = true;
    ssh.enable = true;
    gh.enable = true;
    # Hub, IDE and agy CLI (docs/antigravity.md).
    antigravity.enable = true;

    # Plugins shared by the coding-agent harnesses, per harness. Each flag
    # only takes effect where that harness's own module is enabled (all
    # default to true). See docs/agent-harness.md.
    agent-harness = {
      direnv.antigravity = true;
      pinax.antigravity = true;
      playwright.claude-code = true;
      playwright.antigravity = true;
    };
  };

  programs.git = {
    enable = true;
    lfs = {
      enable = true;
      skipSmudge = true;
    };
    ignores = [
      ".envrc"
      ".python-version"
      ".mypy_cache"
      ".direnv"
      ".tool-versions"
      "shell.nix"
    ];
    settings = {
      user = {
        email = "davidesousa@gmail.com";
        name = "David De Sousa";
        signingkey = "8655217C8614EB611CF2259DF287187DBA42E303";
      };
      commit.gpgsign = true;
      tag.gpgsign = true;
      push = {
        default = "simple";
      };
      diff = {
        tool = "vimdiff";
      };
      pull = {
        ff = "only";
      };
      init = {
        defaultBranch = "master";
      };
      worktree = {
        guessRemote = true;
      };
    };
  };

  programs.fzf = {
    enable = true;
    enableZshIntegration = true;
  };

  # zsh/default.nix runs its own `zoxide init zsh --cmd j`, with an fzf-backed
  # `z`, so the stock integration stays off.
  programs.zoxide = {
    enable = true;
    enableZshIntegration = false;
  };

  home.packages = with pkgs; [
    gnumake
    docker-credential-helpers
    httpie
    kubectl
    stern
    p7zip
    sops
    (pkgs.unstable.google-cloud-sdk.withExtraComponents (
      with pkgs.unstable.google-cloud-sdk.components;
      [
        gke-gcloud-auth-plugin
      ]
    ))
    docker-credential-gcr
    amazon-ecr-credential-helper
    pkgs.unstable.awscli2
    jq
    yq
    fzf
    krew
    prettier

    # Personal task tracker (git-backed). `dstask` itself comes from Pinax's
    # module: the very dstask its CLI is built with, on PATH for the skill's
    # agents. `dstask-note` wraps `dstask note` in a pty — the bare command
    # silently no-ops without a TTY (see pkgs/dstask-note/default.nix); it
    # takes pkgs.dstask, the same build, since Pinax follows our nixpkgs.
    pkgs.local.dstask-note

    # K8S
    k9s
  ];
}
