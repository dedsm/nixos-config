# manwe: Framework 13 (AMD Ryzen AI 300) running Hyprland. Everything specific
# to this machine: its hardware, which dedsm system modules it runs, its users
# and their Home Manager config. Built by nixosHost.mkHost in flake.nix.
{ nixos-hardware, ... }:
{
  imports = [
    nixos-hardware.nixosModules.framework-amd-ai-300-series
    ./hardware-configuration.nix
  ];

  dedsm = {
    laptop.enable = true;
    performance.enable = true;
    gnome-programs.enable = true;
    gnome-services.enable = true;
    hyprland.enable = true;
    greetd.enable = true;
    bluetooth.enable = true;
    printing.enable = true;
    scanning.enable = true;
    virtualisation.enable = true;
    onepassword.enable = true;
    gnupg.enable = true;
    peripherals.enable = true;
    fingerprintPolicy = {
      enable = true;
      # Using dedsm.fingerprintPolicy's defaults. Fingerprint is refused,
      # and the password required, after a restart or logout, after 5
      # failed matches, after 48h with no unlock, or when the password is
      # over 156h old and there has been no fingerprint unlock for 4h.
      # See docs/login-flow.md.
      # The lock screen authenticates as david, not root, so its password
      # unlock can only refresh the clock if david may write the state.
      users = [ "david" ];
    };
    fwupd.enable = true;
    localLlm.enable = true;
    ddclient.enable = true;
    dms.enable = true;
  };

  # MakeMKV talks to the optical drive through SCSI generic (/dev/sg*).
  boot.kernelModules = [ "sg" ];

  users.users.david = {
    isNormalUser = true;
    extraGroups = [
      "disk"
      "wheel"
      "video"
      "docker"
      "networkmanager"
      "lp"
      "scanner"
      "uinput" # solaar
      "cdrom" # makemkv: optical drive access
    ];
  };

  # Each user is a Home Manager module: a layer from users/ plus whatever is
  # specific to this host.
  home-manager.users = {
    david =
      { pkgs, ... }:
      {
        imports = [ ../../users/david/nixos.nix ];
        # Stoda work: commit as david@stoda.ai. The key is the personal one
        # from shared.nix, which carries that UID too, so the signature
        # verifies against the commit email; signing is restated here so
        # these repos stay signed whatever the global default becomes.
        # `gitdir:` with a trailing slash matches every repo below, and
        # worktrees whose git dir lives there (aegis is bare).
        programs.git.includes = [
          {
            condition = "gitdir:~/Develop/stoda/";
            contents = {
              user = {
                email = "david@stoda.ai";
                signingkey = "8655217C8614EB611CF2259DF287187DBA42E303";
              };
              commit.gpgsign = true;
              tag.gpgsign = true;
            };
          }
        ];
        dedsm.hyprland.enable = true;
        dedsm.sharePicker.enable = true;
        dedsm.hex = {
          enable = true;
          cleanup.enable = true;
        };
        home.packages = [
          pkgs.unstable.slack # unfree (lib/pkgs.nix)
          pkgs.local.granola # unfree (lib/pkgs.nix)
          pkgs.unstable.spotify # unfree (lib/pkgs.nix)
          # unfree (lib/pkgs.nix)
          (pkgs.unstable.vscode.override {
            commandLineArgs = "--password-store=gnome-libsecret";
          })
          pkgs.unstable.synology-drive-client # unfree (lib/pkgs.nix)
          pkgs.unstable.ledger-live-desktop
          pkgs.unfree.makemkv # unfree (lib/pkgs.nix)
        ];
      };
    root = ../../users/root.nix;
  };

  system.stateVersion = "21.05";
}
