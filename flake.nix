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
      );

      # The brain CLI's test suite (docs/brain-skill.md, "Writing tests"):
      # `nix build .#checks.<system>.brain` runs every test, `brain-fast` the
      # fast tier only, both in parallel on the builder's cores. The CLI's own
      # build runs none, so a rebuild never waits on the suite.
      checks = lib.genAttrs supportedSystems (
        system:
        let
          brain = import ./modules/home/agent-harness/brain.nix { pkgs = mkPkgs system; };
        in
        {
          brain = brain.tests;
          brain-fast = brain.fastTests;
          # The herdr module's resume hook (modules/home/herdr/tests.nix).
          herdr-hook = (import ./modules/home/herdr/tests.nix { pkgs = mkPkgs system; }).claudeHook;
          # How the brain space is wired into the host's Home Manager user (the toggle's default
          # and assertions, evaluated with extendModules on this system's own host).
          brain-herdr = import ./modules/home/herdr/packaging-checks.nix {
            inherit lib;
            pkgs = mkPkgs system;
            host =
              {
                x86_64-linux = self.nixosConfigurations.manwe;
                aarch64-darwin = self.darwinConfigurations.morgoth;
              }
              .${system};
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
