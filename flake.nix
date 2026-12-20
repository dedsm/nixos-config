{
  description = "David's NixOS configuration";

  inputs = {
    nixpkgs.url = "nixpkgs/nixos-26.11";
    unstable.url = "nixpkgs/nixos-unstable";
    home-manager = {
      url = "github:nix-community/home-manager/release-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    nixos-hardware = {
      url = "github:NixOS/nixos-hardware";
    };

    hyprdynamicmonitors = {
      url = "github:fiffeek/hyprdynamicmonitors";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Pinned to a release tag because the default branch is `dev`, its newest
    # development builds. Follows nixpkgs so it links the system's glibc and
    # Vulkan stack. See docs/hex.md.
    hex = {
      url = "github:anomalyco/hex/v3.4.0";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };

    darwin = {
      url = "github:nix-darwin/nix-darwin/nix-darwin-26.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Pinax, the second brain the coding agents keep: its package and Home
    # Manager module, wired in by modules/home/agent-harness (docs/pinax.md).
    # Follows `unstable`, the channel its own flake tracks, so its Rust
    # toolchain, git, dstask and gnupg come from the nixpkgs the system already
    # has; its home-manager input only serves its own checks.
    pinax = {
      url = "github:dedsm/pinax";
      inputs.nixpkgs.follows = "unstable";
      inputs.home-manager.follows = "home-manager";
    };
  };

  outputs =
    attrs@{
      nixpkgs,
      unstable,
      home-manager,
      nixos-hardware,
      hyprdynamicmonitors,
      hex,
      darwin,
      pinax,
      self,
      ...
    }:
    let
      lib = nixpkgs.lib;

      mkPkgs = import ./lib/pkgs.nix { inherit nixpkgs unstable; };

      util = import ./lib {
        inherit
          nixpkgs
          unstable
          mkPkgs
          home-manager
          nixos-hardware
          lib
          hyprdynamicmonitors
          hex
          darwin
          pinax
          self
          ;
      };

      inherit (util) nixosHost darwinHost;

      # The systems the hosts below are built for. Only used to decide which
      # `packages` outputs to expose.
      supportedSystems = [
        "x86_64-linux"
        "aarch64-darwin"
      ];
    in
    {
      nixosConfigurations = {
        manwe = nixosHost.mkHost {
          name = "manwe";
          system = "x86_64-linux";
          modules = [ ./hosts/manwe ];
        };
      };

      darwinConfigurations = {
        morgoth = darwinHost.mkDarwinHost {
          name = "morgoth";
          system = "aarch64-darwin";
          user = "david";
          modules = [ ./hosts/morgoth ];
        };
      };

      # The `pkgs/` overlay, exposed so `nix build .#<name>` works and so
      # `nix-update --flake <name>` (see scripts/update-packages.sh) has an
      # attribute path to resolve. Packages that cannot evaluate for a system —
      # cli-notify on Linux, say — are dropped rather than breaking
      # `nix flake show` for everything else.
      packages = lib.genAttrs supportedSystems (
        system:
        let
          pkgs = mkPkgs system;
          evaluates = p: (builtins.tryEval (p.drvPath or null)).success;
        in
        lib.filterAttrs (_: p: lib.isDerivation p && evaluates p) pkgs.local
        // {
          # The CLI of the brain store Pinax replaced, built from the source
          # kept as the reference (modules/home/agent-harness/skills/brain) and
          # installed nowhere: `nix run .#brain -- <verb>` reads a brain store
          # beside Pinax, to compare the two on a copy (docs/pinax.md). Its
          # `brain edit` fallback is unstable's Neovim: stable's wrapper does
          # not build (the reason modules/home/nvim wraps with unstable's).
          # mainProgram, because the derivation is named brain-cli.
          brain = lib.addMetaAttrs { mainProgram = "brain"; } (
            (import ./modules/home/agent-harness/brain.nix {
              inherit pkgs;
              nvim = pkgs.unstable.neovim;
            }).cli
          );
        }
      );

      # brain's test suite (`brain`, `brain-fast`) and the brain space's
      # packaging checks (`brain-herdr`) left with the switch to Pinax, whose
      # own flake checks its package, module and hooks (docs/pinax.md).
      checks = lib.genAttrs supportedSystems (
        system:
        let
          host =
            {
              x86_64-linux = self.nixosConfigurations.manwe;
              aarch64-darwin = self.darwinConfigurations.morgoth;
            }
            .${system};
        in
        {
          # The herdr module's resume hook (modules/home/herdr/tests.nix).
          herdr-hook = (import ./modules/home/herdr/tests.nix { pkgs = mkPkgs system; }).claudeHook;
          # How Pinax is wired into the host's Home Manager user (the per-harness
          # flags, the Claude Code hook, the notifier), evaluated with
          # extendModules on this system's own host.
          pinax-wiring = import ./modules/home/agent-harness/pinax-checks.nix {
            inherit lib host;
            pkgs = mkPkgs system;
            user = "david";
          };
        }
      );

      # `nix fmt` formats the repo. nixfmt is the formatter RFC 166 selected as
      # the Nix standard, which is why `pkgs.nixfmt` is now the RFC style and the
      # older one is `nixfmt-classic`. Declaring it here makes the choice
      # machine-checkable (`nix fmt -- --ci`) instead of a claim in a doc — the
      # repo was formatted with alejandra for a long time while CLAUDE.md said
      # nixfmt. The `core` and `nvim` modules put the same package on PATH.
      #
      # `nixfmt-tree` is nixfmt behind treefmt: bare `nix fmt` walks the tree
      # itself, where a plain `pkgs.nixfmt` formatter gets no argument from `nix
      # fmt` and reads stdin instead, dying with "unexpected end of input". Nix
      # deprecated passing a path (`nix fmt .`) to work around that, and names
      # this wrapper as the replacement.
      formatter = lib.genAttrs supportedSystems (system: (mkPkgs system).nixfmt-tree);
    };
}
