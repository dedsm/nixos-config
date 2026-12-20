# Shared by both host builders: system fonts, the nix registry, and the
# Home Manager settings every user gets. The users themselves are set by the
# builders (home-manager.users); every module in modules/home is registered for
# all of them here and stays off until a user's config enables it.
{
  nixpkgs,
  unstable,
  hyprdynamicmonitors,
  hex,
  pinax,
  ...
}:
{
  imports = [ ./fonts.nix ];

  nix.registry = {
    nixpkgs.flake = nixpkgs;
    unstable.flake = unstable;
  };

  # Home Manager evaluates with the system's pkgs, overlays included
  # (pkgs.local, .unstable, .unfree), instead of importing its own.
  home-manager.useGlobalPkgs = true;
  home-manager.backupFileExtension = "home_manager_bak";
  # hyprland/hyprdynamicmonitors takes the daemon's package from the input.
  home-manager.extraSpecialArgs = {
    inherit
      hex
      hyprdynamicmonitors
      ;
  };
  home-manager.sharedModules = [
    ../home
    hyprdynamicmonitors.homeManagerModules.default
    hex.homeManagerModules.default
    # programs.pinax, off until set; modules/home/agent-harness turns it on
    # per harness (docs/pinax.md).
    pinax.homeManagerModules.default
  ];
}
