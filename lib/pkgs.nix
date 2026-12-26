# The package set every host and flake output is built from: nixpkgs plus one
# overlay adding pkgs.unstable (nixos-unstable), pkgs.unfree (this nixpkgs
# again), pkgs.herdrPkgs (herdr-core and herdr-desktop from the herdr-nixpkgs
# input, docs/herdr.md) and pkgs.local, the packages in ../pkgs.
#
# No package set allows unfree licences wholesale. pkgs.unstable and
# pkgs.unfree each allow exactly the unfree packages listed below, by name, and
# the base set allows none; anything else unfree fails evaluation and has to be
# added here deliberately.
{
  nixpkgs,
  unstable,
  herdr-nixpkgs,
}:
system:
let
  allowOnly = names: pkg: builtins.elem (nixpkgs.lib.getName pkg) names;

  unstablePkgs = import unstable {
    localSystem = system;
    config.allowUnfreePredicate = allowOnly [
      # modules/home/claude-code (both hosts)
      "claude-code"
      # pkgs.local.granola (manwe)
      "granola"
      # modules/home/antigravity (manwe)
      "antigravity-hub"
      "antigravity-ide"
      "antigravity-cli"
      # manwe's home.packages in hosts/manwe
      "slack"
      "spotify"
      "vscode"
      "synology-drive-client"
    ];
  };
  unfreePkgs = import nixpkgs {
    localSystem = system;
    config.allowUnfreePredicate = allowOnly [
      # modules/nixos/onepassword, linux-desktop's autostart, users/david/nixos.nix
      "1password"
      "1password-cli"
      # modules/nixos/printing (Epson driver)
      "epson_201207w"
      # manwe's home.packages in hosts/manwe
      "makemkv"
    ];
  };
  # Only the two packages, so nothing else ends up on this pin.
  herdrPkgs = {
    inherit (import herdr-nixpkgs { localSystem = system; }) herdr-core herdr-desktop;
  };
  localpkgs = import ../pkgs { unstablePkgs = unstablePkgs; };
  overlay = final: prev: {
    # Home Manager's programs.neovim wraps the unstable neovim-unwrapped
    # (modules/home/nvim) with pkgs.wrapNeovimUnstable. The stable wrapper
    # removes share/applications/nvim.desktop, which unstable renamed to
    # org.neovim.nvim.desktop, so the wrapper must come from the same set.
    inherit (unstablePkgs) wrapNeovimUnstable neovimUtils;
    unstable = unstablePkgs;
    unfree = unfreePkgs;
    inherit herdrPkgs;
    local = localpkgs final prev;
  };
in
import nixpkgs {
  localSystem = system;
  overlays = [ overlay ];
}
